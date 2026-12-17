"""Lucky Dip!(lucky.jp, 1996年〜)の新着一覧から、WEBフォームで応募できる懸賞を集める。
robots.txt で一般のクローラーは制限されていない。一覧と転送URL(rdou.php)だけを、間隔を空けて取得する。"""
import re, time, httpx
from urllib.parse import urljoin, urlparse, urlunparse, parse_qsl, urlencode
from bs4 import BeautifulSoup

LIST = "https://lucky.jp/search_cpct.cgi?on=&sd=&cg=&os=&sh=&oh=&sc=&nz=&st=&key=&startpage={start}"
# タイトルや行にあれば対象外(SNS・会員登録・購入・作品募集・番組など)
SKIP = re.compile(r"(【SNS|【要|【番組|投稿|募集|川柳|俳句|短歌|フォト|写真|作品|コンテスト|アイデア|ネーミング|"
                  r"Instagram|インスタ|Xで応募|Twitter|LINE|TikTok|YouTube|フォロー|リポスト|"
                  r"会員|ログイン|マイページ|ID登録|レシート|購入|お買い上げ|対象商品|シール|応募券|バーコード|"
                  r"はがき|ハガキ|葉書|郵送|店頭|来店)")

def clean_url(u):
    p = urlparse(u)
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_")]
    return urlunparse(p._replace(query=urlencode(q), fragment=""))

def collect(cfg, db, host_ok, prio, log=print):
    """新しい候補を DB に登録し、登録数を返す。"""
    c = httpx.Client(headers={"User-Agent": cfg["user_agent"]}, timeout=30, follow_redirects=False)
    def get(u):
        time.sleep(cfg["request_interval_sec"]); return c.get(u)
    added = 0
    for page in range(cfg.get("lucky_pages", 6)):
        try:
            r = get(LIST.format(start=page * 50)); html = r.content.decode("cp932", "replace")
        except Exception as e: log("lucky 一覧取得失敗", e); break
        s = BeautifulSoup(html, "lxml")
        links = [a for a in s.find_all("a", href=True) if "rdou.php" in a["href"] and a.get_text(strip=True) not in ("応募", "")]
        if not links: break
        for a in links:
            oid = re.search(r"oid=(\d+)", a["href"]); 
            if not oid: continue
            cid = "lucky-" + oid.group(1)
            if db.execute("SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone(): continue
            title = a.get_text(" ", strip=True)
            row = a.find_parent(["tr", "li", "div"]); rt = re.sub(r"\s+", " ", row.get_text(" ", strip=True)) if row else title
            sponsor = (re.search(r"提供[：:]\s*(\S+)", rt) or [None, ""])[1]
            dl = re.search(r"(締切|〆切|しめきり|応募期間)[^0-9]{0,15}(\d{4})[/年.](\d{1,2})[/月.](\d{1,2})", rt)
            deadline = f"{dl[2]}-{int(dl[3]):02d}-{int(dl[4]):02d}" if dl else ""
            rec = dict(id=cid, koubo_url="https://lucky.jp/" + a["href"].lstrip("./"), title=f"{title} ({sponsor})" if sponsor else title,
                       deadline=deadline, entry_url="", no_signup=1, status="skipped", priority=prio(rt), note="")
            chk = re.sub(r"会員登録(は)?不要|ログイン不要", "", rt[:400])
            if re.search(r"(WEB|ウェブ|フォーム|ネット)", chk): chk = re.sub(r"(はがき|ハガキ|葉書|郵送)", "", chk)
            if SKIP.search(title) or SKIP.search(chk):
                rec["note"] = "SNS・会員登録・購入・作品募集などのため対象外"
            else:
                try:
                    rr = get(urljoin("https://lucky.jp/", a["href"])); loc = rr.headers.get("location", "")
                except Exception as e: loc = ""; rec["note"] = f"転送先の取得失敗: {e}"
                if loc:
                    rec["entry_url"] = clean_url(urljoin("https://lucky.jp/", loc))
                    ok, why = host_ok(rec["entry_url"], cfg)
                    dup = db.execute("SELECT 1 FROM campaigns WHERE entry_url=?", (rec["entry_url"],)).fetchone()
                    if dup: rec["note"] = "他の収集元と重複"
                    elif re.search(r"\.(pdf|docx?|xlsx?|zip)$", urlparse(rec["entry_url"]).path, re.I): rec["note"] = "応募先が書類ファイル"
                    elif not ok: rec["note"] = why
                    else: rec["status"] = "new"
            db.execute("INSERT OR IGNORE INTO campaigns(id,koubo_url,title,deadline,entry_url,no_signup,status,priority,note)"
                       " VALUES(:id,:koubo_url,:title,:deadline,:entry_url,:no_signup,:status,:priority,:note)", rec)
            db.commit()
            if rec["status"] == "new": added += 1; log("+ [lucky]", rec["title"][:60], rec["entry_url"][:90])
            else: log("- [lucky]", rec["title"][:50], rec["note"][:40])
    return added
