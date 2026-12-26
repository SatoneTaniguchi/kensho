"""承認済みキャンペーンの応募フォームに本人情報を入力する。
- CAPTCHA・ログイン・決済・SNS連携を検知したら応募せず見送る(回避しない)
- 規約に自動応募禁止の語があれば見送る
- auto_submit=false(既定)は入力後ブラウザを開いたまま止まり、本人が確認して送信
"""
import os, re, sys, time, yaml, argparse
from playwright.sync_api import sync_playwright
from db import connect
import json, survey, formfill, prefs, gforms, region, notion_log

# (プロフィールのキー, フォーム項目の手がかりとなる語)  上から順に評価
RULES = [
    ("last_name_kana",  r"(セイ|せい|姓.*(カナ|フリガナ|ふりがな)|(カナ|フリガナ|ふりがな).*姓|last.?name.?kana|sei.?kana)"),
    ("first_name_kana", r"(メイ|めい|名.*(カナ|フリガナ|ふりがな)|(カナ|フリガナ|ふりがな).*名|first.?name.?kana|mei.?kana)"),
    ("last_name",  r"(姓|苗字|last.?name|family|sei)"),
    ("first_name", r"(名前|名$|first.?name|given|mei)"),
    ("email", r"(mail|メール)"),
    ("phone", r"(tel|phone|電話|携帯)"),
    ("zip", r"(zip|postal|郵便|〒)"),
    ("prefecture", r"(pref|都道府県)"),
    ("city", r"(city|市区町村)"),
    ("address", r"(address|番地|住所)"),
    ("building", r"(building|建物|マンション)"),
    ("age", r"(age|年齢)"),
    ("x_account", r"(twitter|x.?アカウント|Xアカウント|ツイッター|SNS.*(ID|アカウント))"),
]
ENTRY_REV = 13   # 入力・フォーム検出のコードを改良したら上げる(失敗分を1回だけ再挑戦する)
CAPTCHA_SELECTORS = ["iframe[src*='recaptcha']", "iframe[src*='hcaptcha']", ".g-recaptcha", ".h-captcha", "[class*='captcha' i]"]
class CaptchaNeeded(RuntimeError): pass
class ManualNeeded(RuntimeError): pass
class AlreadyEntered(RuntimeError): pass
BLOCK_SELECTORS = ["iframe[src*='recaptcha']", "iframe[src*='hcaptcha']", ".g-recaptcha",
                   ".h-captcha", "[class*='captcha' i]", "input[type=password]"]

def hint(el):
    return " ".join(filter(None, [el.get_attribute(a) for a in ("name", "id", "placeholder", "aria-label", "title")]) ) + " " + \
           (el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '') || (e.closest('tr,dl,.form-group,div')||{}).innerText || ''")[:60])

from urllib.parse import urlparse, urljoin
import datetime
TRUSTED_SUFFIX = (".co.jp", ".or.jp", ".go.jp", ".lg.jp", ".ac.jp", ".ne.jp")
SHORTENERS = ("bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd")
PAY_TERMS = ["クレジットカード", "カード番号", "セキュリティコード", "お支払い方法", "お支払方法", "決済", "代金引換", "代引",
             "銀行振込", "コンビニ払い", "カートに入れる", "カートに追加", "ご購入手続き", "注文確定", "送料", "参加費", "手数料", "有料"]

def load_trusted():
    try: return [l.strip().lower() for l in open("trusted_domains.txt") if l.strip() and not l.startswith("#")]
    except FileNotFoundError: return []

def under(h, d): return h == d or h.endswith("." + d)

# 主催者が企業・団体と明記された懸賞は、そのドメインも候補にする(応募時にページ内の主催者名を確認してから入力)
ORG_WORDS = r"(株式会社|有限会社|合同会社|（株）|\(株\)|協会|協議会|機構|組合|中央会|連合会|財団|社団|製薬|新聞社|放送|銀行|大学|[都道府県市区町村]役所|[都道府県]$|市$|町$|村$|庁|省)"
FREE_HOSTS = ("x.com", "twitter.com", "instagram.com", "facebook.com", "tiktok.com", "line.me", "lin.ee", "youtube.com",
              "ameblo.jp", "fc2.com", "coocan.jp", "wixsite.com", "jimdofree.com", "jimdo.com", "note.com", "hatenablog.com",
              "blogspot.com", "wordpress.com", "livedoor.jp", "seesaa.net", "peraichi.com", "studio.site", "base.shop", "stores.jp")
SESSION_TRUSTED = set()   # 応募中の懸賞で主催者名を確認できたドメイン
SESSION_BASES = set()     # 応募中の懸賞ページ(許可済み)の登録ドメイン。同じ組織の別サブドメインのフォーム(例: ss.nmai.org)を許可する
def base_domain(h):
    p = (h or "").lower().split(".")
    return ".".join(p[-3:]) if len(p) >= 3 and ".".join(p[-2:]) in ("co.jp", "or.jp", "ne.jp", "go.jp", "lg.jp", "ac.jp", "ed.jp") else ".".join(p[-2:])

def sponsor_core(s):
    s = re.sub(r"(株式会社|有限会社|合同会社|（株）|\(株\)|一般|公益|社団法人|財団法人|[\s　・])", "", s or "")
    return s[:6]

