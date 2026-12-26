"""収集: koubo.jp(サイトマップ)と Lucky Dip!(lucky.jp 新着一覧)。
koubo.jp のサイトマップから公募ページを辿り、会員登録不要の懸賞を収集する。
robots.txt の許可範囲(/contest/<id>)のみ、間隔を空けて取得する。"""
import re, time, datetime, argparse, yaml, httpx
from bs4 import BeautifulSoup
from db import connect
from entry import host_ok

def get(client, url, cfg):
    time.sleep(cfg["request_interval_sec"])
    r = client.get(url, timeout=30, follow_redirects=True); r.raise_for_status(); return r.text

def contest_urls(client, cfg):
    idx = get(client, "https://koubo.jp/sitemap/index.xml", cfg)
    maps = re.findall(r"<loc>([^<]+)</loc>", idx)
    urls = []
    for m in maps:
        if "contest" not in m: continue
        urls += [u for u in re.findall(r"<loc>([^<]+)</loc>", get(client, m, cfg))
                 if re.search(r"/contest/\d+$", u)]
    return sorted(urls, key=lambda u: -int(u.rsplit("/", 1)[1]))  # 新しい順

def field(text, label):
    m = re.search(label + r"\s*[-\s]*\s*([^\n]+)", text); return m.group(1).strip() if m else ""

PRIZE_WORDS = ["QUOカード", "クオカード", "図書カード", "読書カード", "商品券", "ギフト券", "ギフトカード", "金券", "電子マネー", "現金", "ポイント", "e-GIFT", "デジタルギフト"]
def prio(text):
    import prefs
    return sum(w.lower() in text.lower() for w in PRIZE_WORDS) + prefs.boost(text)

def parse(html, url):
    s = BeautifulSoup(html, "lxml"); text = s.get_text("\n", strip=True)
    if "締切済み" in text[:600]: return None
    cands = [m.get("content", "") for m in s.select("meta[property='og:title']")]
    cands += [h.get_text(strip=True) for h in s.find_all(["h1", "h2"])]
    cands += [s.title.get_text(strip=True).split("|")[0].strip()] if s.title else []
    title = next((t for t in cands if t and "コンペ情報なら" not in t and t != "Koubo"), "")
    signup = re.search(r"応募時の会員登録\s*\n?\s*(不要|必要)", text)
    src = next((a["href"] for a in s.find_all("a", href=True)
                if "主催者サイト" in a.get_text() and a["href"].startswith("http")), "")
    # 締切 = 「締切日」欄、無ければ「募集期間」の最後の日付(「11月25日 ~ 12月24日」の開始日を締切と取り違えない)
    dl = None
    m1 = re.search(r"締切日\s*\n?\s*(\d{4})年(\d+)月(\d+)日", text)
    if m1: dl = m1.groups()
    else:
        per = re.search(r"募集期間\s*\n?\s*([^\n]*(?:\n\s*[~～〜][^\n]*)?)", text)
        ds = re.findall(r"(\d{4})年(\d+)月(\d+)日", per.group(1)) if per else []
        dl = ds[-1] if ds else None
    deadline = f"{dl[0]}-{int(dl[1]):02d}-{int(dl[2]):02d}" if dl else ""
    # 作品募集(漫画・川柳・写真などのコンテスト)は除外し、プレゼント懸賞だけにする
    # サイドバーの一覧にもカテゴリリンクがあるため、タイトルと本文の語で判定する
    if re.search(r"(^X|Ｘ|ツイッター|Twitter|インスタ|Instagram|LINE|TikTok)\s*(プレゼント|キャンペーン|企画)|フォロー&|フォロー＆|リポスト", title):
        return dict(id=url.rsplit("/", 1)[1], koubo_url=url, title=title, entry_url="", deadline="", no_signup=0, contest=True)
    contest_word = re.search(r"(コンテスト|コンクール|作品|原稿|川柳|俳句|短歌|フォトコン|投稿|大賞|新人賞|コンペ|審査|"
                             r"名称|ネーミング|愛称|エッセイ|作文|小説|論文|標語|スローガン|デザイン|イラスト|写真|"
                             r"賞$|賞[\s　(（]|募集)", title)
    # koubo の詳細ページは全件に「作品規定」「募集内容」の見出しがあるため、見出しの有無ではなく中身で判定する
    rule = field(text, "作品規定")
    text_c = re.sub(r"審査員\s*\n?\s*抽選", "", text)   # koubo の「審査員: 抽選」はプレゼント懸賞にも付く欄
    contest_body = re.search(r"((作品|原稿)(を|の)?(応募|募集|提出)|審査員|選考方法|未発表|字数|文字以内|応募作品)", text_c) or \
                   re.search(r"(作品|原稿|サイズ|枚数|字数|データ形式|画素)", rule)
    present_word = re.search(r"(抽選で|名様|プレゼント|当たる|当選)", title + text)
    is_present = bool(present_word) and not contest_word and not contest_body
    if not is_present: return dict(id=url.rsplit("/", 1)[1], koubo_url=url, title=title, entry_url="", deadline="", no_signup=0, contest=True)
    pr = prio(title + text)
    sponsor = field(text, "主催者")[:60]
    return dict(priority=pr, id=url.rsplit("/", 1)[1], koubo_url=url, title=title, entry_url=src, sponsor=sponsor,
                deadline=deadline, no_signup=int(bool(signup and signup[1] == "不要")))

