"""承認済みキャンペーンの応募フォームに本人情報を入力する。
- CAPTCHA・ログイン・決済・SNS連携を検知したら応募せず見送る(回避しない)
- 規約に自動応募禁止の語があれば見送る
- auto_submit=false(既定)は入力後ブラウザを開いたまま止まり、本人が確認して送信
"""
import os, re, sys, time, yaml, argparse
from playwright.sync_api import sync_playwright
from db import connect
import json, survey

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
BLOCK_SELECTORS = ["iframe[src*='recaptcha']", "iframe[src*='hcaptcha']", ".g-recaptcha",
                   ".h-captcha", "[class*='captcha' i]", "input[type=password]"]

def hint(el):
    return " ".join(filter(None, [el.get_attribute(a) for a in ("name", "id", "placeholder", "aria-label", "title")]) ) + " " + \
           (el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '') || (e.closest('tr,dl,.form-group,div')||{}).innerText || ''")[:60])

from urllib.parse import urlparse, urljoin
TRUSTED_SUFFIX = (".co.jp", ".or.jp", ".go.jp", ".lg.jp", ".ac.jp", ".ne.jp")
SHORTENERS = ("bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd")
PAY_TERMS = ["クレジットカード", "カード番号", "セキュリティコード", "お支払い方法", "お支払方法", "決済", "代金引換", "代引",
             "銀行振込", "コンビニ払い", "カートに入れる", "カートに追加", "ご購入手続き", "注文確定", "送料", "参加費", "手数料", "有料"]

def load_trusted():
    try: return [l.strip().lower() for l in open("trusted_domains.txt") if l.strip() and not l.startswith("#")]
    except FileNotFoundError: return []

def under(h, d): return h == d or h.endswith("." + d)

def host_ok(url, cfg):
    """https かつ、trusted_domains.txt(公式・大手・老舗)か allowed_domains に載るドメインのみ許可。"""
    u = urlparse(url); h = (u.hostname or "").lower()
    if u.scheme != "https": return False, "httpsではない"
    if h in SHORTENERS: return False, "短縮URL"
    if any(under(h, d) for d in cfg.get("blocked_domains", [])): return False, "ブロック対象ドメイン"
    allowed = load_trusted() + [d.lower() for d in cfg.get("allowed_domains", [])]
    if any(under(h, d) for d in allowed): return True, ""
    if not cfg.get("strict_mode", True) and h.endswith(TRUSTED_SUFFIX): return True, ""
    return False, f"許可リスト外のドメイン: {h}"

def check_blockers(page, cfg):
    ok, why = host_ok(page.url, cfg) if page.url.startswith("http") else (True, "")
    if not ok: return why
    body0 = re.sub(r"送料(無料|は?(当社|弊社|主催者|当方)(が)?負担|込み)", "", page.inner_text("body"))
    for w in PAY_TERMS:
        if w in body0: return f"購入・決済・費用の可能性: {w}"
    for sel in BLOCK_SELECTORS:
        if page.query_selector(sel): return f"CAPTCHA/ログイン検知: {sel}"
    body = page.inner_text("body")
    for w in (cfg["forbidden_terms"] if cfg.get("respect_bot_ban", True) else []):
        if w in body and re.search(w + r".{0,20}(禁止|無効|失格|ご遠慮)|(禁止|無効|失格).{0,20}" + w, body, re.S):
            return f"自動応募を禁止する記載の可能性: {w}"
    if page.query_selector("input[name*='card' i], input[autocomplete*='cc-']"): return "クレジットカード入力欄"
    if page.query_selector("input[type=file]"): return "ファイル添付(作品提出など)が必要"
    return ""

def fill(page, prof, cfg):
    filled = 0
    for el in page.query_selector_all("input:not([type=hidden]):not([type=submit]):not([type=checkbox]):not([type=radio]), select, textarea"):
        if not el.is_visible(): continue
        if el.evaluate("e => e.tagName") == "TEXTAREA" and not re.search(r"(住所|address)", hint(el), re.I): continue
        h = hint(el)
        for key, pat in RULES:
            if re.search(pat, h, re.I):
                v = str(prof.get(key, ""))
                if not v: break
                if el.evaluate("e => e.tagName") == "SELECT":
                    try: el.select_option(label=v)
                    except Exception: el.select_option(value=v)
                else: el.fill(v)
                el.evaluate("e => e.dataset.kenshoFilled = '1'")
                filled += 1; break
    if prof.get("agree_terms"):
        for cb in page.query_selector_all("input[type=checkbox]"):
            if cb.is_visible() and re.search(r"(同意|規約|個人情報|プライバシー)", hint(cb)): cb.check()
    return filled

ENTRY_LINK = re.compile(r"(応募(する|フォーム|はこちら|画面|ページ)?|エントリー|ご応募|応募に進む|今すぐ応募)")

def count_inputs(page):
    return len([el for el in page.query_selector_all("input:not([type=hidden]):not([type=submit]):not([type=checkbox]):not([type=radio]), textarea")
                if el.is_visible()])

def goto(page, url, cfg):
    page.goto(url, timeout=45000, wait_until="domcontentloaded")
    try: page.wait_for_load_state("networkidle", timeout=10000)
    except Exception: pass
    time.sleep(cfg["request_interval_sec"])