def host_ok(url, cfg, sponsor=""):
    """https かつ、trusted_domains.txt(公式・大手・老舗)か allowed_domains に載るドメインのみ許可。
    sponsor(主催者表記)が企業・団体なら、SNS・無料ブログ以外のドメインも「主催者確認つき」で許可する。"""
    u = urlparse(url); h = (u.hostname or "").lower()
    if u.scheme == "https" and h in SESSION_TRUSTED: return True, ""
    if u.scheme != "https": return False, "httpsではない"
    if h in SHORTENERS: return False, "短縮URL"
    if any(under(h, d) for d in cfg.get("blocked_domains", [])): return False, "ブロック対象ドメイン"
    allowed = load_trusted() + [d.lower() for d in cfg.get("allowed_domains", [])]
    if any(under(h, d) for d in allowed): return True, ""
    # 都道府県・市区町村(pref.xxx.jp / city.xxx.jp)と JA(農協)の公式サイト
    if re.match(r"^(www\.)?(pref|city|town|vill)\.[a-z0-9-]+(\.[a-z0-9-]+)?\.jp$", h): return True, ""
    if re.match(r"^(www\.)?ja-[a-z0-9-]+\.(or\.)?jp$", h): return True, ""
    if not cfg.get("strict_mode", True) and h.endswith(TRUSTED_SUFFIX): return True, ""
    if sponsor and cfg.get("trust_by_sponsor", True) and re.search(ORG_WORDS, sponsor) and sponsor_core(sponsor) \
       and not any(under(h, d) for d in FREE_HOSTS) and re.search(r"\.(jp|com|net|org|info|co)$", h):
        return True, "主催者確認つき"
    return False, f"許可リスト外のドメイン: {h}"

# 公式ページからリンクされた応募フォーム専用サービス(主催者ではなくフォームの置き場所)
FORM_PLATFORMS = ("questant.jp", "form.run", "forms.gle", "docs.google.com", "secure.okbiz.jp", "f.msgs.jp", "form.qooker.jp", "forms.cloud.microsoft", "forms.office.com", "forms.microsoft.com", "i-moni.jp", "www2.enq-plus.com", "from.shinyusha.co.jp", "ws.formzu.net", "logoform.jp", "pro.form-mailer.jp", "webcas.net", "rsch.jp")
def form_host_ok(url, cfg):
    h = (urlparse(url).hostname or "").lower()
    if urlparse(url).scheme == "https" and any(under(h, d) for d in FORM_PLATFORMS):
        return (not h.endswith("docs.google.com")) or "/forms/" in url
    u = urlparse(url)
    if u.scheme == "https" and h and base_domain(h) in SESSION_BASES: return True
    return host_ok(url, cfg)[0]

def benign_fees_removed(text):
    """「通信料・手数料はお客様負担」「参加費無料」など、購入ではない費用の記述を除いてから決済の語を探す。"""
    t = re.sub(r"送料(無料|は?(当社|弊社|主催者|当方)(が)?負担|込み)", "", text)
    t = re.sub(r"(通信|接続|パケット|インターネット)[^。\n]{0,25}(手数料|費用|料金)", "", t)
    t = re.sub(r"(手数料|参加費|応募料|費用)(は|も)?(一切)?(かかりません|かかりませんので|不要|無料|いりません)", "", t)
    t = re.sub(r"(参加費|応募)(は)?無料", "", t)
    return t

def check_blockers(page, cfg):
    ok, why = (form_host_ok(page.url, cfg), f"許可外ドメインへ移動: {urlparse(page.url).hostname}") if page.url.startswith("http") else (True, "")
    if not ok: return why
    # ヘッダー・フッター・ナビ(通販サイト共通の「お支払い方法」「有料」など)は決済判定から外し、本文だけで判断する
    try:
        main_text = page.evaluate("""() => { const b = document.body.cloneNode(true);
            b.querySelectorAll('script,style,noscript,template,header,footer,nav,aside,[role=navigation],[class*=footer],[class*=Footer],[id*=footer],[id*=Footer],[class*=gnav],[id*=gnav]').forEach(e => e.remove());
            return b.textContent || ''; }""")
        if len(main_text) < 200: main_text = page.inner_text("body")
    except Exception: main_text = page.inner_text("body")
    body0 = benign_fees_removed(main_text)
    for w in PAY_TERMS:
        if w in body0: return f"購入・決済・費用の可能性: {w}"
    if page.query_selector("input[type=password]"): return "ログインが必要(パスワード欄あり)"
    if re.search(r"(id\.shogakukan\.co\.jp|login|signin|/gate$)", page.url, re.I) or \
       re.search(r"(IDでのログインが必要|ログインが必要です|ログインしてください|会員登録が必要)", page.inner_text("body")[:3000]):
        return "ログインが必要(ID制のフォームは対象外)"
    for sel in CAPTCHA_SELECTORS:
        if page.query_selector(sel):
            # 見えない reCAPTCHA(v3/invisible: 右下バッジのみ)はチェック操作不要。Chrome で仕上げ担当へ回す
            if page.query_selector(".grecaptcha-badge") and not page.query_selector(".g-recaptcha:not([data-size='invisible']), iframe[src*='hcaptcha'], .h-captcha"):
                raise CaptchaNeeded("見えないreCAPTCHA(チェック不要): Chromeで仕上げ")
            raise CaptchaNeeded("reCAPTCHAなどの確認あり: 手動で仕上げ")
    body = page.inner_text("body")
    for w in (cfg["forbidden_terms"] if cfg.get("respect_bot_ban", True) else []):
        if w in body and re.search(w + r".{0,20}(禁止|無効|失格|ご遠慮)|(禁止|無効|失格).{0,20}" + w, body, re.S):
            return f"自動応募を禁止する記載の可能性: {w}"
    if page.query_selector("input[name*='card' i], input[autocomplete*='cc-']"): return "クレジットカード入力欄"
    if page.query_selector("input[type=file]"): return "ファイル添付(作品提出など)が必要"
    return ""

