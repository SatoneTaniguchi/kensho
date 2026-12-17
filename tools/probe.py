"""lucky.jp の構造調査(一時)。応募はしない。"""
import re, time, httpx
from bs4 import BeautifulSoup
from urllib.parse import urljoin
c = httpx.Client(headers={"User-Agent": "kensho-personal-tool/1.0 (personal use; polite crawler)"}, follow_redirects=False, timeout=30)
def get(u):
    time.sleep(2); r = c.get(u); return r, r.content.decode("cp932", "replace")
r, h = get("https://lucky.jp/search_cpct.cgi?on=&sd=&cg=&os=&sh=&oh=&sc=&nz=&st=&key=&startpage=0")
s = BeautifulSoup(h, "lxml")
items = [(a["href"], a.get_text(" ", strip=True)) for a in s.find_all("a", href=True) if "rdou.php" in a["href"] and a.get_text(strip=True) != "応募"]
print("件数:", len(items))
for href, t in items[:40]:
    # 行全体のテキスト(締切・応募方法など)
    a = s.find("a", href=href); row = a.find_parent(["tr", "li", "div"])
    print("・", t[:90], " || 行:", re.sub(r"\s+", " ", row.get_text(" ", strip=True))[:160] if row else "")
for href, t in items[:6]:
    rr, _ = get(urljoin("https://lucky.jp/", href))
    print("redirect:", href, "->", rr.status_code, rr.headers.get("location"))