RULES_VERSION = 3   # 判定ルールを変えたら上げる。以前「対象外」にした締切前の懸賞を新ルールで再判定する

def rescan(client, cfg, db, today):
    """以前のルールで見送った(作品募集扱い・許可外ドメイン)懸賞のうち、締切前のものを取り直して再判定する。"""
    rows = db.execute("SELECT id, koubo_url FROM campaigns WHERE status IN ('skipped','expired') AND koubo_url LIKE 'https://koubo.jp/contest/%' "
                      "AND IFNULL(rev,0) < ? AND (deadline IS NULL OR deadline='' OR deadline >= ?) "
                      "AND (note LIKE '作品募集%' OR note LIKE '許可リスト外%' OR note LIKE '締切済み/応募先不明%' OR note='' OR note IS NULL) "
                      "ORDER BY CAST(id AS INTEGER) DESC LIMIT ?", (RULES_VERSION, today, cfg.get("rescan_per_run", 120))).fetchall()
    n = 0
    for r in rows:
        try: c = parse(get(client, r["koubo_url"], cfg), r["koubo_url"])
        except Exception as e: print("skip", r["koubo_url"], e); continue
        db.execute("UPDATE campaigns SET rev=? WHERE id=?", (RULES_VERSION, r["id"]))
        if not c or c.get("contest") or not c["entry_url"] or c["deadline"] < today or not c["no_signup"]:
            db.commit(); continue
        ok, why = host_ok(c["entry_url"], cfg, c.get("sponsor", ""))
        if not ok: db.commit(); continue
        db.execute("UPDATE campaigns SET title=?, deadline=?, entry_url=?, sponsor=?, no_signup=1, status='new', note='再判定で対象に', priority=? WHERE id=?",
                   (c["title"], c["deadline"], c["entry_url"], c.get("sponsor", ""), c["priority"], r["id"]))
        db.commit(); n += 1; print("+ [再判定]", c["title"], c["entry_url"])
    return n

def main():
    cfg = yaml.safe_load(open("config.yaml")); db = connect()
    client = httpx.Client(headers={"User-Agent": cfg["user_agent"]})
    today = datetime.date.today().isoformat(); n = 0
    fetched = 0
    for u in contest_urls(client, cfg):
        if fetched >= cfg["max_discover_pages"]: break
        cid = u.rsplit("/", 1)[1]
        if db.execute("SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone(): continue  # 既に見たものは数えない
        fetched += 1
        try: c = parse(get(client, u, cfg), u)
        except Exception as e: print("skip", u, e); continue
        if c and c.get("contest"):
            db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,title,status,note) VALUES(?,?,?,'skipped','作品募集(コンテスト)のため対象外')", (cid, u, c["title"]))
            db.commit(); print("- [作品募集のため除外]", c["title"]); continue
        if c and re.search(r"\.(pdf|docx?|xlsx?|zip)(\?|#|$)", c.get("entry_url", ""), re.I):
            c = None  # 応募先が書類ファイル(郵送・作品応募用)
        if not c or not c["entry_url"] or c["deadline"] < today:
            # 締切済み・応募先不明も記録して、次回は取りに行かない
            db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,status,note) VALUES(?,?,'expired','締切済み/応募先不明')", (cid, u))
            db.commit(); continue
        ok, why = host_ok(c["entry_url"], cfg, c.get("sponsor", ""))
        c["status"] = "new" if (c["no_signup"] and ok) else "skipped"
        c["note"] = "" if ok else why; c["rev"] = RULES_VERSION
        if c["no_signup"] and not ok: print("  応募先を除外:", why)
        db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,title,deadline,entry_url,sponsor,no_signup,status,priority,note,rev)"
                   " VALUES(:id,:koubo_url,:title,:deadline,:entry_url,:sponsor,:no_signup,:status,:priority,:note,:rev)", c)
        db.commit(); n += c["status"] == "new"; print("+" if c["status"] == "new" else "-", c["title"], c["entry_url"])
    print(f"[koubo] 応募対象の新着(登録不要・許可ドメイン): {n}件")
    print(f"[koubo] 再判定で対象になったもの: {rescan(client, cfg, db, today)}件")
    if cfg.get("use_lucky", True):
        import source_lucky
        m = source_lucky.collect(cfg, db, host_ok, prio)
        print(f"[lucky] 応募対象の新着: {m}件")
    import source_pages
    k = source_pages.collect(cfg, db, host_ok, prio)
    print(f"[pages] 応募対象の新着: {k}件")

if __name__ == "__main__": main()