def fill(page, prof, cfg):
    formfill.NEWSLETTER_OPTIN = bool(cfg.get("newsletter_optin", True))
    return formfill.fill(page, prof, agree=bool(prof.get("agree_terms")))

SUBMIT_TEXT = re.compile(r"(送信|応募|確認|次へ|エントリー|申し込|申込|進む|完了|登録する)")
BACK_TEXT = re.compile(r"(戻る|もどる|修正|訂正|クリア|リセット|キャンセル|ログイン|会員|やり直|前へ|back)", re.I)
GO_TEXT = re.compile(r"(送信|応募|確定|完了|登録する|申し込|申込|エントリー)")
def find_submit(page):
    """送信ボタンを探す。「戻る」「修正」などは除外し、「送信」「応募」などの文言を優先する。"""
    cands = []
    for el in page.query_selector_all("button, input[type=submit], input[type=image], input[type=button], a, [role=button]"):
        try:
            if not el.is_visible(): continue
            tag = el.evaluate("e => e.tagName.toLowerCase()"); typ = (el.get_attribute("type") or "").lower()
            t = (el.inner_text() or el.get_attribute("value") or el.get_attribute("alt") or "").strip()
            if BACK_TEXT.search(t): continue
            if tag == "a" and not (t and len(t) <= 20 and SUBMIT_TEXT.search(t)): continue
            score = (3 if GO_TEXT.search(t) else 2 if SUBMIT_TEXT.search(t) else 1 if typ in ("submit", "image") or (tag == "button" and typ != "button") else 0)
            if score and (len(t) <= 20 or not t): cands.append((score, el))
        except Exception: continue
    cands.sort(key=lambda x: -x[0])
    return cands[0][1] if cands else None

ENTRY_LINK = re.compile(r"(応募(する|フォーム|は?(こちら|コチラ)|画面|ページ)?|エントリー|ご応募|応募に進む|今すぐ応募|クイズに(挑戦|チャレンジ)|チャレンジスタート|フォームに進む|フォームへ(進む)?|アンケートに(答える|回答)|プレゼントに応募|クイズ(を|に)?(はじめる|スタート|答える)|投票(する|はこちら)|エントリーする)")

def count_inputs(page):
    return len([el for el in page.query_selector_all("input:not([type=hidden]):not([type=submit]):not([type=checkbox]):not([type=radio]), textarea")
                if el.is_visible()])

def goto(page, url, cfg):
    page.goto(url, timeout=45000, wait_until="domcontentloaded")
    try: page.wait_for_load_state("networkidle", timeout=10000)
    except Exception: pass
    # JSで後から描画されるフォーム(SPA・iframe)向け: 入力欄が0なら最大6秒だけ待つ
    try:
        if count_inputs(page) == 0 and not page.query_selector("iframe"):
            page.wait_for_selector("input:not([type=hidden]), textarea, iframe", timeout=6000)
    except Exception: pass
    time.sleep(cfg["request_interval_sec"])

def radio_groups(page):
    try: return page.evaluate("() => new Set([...document.querySelectorAll('input[type=radio]')].filter(e => e.offsetParent !== null || e.getClientRects().length).map(e => e.name)).size")
    except Exception: return 0

NOT_ENTRY = re.compile(r"(役に立ちましたか|見つけやすかったですか|このページに関する|ページの評価|サイト内検索|お問い合わせフォーム|配信停止|配信解除|購読解除|退会|登録解除|メールマガジン(の)?(登録|変更|解除))")
def is_form(page):
    if re.search(r"(feedback|enquete_site|contact|inquiry|toiawase|search|optout|opt-out|unsubscribe|withdraw|taikai|mailmag|newsletter|member/regist|signup|sign-up)", page.url or "", re.I): return False
    try:
        forms = page.evaluate("() => [...document.querySelectorAll('form')].map(f => f.innerText.slice(0, 400))")
        if forms and all(NOT_ENTRY.search(t) for t in forms): return False
    except Exception: pass
    return count_inputs(page) >= 3 or (radio_groups(page) >= 1 and find_submit(page) is not None) or count_inputs(page) + radio_groups(page) >= 2

def is_form_any(page, cfg):
    if is_form(page): return True
    for f in page.frames[1:]:
        try:
            if form_host_ok(f.url, cfg) and (count_inputs(f) >= 2 or radio_groups(f) >= 1): return True
        except Exception: continue
    return False

