import sys, os, yaml, pathlib; sys.path.insert(0, ".")
from playwright.sync_api import sync_playwright
import entry
cfg = yaml.safe_load(open("config.yaml")); prof = yaml.safe_load(open("profile.example.yaml")); prof["agree_terms"] = True
T = pathlib.Path("tests").resolve()
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto(f"file://{T}/form.html"); assert entry.check_blockers(pg, cfg) == ""
    n = entry.fill(pg, prof, cfg); print("filled", n)
    v = {e.get_attribute("name"): e.input_value() for e in pg.query_selector_all("input:not([type=checkbox]), select")}
    print(v); assert v["sei_x"] == "山田" and v["mei_x"] == "太郎" and v["kana1"] == "ヤマダ" and v["kana2"] == "タロウ"
    assert v["mail"] == "you@example.com" and v["zip"] == "1000001" and v["pref"] == "東京都"
    assert pg.query_selector("input[type=checkbox]").is_checked()
    pg.goto(f"file://{T}/captcha.html")
    try: entry.check_blockers(pg, cfg); raise SystemExit("captcha not detected")
    except entry.CaptchaNeeded: print("captcha ok")
    b.close()
print("PASS")
cfg2 = yaml.safe_load(open("config.yaml"))
for u, exp in [("https://www.kao.com/jp/campaign/", True), ("https://evilkao.com/x", False), ("https://www.romance.co.jp/x", True), ("https://www.lion.co.jp/", True), ("http://a.co.jp", False), ("https://evil-prize.xyz/a", False), ("https://bit.ly/x", False)]:
    assert entry.host_ok(u, cfg2)[0] == exp, u
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.set_content("<form><input name='mail'><p>クレジットカード番号を入力</p></form>")
    print(entry.check_blockers(pg, cfg2)); assert "決済" in entry.check_blockers(pg, cfg2)
    b.close()
print("PASS2")
# 送信前チェック: 正しく入力した状態は合格、取り違えは不合格
import survey
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto(f"file://{T}/form.html"); entry.fill(pg, prof, cfg)
    assert entry.audit(pg, prof) == [], entry.audit(pg, prof)
    pg.set_content("<form><label>メールアドレス<input name='m' value='09012345678'></label>"
                   "<label>電話番号<input name='t' value='0311112222'></label><label>フリガナ<input name='k' value='山田'></label></form>")
    pr = entry.audit(pg, prof); print(pr); assert len(pr) == 3
    # 郵便番号の自動入力で番地が消えた住所は不合格、番地ありは合格
    pg.set_content("<form><label>都道府県に続くご住所<input name='a' value='千代田区'></label></form>")
    pr = entry.audit(pg, prof); print(pr); assert len(pr) == 1 and "住所" in pr[0]
    pg.set_content(f"<form><label>都道府県に続くご住所<input name='a' value='千代田区{prof['address']}'></label></form>")
    assert entry.audit(pg, prof) == [], entry.audit(pg, prof)
    b.close()
page = "北海道 The プレミアムケーキ フロマージュブリュレ を300名様にプレゼント。濃厚なクリームチーズと北海道産生クリームを使用。"
good = "北海道産の生クリームとクリームチーズを使ったフロマージュブリュレ、写真を見ただけで濃厚さが伝わってきて心が躍りました。毎月こうして素敵なプレゼントを企画してくださることに感謝しています。当選したらぜひ家でゆっくり味わってみたいです。"
assert survey.check_comment({}, good, page, prof) == "", survey.check_comment({}, good, page, prof)
assert "体験" in survey.check_comment({}, "いつも食べています。フロマージュブリュレが大好きで、北海道のケーキは家族みんなのお気に入りです。これからも応援しています！とても楽しみです。", page, prof)
assert survey.check_comment({}, "応援しています。", page, prof) == "短すぎる"
assert "触れていない" in survey.check_comment({}, "素敵な企画をありがとうございます。いつも楽しく拝見しております。これからも素晴らしい企画を期待しています。当選を心から願っております、よろしくお願いします。", page, prof)
print("PASS3")
# 自動では取れない懸賞の判定(購入証明・LINE登録)と、メンテナンス中の検出
assert entry.not_automatable("応募には対象交通機関のご利用証明が必要です。ご搭乗券を添付"), "利用証明"
assert entry.not_automatable("レシートの画像をアップロードしてください")
assert entry.not_automatable("公式LINEアカウントを友だち追加して応募")
assert entry.not_automatable("お名前とメールアドレスを入力して応募してください") == ""
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.set_content("<body>ただいま、12月11日から緊急メンテナンスを行なっております。</body>")
    assert entry.under_maintenance(pg), "メンテ検出"
    pg.set_content("<body><h1>メンテナンスのお知らせ</h1><form><input name=a><input name=b><input name=c></form></body>")
    assert entry.under_maintenance(pg) == "", "入力欄があればメンテ扱いにしない"
    b.close()
