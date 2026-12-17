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
