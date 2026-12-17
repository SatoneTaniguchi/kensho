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
shows = [r for r in rows if "show.php" in r[0]]
print("show links:", len(shows)); [print("  ", r) for r in shows[:8]]
print("next/page links:", [r for r in rows if "startpage" in r[0]][:5])
# 一覧の1件分のHTML断片
i = h.find("show.php"); print("--- 一覧HTML断片 ---\n", h[max(0, i-1500):i+800])
# 詳細ページ
for u, _ in shows[:2]:
    d = get(u); i = d.find("応募"); 
    print("--- 詳細HTML断片 ---\n", re.sub(r"\s+", " ", d[d.find("<body"):][:4000]))
