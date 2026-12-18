"""Muse(ミューちゃん)と共有する Notion データベース「懸賞応募共有ログ」との連携。
- 応募前: 同じキャンペーン(URL か キャンペーン名)が既にあれば応募しない
  (メモに「毎日」とある毎日応募型は、今日の行が無ければ応募してよい)
- 応募後: 1行追加(応募者=Claude、媒体=Webログイン不要)
Secret NOTION_TOKEN(Notion のインテグレーションのトークン)が無いときは何もしない。
インテグレーションをデータベースに「接続」しておく必要がある。
"""
import os, re, datetime, httpx
from urllib.parse import urlparse

DB_ID = "43a61552809a8116ab26ef80a3a138d9"
API = "https://api.notion.com/v1"
_rows = None

def _h():
    return {"Authorization": f"Bearer {os.environ['NOTION_TOKEN']}", "Notion-Version": "2022-06-28",
            "Content-Type": "application/json"}

def enabled(): return bool(os.environ.get("NOTION_TOKEN"))

def _text(p):
    if not p: return ""
    t = p.get("type")
    if t in ("title", "rich_text"): return "".join(x.get("plain_text", "") for x in p.get(t, []))
    if t == "url": return p.get("url") or ""
    if t == "select": return (p.get("select") or {}).get("name", "")
    if t == "date": return ((p.get("date") or {}).get("start") or "")[:10]
    return ""

def load(force=False):
    """共有ログの全行を読む(1回の実行で1度だけ)。"""
    global _rows
    if _rows is not None and not force: return _rows
    _rows = []
    if not enabled(): return _rows
    body, n = {"page_size": 100}, 0
    while n < 30:
        try:
            r = httpx.post(f"{API}/databases/{DB_ID}/query", headers=_h(), json=body, timeout=30); r.raise_for_status()
        except Exception as e:
            print("[notion] 共有ログを読めません(トークンかデータベースへの接続を確認):", str(e)[:120]); break
        j = r.json(); n += 1
        for pg in j["results"]:
            pr = pg["properties"]
            _rows.append(dict(title=_text(pr.get("キャンペーン名")), url=_text(pr.get("URL")), memo=_text(pr.get("メモ")),
                              date=_text(pr.get("応募日")), who=_text(pr.get("応募者"))))
        if not j.get("has_more"): break
        body["start_cursor"] = j["next_cursor"]
    print(f"[notion] 共有ログ {len(_rows)} 行を読み込み")
    return _rows

def _key_url(u):
    p = urlparse(u or ""); h = (p.hostname or "").lower().removeprefix("www.")
    return h + p.path.rstrip("/") if h else ""

def _words(s):
    s = re.sub(r"[\s　【】「」『』()（）!！?？・、。,.\-]", " ", s or "")
    return {w for w in s.split() if len(w) >= 2}

def duplicate(title, *urls):
    """共有ログに同じキャンペーンがあれば理由を返す。"""
    if not enabled(): return ""
    today = datetime.date.today().isoformat()
    keys = {_key_url(u) for u in urls if u}; keys.discard("")
    tw = _words(title)
    for r in load():
        daily = "毎日" in r["memo"]
        if daily and r["date"] != today: continue
        if r["url"] and _key_url(r["url"]) in keys:
            return f"共有ログに同じURLあり({r['who']}: {r['title'][:20]})"
        rw = _words(r["title"])
        if tw and rw and len(tw & rw) >= max(2, min(len(tw), len(rw)) * 2 // 3):
            return f"共有ログに同じキャンペーン名あり({r['who']}: {r['title'][:20]})"
    return ""

def add(title, url, result="応募済み", prize="", deadline="", memo=""):
    """応募したら1行追加。result は 応募済み/当選/はずれ/未確認。"""
    if not enabled(): return False
    props = {
        "キャンペーン名": {"title": [{"text": {"content": (title or url)[:200]}}]},
        "応募者": {"select": {"name": "Claude"}},
        "媒体": {"select": {"name": "Webログイン不要"}},
        "応募日": {"date": {"start": datetime.date.today().isoformat()}},
        "URL": {"url": url or None},
        "結果": {"select": {"name": result}},
    }
    if prize: props["景品"] = {"rich_text": [{"text": {"content": prize[:200]}}]}
    if memo: props["メモ"] = {"rich_text": [{"text": {"content": memo[:300]}}]}
    if re.match(r"\d{4}-\d{2}-\d{2}$", deadline or ""): props["締切"] = {"date": {"start": deadline}}
    try:
        r = httpx.post(f"{API}/pages", headers=_h(), json={"parent": {"database_id": DB_ID}, "properties": props}, timeout=30)
        r.raise_for_status()
        if _rows is not None: _rows.append(dict(title=title, url=url, memo=memo, date=datetime.date.today().isoformat(), who="Claude"))
        return True
    except Exception as e:
        print("[notion] 追加に失敗:", str(e)[:120]); return False
