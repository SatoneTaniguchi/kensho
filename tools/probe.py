"""収集元候補のページ構造を調べるための一時スクリプト(GitHub Actions 上で実行)。応募はしない。"""
import re, sys, time, collections, httpx
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
UA = {"User-Agent": "kensho-personal-tool/1.0 (personal use; polite crawler)"}
c = httpx.Client(headers=UA, follow_redirects=True, timeout=30)
def get(u):
    time.sleep(2); r = c.get(u); print(f"\n===== GET {u} -> {r.status_code} {r.url} len={len(r.text)}"); return r
def links(html, base):
    s = BeautifulSoup(html, "lxml")
    return s, [(urljoin(base, a["href"]), a.get_text(" ", strip=True)[:40]) for a in s.find_all("a", href=True)]
def summarize(out):
    g = collections.defaultdict(list)
    for u, t in out:
        p = urlparse(u); g[p.netloc + "/" + "/".join(p.path.split("/")[1:3])].append((u, t))
    for k, v in sorted(g.items(), key=lambda x: -len(x[1]))[:45]:
        print(f"[{len(v):3}] {k}  例: {v[0][0][:120]}  「{v[0][1]}」")
top = sys.argv[1]
r = get(top); s, out = links(r.text, str(r.url)); summarize(out)
host = urlparse(str(r.url)).netloc
cands = [u for u, t in out if urlparse(u).netloc == host and re.search(r"(present|detail|kensho|campaign|/p/|/item|id=|\d{4,})", u)
         and not re.search(r"(go|jump|sjump|pjump)\.srv|/click|login|unsubscribe", u)]
seen = []
for u in cands:
    if u not in seen: seen.append(u)
print("\n-- 詳細候補:", len(seen)); [print("   ", u[:140]) for u in seen[:15]]
for d in seen[:3]:
    rr = get(d); s2, out2 = links(rr.text, str(rr.url))
    txt = s2.get_text("\n", strip=True)
    print("  -- 本文(先頭):", txt[:600].replace("\n", " / "))
    for m in re.finditer(r"(応募方法|応募条件|会員登録|応募形式|締切|当選者数|応募する|公式サイト|主催)", txt):
        print("  ..", txt[max(0, m.start()-20):m.end()+80].replace("\n", " / "))
    print("  -- 外部/転送リンク:")
    for u, t in out2:
        if urlparse(u).netloc != host or re.search(r"(jump|go\.srv|click|redirect|out)", u):
            print("    ", u[:140], "「" + t + "」")
    print("  -- 応募関連の要素:")
    for a in s2.find_all(["a", "button", "form"]):
        t = a.get_text(" ", strip=True)
        if re.search(r"(応募|エントリー|公式)", t): print("    ", a.name, a.get("href") or a.get("action"), "「" + t[:40] + "」", a.get("class"))