def find_form_page(page, cfg):
    """フォームがないページなら「応募する」等のリンクを1回だけたどる(許可ドメイン内のみ)。"""
    if count_inputs(page) >= 3: return ""
    for a in page.query_selector_all("a[href], button"):
        try:
            if not a.is_visible(): continue
            t = (a.inner_text() or "").strip()[:30]
        except Exception: continue
        if not t or not ENTRY_LINK.search(t) or re.search(r"(結果|当選者|発表|規約|終了)", t): continue
        href = a.get_attribute("href")
        if href:
            url = urljoin(page.url, href)
            if not host_ok(url, cfg)[0]: continue
            goto(page, url, cfg)
        else:
            a.click(); time.sleep(cfg["request_interval_sec"])
        if count_inputs(page) >= 3: return t
        page.go_back() if href else None
    return ""

def form_frame(page, cfg):
    """入力欄が最も多いフレーム(本体または許可ドメインの iframe)を返す。"""
    best, bn = page, count_inputs(page)
    for f in page.frames[1:]:
        try:
            if not host_ok(f.url, cfg)[0]: continue  # https・許可ドメインのみ
            n = count_inputs(f)
            if n > bn: best, bn = f, n
        except Exception: continue
    return best

def diag(page):
    try:
        return f"[フォーム{len(page.query_selector_all('form'))}個/入力欄{count_inputs(page)}/iframe{len(page.query_selector_all('iframe'))}] {page.url[:80]}"
    except Exception: return ""

def run(args):
    cfg = yaml.safe_load(open("config.yaml")); prof = yaml.safe_load(open("profile.yaml")); db = connect()
    if not isinstance(prof, dict) or not prof.get("email"):
        sys.exit("profile.yaml が空です。GitHub の Secret「PROFILE_YAML」が未登録か、名前が違います。応募を中止しました。")
    # 以前に許可外ドメインで承認済みになったものを除外
    for r_ in db.execute("SELECT id, entry_url FROM campaigns WHERE status IN ('new','approved')").fetchall():
        ok, why = host_ok(r_["entry_url"], cfg)
        if not ok: db.execute("UPDATE campaigns SET status='skipped', note=? WHERE id=?", (why, r_["id"]))
    db.commit()
    db.execute("UPDATE campaigns SET status='approved', note='再挑戦' WHERE status='failed' AND (note LIKE '入力欄%' OR note LIKE 'Page.goto%' OR note LIKE '%送料%' OR note LIKE '%NoneType%')")
    if cfg.get("auto_approve"): db.execute("UPDATE campaigns SET status='approved' WHERE status='new'"); db.commit()
    rows = db.execute("SELECT * FROM campaigns WHERE status='approved' ORDER BY priority DESC, deadline LIMIT ?",
                      (cfg["max_entries_per_run"],)).fetchall()
    auto = cfg["auto_submit"] and not args.review
    with sync_playwright() as p:
        b = p.chromium.launch(headless=auto)
        for c in rows:
            page = top = b.new_page(user_agent=cfg["user_agent"]); qa = []
            try:
                ok, why = host_ok(c["entry_url"], cfg)
                if not ok: raise RuntimeError(why)
                goto(page, c["entry_url"], cfg)
                if why := check_blockers(page, cfg): raise RuntimeError(why)
                if find_form_page(page, cfg):
                    if not host_ok(page.url, cfg)[0]: raise RuntimeError("フォームが許可外ドメインに移動")
                    if why := check_blockers(page, cfg): raise RuntimeError(why)
                page = form_frame(page, cfg) if count_inputs(page) < 3 else page
                if page is not top:
                    if why := check_blockers(page, cfg): raise RuntimeError("iframe: " + why)
                n = fill(page, prof, cfg)
                qa = []
                qs = survey.collect(page, None)
                if qs:
                    if not os.environ.get("GITHUB_TOKEN") and any(q["required"] for q in qs):
                        raise RuntimeError("アンケート必須(AI未設定のため見送り)")
                    ans = survey.answer(qs, page.inner_text("body"), c["title"] or "", prof, cfg)
                    qa, missing = survey.apply(page, qs, ans)
                    if missing: raise RuntimeError(f"本人の事実が必要な質問があり見送り: {missing[:2]}")
                empty = [hint(el)[:25] for el in page.query_selector_all("[required]:not([type=checkbox]):not([type=radio])")
                         if el.is_visible() and not el.evaluate("e => e.value")]
                if empty: raise RuntimeError(f"未入力の必須項目あり(自動では埋められない): {empty[:3]}")
                if n < 3: raise RuntimeError(f"入力欄を十分に特定できず見送り({n}項目) {diag(page)}")
                btn = page.query_selector("button[type=submit], input[type=submit]")
                if auto and btn:
                    btn.click(); page.wait_for_load_state(); time.sleep(3)
                    # 確認画面があれば、もう一度だけ送信
                    body = page.inner_text("body")
                    if re.search(r"(確認|内容をご確認)", body) and not re.search(r"(完了|ありがとう|受け付け)", body):
                        b2 = page.query_selector("button[type=submit], input[type=submit]")
                        if b2: b2.click(); page.wait_for_load_state(); time.sleep(3); body = page.inner_text("body")
                    if re.search(r"(完了|ありがとう|受け付けました|受付けました|応募が完了)", body): status, note = "entered", "自動送信(完了画面を確認)"
                    else: status, note = "entered?", f"送信したが完了画面を確認できず {page.url[:80]}"
                else:
                    input(f"[{c['title']}] 内容を確認して送信し、Enterで次へ ▶ "); status, note = "entered", "手動送信"
            except Exception as e:
                status, note = "failed", str(e)[:200]
                if c["note"] == "再挑戦": note = "[再] " + note   # 再挑戦は1回まで
            db.execute("UPDATE campaigns SET status=?, note=?, answers=?, updated=CURRENT_TIMESTAMP WHERE id=?",
                       (status, note, json.dumps(locals().get("qa") or [], ensure_ascii=False), c["id"]))
            db.commit(); print(status, c["title"], note); top.close()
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
