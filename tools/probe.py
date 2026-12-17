"""lucky.jp の構造調査(一時)。応募はしない。"""
import re, time, httpx
from bs4 import BeautifulSoup
from urllib.parse import urljoin
c = httpx.Client(headers={"User-Agent": "kensho-personal-tool/1.0 (personal use; polite crawler)"}, follow_redirects=True, timeout=30)
def get(u):
    time.sleep(2); r = c.get(u); html = r.content.decode("cp932", "replace")
    print(f"\n===== {u} -> {r.status_code} len={len(html)}"); return html
# 新着一覧
h = get("https://lucky.jp/search_cpct.cgi?on=&sd=&cg=&os=&sh=&oh=&sc=&nz=&st=&key=&startpage=0")
s = BeautifulSoup(h, "lxml")
forms = s.find_all("form"); print("forms:", [(f.get("action"), [(i.get("name"), i.get("value")) for i in f.find_all(["input", "select"])][:15]) for f in forms][:3])
for sel in s.find_all("select"):
    print("select", sel.get("name"), [(o.get("value"), o.get_text(strip=True)) for o in sel.find_all("option")][:20])
rows = [(urljoin("https://lucky.jp/", a["href"]), a.get_text(" ", strip=True)[:60]) for a in s.find_all("a", href=True)]
import collections
from urllib.parse import urlparse
g = collections.Counter(urlparse(u).netloc + urlparse(u).path for u, t in rows)
print("リンク先の内訳(上位):"); [print("  ", n, k) for k, n in g.most_common(25)]
print("--- 例(lucky.jp 以外・テキスト付き) ---"); [print("  ", r) for r in [r for r in rows if "lucky.jp" not in r[0] and r[1]][:15]]
print("--- 例(lucky.jp 内の cgi/php) ---"); [print("  ", r) for r in [r for r in rows if "lucky.jp" in r[0] and re.search(r"\.(cgi|php)", r[0])][:15]]
i = h.find("締切"); print("--- 一覧の1件分 ---\n", re.sub(r"\s+", " ", h[max(0, i-2500):i+600]))
h2 = get("https://lucky.jp/search.cgi?key=&oh=%B1%DD%B9%B0%C4&sh=&on=&st=1")
s2 = BeautifulSoup(h2, "lxml"); t2 = s2.get_text(" ", strip=True); print("アンケート+st=1 件数表示:", re.findall(r".{0,20}件.{0,20}", t2)[:3])