print("PASS4")
# 応募ページと同じ組織の別サブドメインのフォームを許可する(例: www.yamagata.nmai.org -> ss.nmai.org)
cfgt = {"blocked_domains": [], "strict_mode": True}
assert entry.base_domain("www.yamagata.nmai.org") == "nmai.org" and entry.base_domain("www.jaiwate.or.jp") == "jaiwate.or.jp"
assert not entry.form_host_ok("https://ss.nmai.org/x", cfgt)
entry.SESSION_BASES.add("nmai.org")
assert entry.form_host_ok("https://ss.nmai.org/x", cfgt) and not entry.form_host_ok("http://ss.nmai.org/x", cfgt)
assert not entry.form_host_ok("https://evil-nmai.org/x", cfgt)
entry.SESSION_BASES.clear()
print("PASS5")

# PASS6: Microsoft Forms を応募フォーム置き場として許可
import entry as _e6
assert _e6.form_host_ok("https://forms.cloud.microsoft/Pages/ResponsePage.aspx?id=x", {}), "MS Forms"
assert not _e6.form_host_ok("http://forms.cloud.microsoft/x", {}), "http不可"
print("PASS6")

# PASS7: メール認証の二段階応募・新フォーム置き場
import entry as _e7
assert _e7.not_automatable("応募フォームでメールアドレスを登録後、届いたメールに記載のURLから必要事項を入力し"), "mail-url"
assert _e7.form_host_ok("https://i-moni.jp/enquete/1/", {}), "i-moni"
print("PASS7")

# PASS8: 雑誌系フォームの許可と「購読者限定」の見送り
import entry as _e8
assert _e8.form_host_ok("https://from.shinyusha.co.jp/n/form/zrpb/x", {}), "shinyusha form"
assert _e8.not_automatable("「週刊文春WOMAN」をご購読いただいた方へ、アンケートを実施しております"), "購読者限定"
assert not _e8.not_automatable("アンケートにお答えいただいた方の中から抽選でプレゼント"), "通常アンケートは対象"
print("PASS8")

# PASS9: 雑誌・団体のフォーム置き場
import entry as _e9
assert _e9.form_host_ok("https://ws.formzu.net/fgen/S1/", {}), "formzu"
assert _e9.form_host_ok("https://logoform.jp/form/8vMX/1", {}), "logoform"
print("PASS9")

# PASS10: ログ分析で見つかったフォーム置き場
import entry as _e10
for u in ("https://pro.form-mailer.jp/fms/78a648d6358611", "https://www14.webcas.net/form/pub/okashinavi/quiz1", "https://rsch.jp/fe154f571e32a"):
    assert _e10.form_host_ok(u, {}), u
assert not _e10.form_host_ok("http://rsch.jp/x", {}), "http不可"
print("PASS10")

# PASS11: 応募リンクの文言を拡張(ログ分析)
import entry as _e11
for t in ("アンケートフォームに進む", "プレゼントに応募", "クイズをはじめる", "投票する", "応募フォームへ"):
    assert _e11.ENTRY_LINK.search(t), t
assert not _e11.ENTRY_LINK.search("会社概要"), "無関係リンクは対象外"
print("PASS11")

# PASS12: muse_done.txt の月別・重複回避(SQLの動作確認)
import sqlite3 as _sq
_db = _sq.connect(":memory:"); _db.execute("create table campaigns(id,entry_url,status,note)")
for _r in [("monthly-x-202612", "https://a/", "approved"), ("monthly-x-202701", "https://a/", "approved"), ("c1", "https://a/", "approved"), ("c2", "https://b/", "approved")]:
    _db.execute("insert into campaigns values(?,?,?,'')", _r)
_db.execute("UPDATE campaigns SET status='skipped' WHERE entry_url=? AND status IN ('new','approved','failed') AND (id NOT LIKE 'monthly-%' OR id LIKE ?)", ("https://a/", "%-202612"))
assert dict(_db.execute("select id,status from campaigns").fetchall()) == {"monthly-x-202612": "skipped", "monthly-x-202701": "approved", "c1": "skipped", "c2": "approved"}
print("PASS12")

# PASS13: 手数料・参加費無料などの記述では「購入」と誤判定しない / koubo の「審査員: 抽選」で作品募集と誤判定しない
import entry as _e
assert "手数料" not in _e.benign_fees_removed("インターネット接続に必要な通信料・手数料はお客様のご負担となります。")
assert "手数料" not in _e.benign_fees_removed("ご応募の手数料はかかりません。")
assert "有料" in _e.benign_fees_removed("有料会員限定のプレゼント")
assert "クレジットカード" in _e.benign_fees_removed("クレジットカード番号を入力")
import discover as _d
_html = "<html><title>関西電気保安協会 ホアンくんクイズ</title><body><h1>関西電気保安協会 ホアンくんクイズ</h1>締切日\n2026年12月31日(木)\n正解者の中から抽選で10名さまにQUOカード千円分を進呈\n応募時の会員登録\n不要\n審査員\n抽選\n<a href='https://www.ksdh.or.jp/form/quiz/'>主催者サイト</a></body></html>"
_c = _d.parse(_html, "https://koubo.jp/contest/399107")
assert _c and not _c.get("contest") and _c["entry_url"].endswith("/form/quiz/"), _c
print("PASS13")