def find_form_page(page, cfg):
    """フォームがないページなら「応募する」等のリンクを1回だけたどる(公式ドメインか応募フォームサービスのみ)。"""
    if is_form_any(page, cfg): return ""
    start = page.url
    for a in page.query_selector_all("a[href], button"):
        try:
            if not a.get_attribute("href") and not a.is_visible(): continue
            t = (a.inner_text() or "").strip()[:30]
            if not t: t = " ".join(filter(None, [i.get_attribute("alt") for i in a.query_selector_all("img")]))[:30]
            href0 = a.get_attribute("href") or ""
            if not t and re.search(r"(form|entry|apply|oubo|enquete|answer)", href0, re.I): t = "応募"
            hh = (urlparse(urljoin(page.url, href0)).hostname or "") if href0 else ""
            if href0 and any(under(hh, d) for d in FORM_PLATFORMS): t = "応募フォーム"
        except Exception: continue
        if not t or not ENTRY_LINK.search(t) or re.search(r"(結果|当選者|発表|規約|終了)", t): continue
        href = a.get_attribute("href")
        if href:
            url = urljoin(page.url, href)
            if url.split("#")[0] == page.url.split("#")[0]: continue   # 同じページ内のアンカー(#応募方法)は辿らない
            if not form_host_ok(url, cfg): continue
            goto(page, url, cfg)
        else:
            a.click(); time.sleep(cfg["request_interval_sec"])
        if is_form_any(page, cfg): return t
        if href and page.url != start: goto(page, start, cfg)
    # 応募フォームのURLがリンクになっておらず「文字」だけで書かれているページ(例: questant.jp/q/XXXX)
    for u in dict.fromkeys(re.findall(r"https://[A-Za-z0-9._-]+/[A-Za-z0-9/_.\-?=&%]+", page.inner_text("body"))):
        try:
            if not any(under((urlparse(u).hostname or ""), d) for d in FORM_PLATFORMS) or not form_host_ok(u, cfg): continue
            goto(page, u, cfg)
            start_btn = page.query_selector("a:has-text('回答する'), a:has-text('回答をはじめる')")
            if start_btn and not is_form_any(page, cfg):   # アンケートの「開始」画面
                start_btn.click(); time.sleep(cfg["request_interval_sec"])
            if is_form_any(page, cfg): return "文字のURL: " + u[:40]
            goto(page, start, cfg)
        except Exception: continue
    # お知らせ一覧(例: /topics/)が応募先のとき: 今月の「クイズ/プレゼント」記事に1回だけ入って、もう一度探す
    if not getattr(page, "_kensho_hop", False):
        month = f"{datetime.date.today().month}月"
        for a in page.query_selector_all("a[href]"):
            try: t = (a.inner_text() or "").strip()[:60]; href = urljoin(page.url, a.get_attribute("href"))
            except Exception: continue
            if month in t and re.search(r"(クイズ|プレゼント|キャンペーン|懸賞)", t) and href != start and form_host_ok(href, cfg):
                goto(page, href, cfg); page._kensho_hop = True
                if find_form_page(page, cfg) or is_form_any(page, cfg): return t
                goto(page, start, cfg); break
    return ""

def form_frame(page, cfg):
    """入力欄が最も多いフレーム(本体または許可ドメインの iframe)を返す。"""
    best, bn = page, count_inputs(page)
    for f in page.frames[1:]:
        try:
            if not form_host_ok(f.url, cfg): continue  # https・許可ドメイン/フォームサービスのみ
            n = count_inputs(f) + radio_groups(f)
            if n > bn: best, bn = f, n
        except Exception: continue
    return best

