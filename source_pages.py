"""雑誌・テレビ局・JA・自治体などの「プレゼント一覧ページ」を直接見て、個別のプレゼント記事を集める。
present_pages.txt に一覧ページのURLを1行ずつ書く。robots.txt で禁止されているサイトは取得しない。"""
import re, time, httpx
from urllib.parse import urljoin, urlparse
from urllib import robotparser
from bs4 import BeautifulSoup

LINK = re.compile(r"(プレゼント|present|応募|当たる|キャンペーン|campaign|読者|視聴者)", re.I)
NG = re.compile(r"(当選者|結果発表|終了しました|締め切りました|受付終了|SNS|Instagram|X\(|Twitter|フォロー|LINE|作品|投稿|フォト|写真|川柳|会員限定)", re.I)

def load_pages():
    try: return [l.strip() for l in open("present_pages.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]
    except FileNotFoundError: return []

def collect(cfg, db, host_ok, prio, log=print):
    c = httpx.Client(headers={"User-Agent": cfg["user_agent"]}, timeout=30, follow_redirects=True)
    robots = {}
    def allowed(u):
        p = urlparse(u); base = f"{p.scheme}://{p.netloc}"
        if base not in robots:
            rp = robotparser.RobotFileParser()
            try: rp.parse(c.get(base + "/robots.txt").text.splitlines())
            except Exception: rp = None
            robots[base] = rp
        rp = robots[base]
        return True if rp is None else rp.can_fetch(cfg["user_agent"], u)
    def get(u):
        time.sleep(cfg["request_interval_sec"]); r = c.get(u)
        # Shift_JIS などヘッダーに文字コードが無いページの文字化け対策(meta charset を優先)
        m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', r.content[:3000])
        if m:
            try: r.encoding = m.group(1).decode().replace("x-sjis", "shift_jis")
            except Exception: pass
        return r
    added = 0
    per_page = cfg.get("present_links_per_page", 15)
    # 毎月入れ替わる「今月のプレゼント」ページ(monthly: で始まる行)は、月ごとに1件の懸賞として登録する
    ym = time.strftime("%Y%m")
    for line in load_pages():
        if not line.startswith("monthly:"): continue
        u = line[len("monthly:"):].strip()
        cid = "monthly-" + re.sub(r"[^0-9a-zA-Z]+", "-", u)[-100:] + "-" + ym
        if db.execute("SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone(): continue
        if not host_ok(u, cfg)[0] or not allowed(u): continue
        try:
            d = get(u)
            if d.status_code >= 400: log("skip monthly", u, d.status_code); continue
            hh = BeautifulSoup(d.text, "lxml"); og = hh.select_one("meta[property='og:title']")
            title = (og.get("content") if og and og.get("content") else (hh.title.get_text(" ", strip=True) if hh.title else u))[:80]
        except Exception: continue
        db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,title,deadline,entry_url,no_signup,status,priority,note)"
                   " VALUES(?,?,?,?,?,1,'new',?,'')", (cid, u, f"{title}({ym[4:]}月)", "", u, prio(title)))
        db.commit(); added += 1; log("+ [monthly]", title[:60], u)
    for index in load_pages():
        if index.startswith("monthly:"): continue
        if not host_ok(index, cfg)[0]: log("- [pages] 許可外の一覧ページ:", index); continue
        if not allowed(index): log("- [pages] robots.txt で禁止:", index); continue
        try: r = get(index); r.raise_for_status()
        except Exception as e: log("- [pages] 取得失敗", index, e); continue
        s = BeautifulSoup(r.text, "lxml"); host = urlparse(str(r.url)).netloc
        seen = []
        for a in s.find_all("a", href=True):
            u = urljoin(str(r.url), a["href"]).split("#")[0]; t = a.get_text(" ", strip=True)
            if urlparse(u).netloc != host or u in seen or u.rstrip("/") == index.rstrip("/"): continue
            if not (LINK.search(t) or LINK.search(u)) or NG.search(t) or len(t) < 6: continue
            seen.append(u)
        for u in seen[:per_page]:
            cid = "page-" + re.sub(r"[^0-9a-zA-Z]+", "-", u)[-120:]
            if db.execute("SELECT 1 FROM campaigns WHERE id=? OR entry_url=?", (cid, u)).fetchone(): continue
            if not allowed(u): continue
            try: d = get(u); txt = BeautifulSoup(d.text, "lxml").get_text("\n", strip=True)
            except Exception: continue
            h = BeautifulSoup(d.text, "lxml"); title = (h.find("h1") or h.title)
            title = title.get_text(" ", strip=True)[:80] if title else u
            dl = re.search(r"(締切|締め切り|〆切|応募期間|募集期間)[^0-9]{0,25}(?:(\d{4})[年/.])?\s*(\d{1,2})[月/.](\d{1,2})", txt)
            deadline = ""
            if dl:
                y = int(dl[2]) if dl[2] else (int(time.strftime("%Y")) + (1 if int(dl[3]) < int(time.strftime("%m")) else 0))
                deadline = f"{y}-{int(dl[3]):02d}-{int(dl[4]):02d}"
            status, note = "new", ""
            if re.search(r"(受付は終了|応募は締め切り|応募受付を終了|終了いたしました)", txt): status, note = "expired", "受付終了"
            elif deadline and deadline < time.strftime("%Y-%m-%d"): status, note = "expired", "締切済み"
            elif not re.search(r"(プレゼント|名様|名に|当たる|応募|クイズ|アンケート)", title) or re.search(r"(記事一覧|一覧|調査|ランキング|物件|運勢)", title):
                status, note = "skipped", "プレゼント記事ではない"
            db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,title,deadline,entry_url,no_signup,status,priority,note)"
                       " VALUES(?,?,?,?,?,1,?,?,?)", (cid, index, title, deadline, u, status, prio(title + txt[:2000]), note))
            db.commit()
            if status == "new": added += 1; log("+ [pages]", title[:60], u[:90])
    return added