def entry_links(page):
    try:
        return page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a => [(a.innerText||a.querySelector('img')?.alt||'').trim().slice(0,15), a.href])
            .filter(([t,h]) => /応募|エントリー|クイズ|アンケート|プレゼント|form|entry|apply|quiz|enquete/i.test(t + ' ' + h)).slice(0,4)""")
    except Exception: return []

def diag(page):
    try:
        return f"[フォーム{len(page.query_selector_all('form'))}個/入力欄{count_inputs(page)}/iframe{len(page.query_selector_all('iframe'))}] {page.url[:70]} 候補リンク:{entry_links(page)}"
    except Exception: return ""

def load_already():
    try: return [l.split() for l in open("already_entered.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]
    except FileNotFoundError: return []

def already_entered(c, rules):
    text = " ".join(str(c[k] or "") for k in ("title", "entry_url", "koubo_url")).lower()
    return any(all(w.lower() in text for w in ws) for ws in rules)

DONE = re.compile(r"(回答を記録しました|応募日時|ご協力ありがとうございました|応募(が|を)?(完了|受け付け)|受け付けました|受付けました|受付完了|送信(が)?完了|送信しました|ご応募ありがとう|ありがとうございました|thank you)", re.I)
ERR = re.compile(r"(入力してください|選択してください|正しく入力|入力エラー|エラーがあります|入力内容に誤り|不正解|正解ではありません)")

def safe_click(el):
    try: el.click(timeout=10000)
    except Exception: el.evaluate("e => e.click()")

AUDIT_JS = """() => [...document.querySelectorAll('input,textarea,select')].filter(e => e.offsetParent && !['hidden','radio','checkbox','submit','button','image'].includes(e.type))
  .map(e => { const lab = ((e.labels && e.labels[0] ? e.labels[0].innerText : '') + ' ' + (e.name||'') + ' ' + (e.placeholder||'') + ' ' +
              ((e.closest('tr,dl,li,.form-group,div')||{}).innerText||'').slice(0,40)).replace(/\\s+/g,' ');
              return [lab, e.type, e.tagName === 'SELECT' ? (e.options[e.selectedIndex]||{}).text || '' : e.value]; })"""

def audit(page, prof):
    """送信前の読み返し。個人情報欄に別の種類の値が入っていないかを確かめ、おかしければ送信しない。"""
    probs = []
    email = str(prof.get("email", "")); digits = lambda s: re.sub(r"\D", "", s or "")
    phone, zipc = digits(str(prof.get("phone", ""))), digits(str(prof.get("zip", "")))
    try: rows = page.evaluate(AUDIT_JS)
    except Exception: return []
    for lab, typ, val in rows:
        if not val: continue
        if (typ == "email" or re.search(r"(メール|mail)", lab, re.I)) and not re.search(r"(アカウント|X|Twitter|ユーザー名)", lab):
            if "@" in val and val != email: probs.append(f"メール欄の値が違う({lab[:12]})")
            if "@" not in val and re.search(r"(メール|mail)", lab, re.I) and not re.search(r"(意見|感想|コメント|メッセージ)", lab): probs.append(f"メール欄に別の値({lab[:12]})")
        elif re.search(r"(電話|TEL|携帯)", lab, re.I) and not re.search(r"(意見|感想)", lab):
            if digits(val) and digits(val) not in phone: probs.append(f"電話欄の値が違う({lab[:12]})")
        elif re.search(r"(郵便|〒|zip)", lab, re.I):
            if digits(val) and digits(val) not in zipc: probs.append(f"郵便番号欄の値が違う({lab[:12]})")
        elif re.search(r"(住所|番地|丁目|町名|市区町村)", lab) and typ in ("text", "textarea") and not re.search(r"(郵便|〒|都道府県を|メール|電話)", lab):
            # 郵便番号の住所自動入力が番地以降を上書きすることがある(JA全農あきた)。番地の数字が欠けたまま送らない
            need = digits(str(prof.get("address", "")))
            if len(need) >= 2 and need not in digits(val): probs.append(f"住所欄に番地がない({lab[:12]})")
        elif re.search(r"(フリガナ|ふりがな|カナ)", lab) and typ != "select-one":
            if re.search(r"[\u4e00-\u9fff@\d]", val): probs.append(f"フリガナ欄に漢字や数字({lab[:12]})")
        elif re.search(r"(氏名|お名前|名前)", lab) and not re.search(r"(ニックネーム|ペンネーム|アカウント|商品|店)", lab):
            if re.search(r"[@\d]", val): probs.append(f"名前欄に数字や@({lab[:12]})")
    return probs

def confirm_ok(body, prof):
    """確認画面に本人のメールアドレスか姓が表示されているか(別人・空欄で送らない)。"""
    return str(prof.get("email", "")) in body or str(prof.get("last_name", "")) in body

SNS_STEP = re.compile(r"(公式アカウント.{0,20}フォロー|をフォロー|引用(RT|リポスト|ポスト)|リポスト|ハッシュタグ|#\S+.{0,10}(を)?(つけて|付けて)投稿|Instagram.{0,20}(投稿|フォロー)|LINE.{0,10}友(だち|達)追加)")
WEB_FORM = re.compile(r"(応募フォーム|専用フォーム|WEB応募|Web応募|ウェブ応募|フォームから|フォームより|応募はこちら|応募する)")
def sns_only(body):
    """X・Instagram・LINE で応募するキャンペーン(Muse の担当)ならその理由を返す。Web 応募も選べるなら空。"""
    steps = SNS_STEP.findall(body)
    if len(steps) >= 2 and not WEB_FORM.search(re.sub(r"(当選者|ご当選|賞品送付先|発送先)[^。]{0,40}フォーム", "", body)):
        return "SNS(X/Instagram/LINE)で応募する懸賞のため対象外(Museの担当)"
    return ""

NEEDS_PROOF = re.compile(r"(レシート(の|を)?(画像|写真|撮影|アップロード|添付|送付)|(ご?利用|購入|ご?搭乗)(の)?証明|購入証明|シリアル(コード|ナンバー)(の)?入力|"
                         r"LINE(公式)?(アカウント)?を(友だち|友達)(追加|登録)の上|友だち追加(が|を)必要|友だち追加して応募|(ご?購読|ご?購入|ご?愛読)いただいた(方|皆様)(へ|を対象|限定)|届いたメールに記載(の|され)(ている)?URL|メール(に記載|で届く)(の|され)?(た)?URLから(必要事項|入力))")
def not_automatable(body):
    """購入・レシート・LINE友だち追加が前提の懸賞は自動では応募できない(毎回の再試行を避けるため先に除外)。"""
    m = NEEDS_PROOF.search(body)
    return f"購入証明・レシート・LINE登録が必要な懸賞のため対象外({m.group(0)[:20]})" if m else ""

class TempDown(Exception): pass
def under_maintenance(page):
    """フォーム提供側が緊急メンテナンス中か(入力欄が無く、メンテナンスの告知だけがある)。"""
    try:
        t = page.inner_text("body")[:1500]
        if count_inputs(page) == 0 and re.search(r"(メンテナンス(中|を行なって|を実施)|ただいま.{0,6}メンテ|サービス(を)?一時(停止|休止)|アクセスが集中)", t):
            return "メンテナンス中のため後で再試行"
    except Exception: pass
    return ""

def wizard(top, page, c, prof, cfg, auto):
    """クイズ→個人情報入力→確認→完了 のような複数画面を最大5画面まで進める。"""
    context = (c["title"] or "") + "\n" + top.inner_text("body")[:4000]
    filled_total, qa_all = 0, []
    for step in range(5):
        page = form_frame(top, cfg) if not is_form(top) else top
        if why := check_blockers(top, cfg): raise RuntimeError(why)
        if page is not top and (why := check_blockers(page, cfg)): raise RuntimeError("iframe: " + why)
        if gforms.is_gform(page):
            n, gqs = gforms.fill(page, prof); filled_total += n
            if prof.get("agree_terms"): pass
            qs = [dict(id=str(q["i"]), kind=q["kind"], question=q["title"], options=q["options"], required=q["required"], _g=q) for q in gqs]
        else:
            n = fill(page, prof, cfg); filled_total += n
            qs = survey.collect(page, None)
        if qs:
            # アンケート・クイズの必須回答は、自動では作らず「Claudeがチャットで仕上げる」枠に回す
            req = [q for q in qs if q["required"]]
            try:
                ptext = context + "\n" + page.inner_text("body")
                ans = survey.answer([{k: v for k, v in q.items() if k != "_g"} for q in qs], ptext, c["title"] or "", prof, cfg)
                ans = survey.refine([q for q in qs], ans, ptext, c["title"] or "", prof, cfg)
            except Exception as ex:
                if req: raise ManualNeeded(f"アンケート/クイズあり({len(req)}問): Claudeが仕上げ({str(ex)[:40]})")
                ans = {}
            if gforms.is_gform(page):
                qa, missing = [], []
                for q in qs:
                    v = ans.get(q["id"])
                    if v in (None, "", []):
                        if q["required"]: missing.append(q["question"][:40])
                        continue
                    try: gforms.choose(page, q["_g"], v); qa.append({"q": q["question"][:120], "a": v})
                    except Exception: missing.append(q["question"][:40]) if q["required"] else None
            else:
                qa, missing = survey.apply(page, qs, ans)
            qa_all += qa
            if missing: raise ManualNeeded(f"AIが答えられない必須質問あり: Claudeが仕上げ {missing[:2]}")
        empty = [hint(el)[:25] for el in page.query_selector_all("[required]:not([type=checkbox]):not([type=radio])")
                 if el.is_visible() and not el.evaluate("e => e.value")]
        if empty: raise RuntimeError(f"未入力の必須項目あり(自動では埋められない): {empty[:3]}")
        if step == 0 and n == 0 and not qs: raise RuntimeError(f"入力欄を十分に特定できず見送り(0項目) {diag(top)}")
        btn = find_submit(page) or (find_submit(top) if page is not top else None)
        if not btn: raise RuntimeError(f"送信ボタンが見つからない(画面{step + 1}) {top.url[:70]}")
        if n > 0 and (probs := audit(page, prof)):
            raise ManualNeeded(f"送信前チェックで不一致のため未送信: Claudeが仕上げ {probs[:2]}")
        if n == 0 and filled_total >= 3 and re.search(r"(確認|confirm)", top.url + page.inner_text("body")[:600], re.I) \
           and not confirm_ok(page.inner_text("body") + " " + top.inner_text("body"), prof):
            raise ManualNeeded("確認画面に本人の情報が見当たらないため未送信: Claudeが仕上げ")
        if not auto:
            input(f"[{c['title']}] 内容を確認して送信し、Enterで次へ ▶ "); return "entered", "手動送信", qa_all
        safe_click(btn)
        try: top.wait_for_load_state("domcontentloaded", timeout=20000)
        except Exception: pass
        time.sleep(3)
        body = top.inner_text("body") + (" " + page.inner_text("body") if page is not top else "")
        if DONE.search(body) and filled_total >= 3: return "entered", f"自動送信(完了画面を確認・{step + 1}画面)", qa_all
        if m := ERR.search(body):
            raise RuntimeError("送信時のエラー表示: " + re.search(r".{0,30}" + re.escape(m.group(0)) + r".{0,20}", body).group(0))
        context += "\n" + body[:2000]
    if filled_total >= 3:
        last = re.sub(r"\s+", " ", top.inner_text("body"))[:300]
        confirm = bool(re.search(r"(確認|confirm)", top.url + last, re.I))
        return "entered?", ("確認画面で止まった可能性(未送信かも)" if confirm else "完了画面を確認できず") + f" {top.url[:70]}", qa_all
    raise RuntimeError(f"個人情報の入力欄にたどり着けず {diag(top)}")

def scrub(text, prof):
    """記録・ログに個人情報が残らないようにする(リポジトリ公開に備えて)。URLのクエリも消す。"""
    t = re.sub(r"(https?://[^\s?#'\]]+)[?#][^\s'\]]*", r"\1", str(text))
    vals = set()
    for k, v in (prof or {}).items():
        if k in ("agree_terms", "gender", "age", "birth_year", "birth_month", "birth_day", "survey_notes") or v in (None, ""): continue
        s = str(v).strip(); vals.add(s); vals.add(re.sub(r"\D", "", s) if re.search(r"\d{3,}", s) else s)
        vals.update(p for p in re.split(r"[\s　\-]+", s) if len(p) >= 2 and not (p.isdigit() and len(p) < 4))
    for s in sorted((v for v in vals if v and len(v) >= 2), key=len, reverse=True):
        t = t.replace(s, "＊")
    t = re.sub(r"\d{2,4}[-－]\d{2,4}[-－]\d{3,4}", "＊", t)       # 電話番号らしきもの
    t = re.sub(r"〒?\s?\d{3}[-－]\d{4}", "＊", t)                  # 郵便番号らしきもの
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "＊", t)              # メールアドレスらしきもの
    return t

def run(args):
    cfg = yaml.safe_load(open("config.yaml")); prof = yaml.safe_load(open("profile.yaml")); db = connect()
    if not isinstance(prof, dict) or not prof.get("email"):
        sys.exit("profile.yaml が空です。GitHub の Secret「PROFILE_YAML」が未登録か、名前が違います。応募を中止しました。")
    # 以前に許可外ドメインで承認済みになったものを除外
    for r_ in db.execute("SELECT id, entry_url, sponsor FROM campaigns WHERE status IN ('new','approved')").fetchall():
        ok, why = host_ok(r_["entry_url"], cfg, r_["sponsor"] or "")
        if not ok: db.execute("UPDATE campaigns SET status='skipped', note=? WHERE id=?", (why, r_["id"]))
    db.commit()
    # 失敗の再挑戦: 「入力欄が見つからない」などの技術的な失敗だけを、コードを改良した(ENTRY_REV を上げた)ときに1回だけやり直す。
    # (購入・ログイン・SNS・レシートなど、自動では取れないものは再試行しない)
    RETRY_REASONS = ("入力欄", "個人情報の入力欄", "Page.goto", "NoneType", "AIの", "ElementHandle", "Timeout", "許可リスト外", "Expecting value", "購入・決済・費用の可能性", "購入・決済・費用の可能性: 手数料", "購入・決済・費用の可能性: 有料")
    for r_ in db.execute("SELECT id, note FROM campaigns WHERE status='failed'").fetchall():
        m = re.match(r"^\[再(?:r(\d+))?\]\s*", r_["note"] or ""); body = (r_["note"] or "")[m.end():] if m else (r_["note"] or "")
        done_rev = int(m.group(1) or 0) if m else -1
        if any(body.startswith(w) for w in RETRY_REASONS) and done_rev < ENTRY_REV:
            db.execute("UPDATE campaigns SET status='approved', note='再挑戦' WHERE id=?", (r_["id"],))
    # 以前の記録で CAPTCHA により失敗扱いだったものは「手動で仕上げ」に移す
    db.execute("UPDATE campaigns SET status='captcha', note='reCAPTCHAなどの確認あり: 手動で仕上げ' WHERE status='failed' AND note LIKE '%captcha%'")
    # 手動で送信済み(manual_done.txt にURLを書いたもの)は応募済みにする
    try:
        for u in [l.strip() for l in open("manual_done.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]:
            db.execute("UPDATE campaigns SET status='entered', note='手動で送信(CAPTCHA)' WHERE entry_url=? AND status!='entered'", (u,))
    except FileNotFoundError: pass
    # Muse が応募済みの公式ページ(muse_done.txt)。毎月更新のページ(id が monthly- で始まる)はその月の分だけ見送る
    try:
        for l in [l.strip() for l in open("muse_done.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]:
            ym, _, u = l.partition("|")
            db.execute("UPDATE campaigns SET status='skipped', note='Museが応募済み(共有ログ)のため見送り' WHERE entry_url=? AND status IN ('new','approved','failed') "
                       "AND (id NOT LIKE 'monthly-%' OR id LIKE ?)", (u, f"%-{ym}"))
    except FileNotFoundError: pass
    if cfg.get("auto_approve"): db.execute("UPDATE campaigns SET status='approved' WHERE status='new'"); db.commit()
    done_today = db.execute("SELECT COUNT(*) FROM campaigns WHERE status IN ('entered','entered?') "
                            "AND date(updated, '+9 hours') = date('now', '+9 hours')").fetchone()[0]
    limit = max(0, min(cfg["max_entries_per_run"], cfg.get("daily_cap", 30) - done_today))
    print(f"本日の応募済み {done_today} 件 / 今回の上限 {limit} 件")
    # 送信まで行けなかった分を補うため、上限の3倍まで候補を試す
    rows = db.execute("SELECT * FROM campaigns WHERE status='approved' ORDER BY priority DESC, deadline LIMIT ?",
                      (limit * 3,)).fetchall()
    auto = cfg["auto_submit"] and not args.review
    with sync_playwright() as p:
        b = p.chromium.launch(headless=auto)
        sent = 0; already = load_already()
        for c in rows:
            if sent >= limit: break
            if why := prefs.excluded(c["title"] or ""):
                db.execute("UPDATE campaigns SET status='skipped', note=? WHERE id=?", (why, c["id"]))
                db.commit(); print("skip", c["title"], why); continue
            if (why := notion_log.duplicate(c["title"] or "", c["entry_url"])):
                db.execute("UPDATE campaigns SET status='skipped', note=? WHERE id=?", (why, c["id"]))
                db.commit(); print("skip(共有ログ)", c["title"], why); continue
            if already_entered(c, already):
                db.execute("UPDATE campaigns SET status='skipped', note='他のサービス等で応募済み(already_entered.txt)' WHERE id=?", (c["id"],))
                db.commit(); print("skip(応募済み)", c["title"]); continue
            page = top = b.new_page(user_agent=cfg["user_agent"]); qa = []
            SESSION_TRUSTED.clear(); SESSION_BASES.clear()
            try:
                ok, why = host_ok(c["entry_url"], cfg, c["sponsor"] or "")
                if not ok: raise RuntimeError(why)
                SESSION_BASES.add(base_domain(urlparse(c["entry_url"]).hostname))   # host_ok を通った応募ページと同じ組織のドメイン
                goto(page, c["entry_url"], cfg)
                if why == "主催者確認つき":
                    # 許可リスト外のドメインは、ページ内に主催者名がある(=公式ページ)ときだけ続ける
                    core = sponsor_core(c["sponsor"])
                    if core not in page.inner_text("body"): raise RuntimeError(f"主催者名({core})がページに見当たらないため見送り")
                    SESSION_TRUSTED.add((urlparse(page.url).hostname or "").lower())
                body0 = page.inner_text("body")[:20000].lower()
                hit = next((ws for ws in already if all(w.lower() in body0 for w in ws)), None)
                if hit: raise AlreadyEntered("他のサービス等で応募済み(ページ内に「" + " ".join(hit) + "」)")
                if why := notion_log.duplicate(c["title"] or "", page.url): raise AlreadyEntered(why)
                if why := sns_only(page.inner_text("body")[:20000]): raise AlreadyEntered(why)
                if why := not_automatable(page.inner_text("body")[:20000]): raise AlreadyEntered(why)
                if why := region.restricted(page.inner_text("body")[:20000], prof.get("prefecture", "")): raise AlreadyEntered(why)
                if re.search(r"フリーメール(アドレス)?(を除く|は(ご)?(利用|使用)?(不可|できません|お断り)|不可)", page.inner_text("body")[:20000]) and \
                   re.search(r"@(gmail|yahoo|ymail|outlook|hotmail|icloud|me|live|aol)\.", str(prof.get("email", "")), re.I):
                    raise AlreadyEntered("フリーメール不可のため対象外")
                if why := check_blockers(page, cfg): raise RuntimeError(why)
                if why := under_maintenance(page): raise TempDown(why)
                if find_form_page(page, cfg):
                    if not form_host_ok(page.url, cfg): raise RuntimeError("フォームが許可外ドメインに移動")
                    if why := check_blockers(page, cfg): raise RuntimeError(why)
                if why := under_maintenance(page): raise TempDown(why)
                status, note, qa = wizard(top, page, c, prof, cfg, auto)
            except AlreadyEntered as e:
                status, note = "skipped", str(e)
            except TempDown as e:
                status, note = "approved", str(e)   # 失敗にせず、次回また試す
            except (CaptchaNeeded, ManualNeeded) as e:
                status, note = "captcha", str(e)
            except Exception as e:
                if "Download is starting" in str(e):   # PDFなどのファイルへのリンクは応募フォームではない
                    status, note = "skipped", "ダウンロード(PDF等)のページで応募フォームではないため対象外"
                else:
                    status, note = "failed", str(e)[:200]
                    if c["note"] == "再挑戦": note = f"[再r{ENTRY_REV}] " + note   # 再挑戦は ENTRY_REV ごとに1回まで
            note = scrub(note, prof)
            db.execute("UPDATE campaigns SET status=?, note=?, answers=?, updated=CURRENT_TIMESTAMP WHERE id=?",
                       (status, note, json.dumps(locals().get("qa") or [], ensure_ascii=False), c["id"]))
            db.commit(); print(status, c["title"], note); top.close()
            if status.startswith("entered"):
                sent += 1
                notion_log.add(c["title"] or "", c["entry_url"], "応募済み" if status == "entered" else "未確認",
                               deadline=c["deadline"] or "", memo=("GitHub自動応募。" + note)[:200])
        b.close()

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list"); a = sub.add_parser("approve"); a.add_argument("ids", nargs="+")
    r = sub.add_parser("run"); r.add_argument("--review", action="store_true")
    args = ap.parse_args(); db = connect()
    if args.cmd == "list":
        for r_ in db.execute("SELECT * FROM campaigns WHERE status IN ('new','approved') ORDER BY deadline"):
            print(r_["id"], r_["status"], r_["deadline"], r_["title"][:40], r_["entry_url"])
    elif args.cmd == "approve":
        for i in args.ids: db.execute("UPDATE campaigns SET status='approved' WHERE id=?", (i,))
        db.commit(); print("承認:", *args.ids)
    else: run(args)

if __name__ == "__main__": main()
