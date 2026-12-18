"""Googleフォーム専用の入力(見出し=質問、カスタムのプルダウン・ラジオに対応)。
個人情報の質問は formfill.classify で判定して入れる。それ以外の必須質問は survey(AI) に回す。"""
import re
import formfill

SCAN = r"""() => [...document.querySelectorAll('[role=listitem]')].map((li, i) => {
  li.dataset.kgf = String(i);
  const h = (li.querySelector('[role=heading]')?.innerText || '').replace(/\s+/g, ' ').trim();
  const kind = li.querySelector('[role=listbox]') ? 'select' : li.querySelector('[role=radio]') ? 'radio'
             : li.querySelector('[role=checkbox]') ? 'checkbox' : li.querySelector('textarea') ? 'textarea'
             : li.querySelector('input[type=text],input[type=email],input[type=tel],input[type=date]') ? 'text' : '';
  const opts = [...li.querySelectorAll('[role=radio],[role=checkbox],[role=option]')].map(o => o.getAttribute('data-value') || o.getAttribute('aria-label') || '').filter(v => v && v !== '選択');
  return {i, title: h.replace(/\*$/, '').trim(), required: /\*\s*$/.test(h) || !!li.querySelector('[aria-required=true]'), kind, options: [...new Set(opts)]};
}).filter(q => q.title && q.kind)"""

def is_gform(page): return "docs.google.com/forms" in (page.url or "")

def _set_text(page, i, v):
    page.evaluate("""([i, v]) => { const li = document.querySelector(`[data-kgf="${i}"]`);
      const inp = li.querySelector('input[type=text],input[type=email],input[type=tel],textarea');
      const set = Object.getOwnPropertyDescriptor(inp.constructor.prototype, 'value').set;
      set.call(inp, v); inp.dispatchEvent(new Event('input', {bubbles: true})); inp.dispatchEvent(new Event('change', {bubbles: true})); }""", [i, v])

def choose(page, q, value):
    vals = value if isinstance(value, list) else [value]
    li = page.locator(f'[data-kgf="{q["i"]}"]')
    if q["kind"] == "select":
        li.locator("[role=listbox]").click(); page.wait_for_timeout(500)
        page.locator(f'[role=option][data-value="{vals[0]}"]').last.click(); page.wait_for_timeout(500)
    elif q["kind"] in ("radio", "checkbox"):
        for v in vals: li.locator(f'[role={q["kind"]}][data-value="{v}"]').first.click()
    else:
        _set_text(page, q["i"], str(vals[0]))

def personal_value(q, prof):
    """質問文から個人情報の値を決める(該当しなければ None)。"""
    t = q["title"]
    if re.search(r"(フリガナ|ふりがな|カナ)", t): return f'{prof.get("last_name_kana","")} {prof.get("first_name_kana","")}'
    if re.search(r"(お名前|氏名|名前)", t): return f'{prof.get("last_name","")} {prof.get("first_name","")}'
    if re.search(r"(メール)", t): return prof.get("email")
    if re.search(r"(電話)", t): d = re.sub(r"\D", "", str(prof.get("phone", ""))); return f"{d[:3]}-{d[3:7]}-{d[7:]}"
    if re.search(r"(郵便)", t): z = re.sub(r"\D", "", str(prof.get("zip", ""))); return f"{z[:3]}-{z[3:]}"
    if re.search(r"(住所)", t): return f'{prof.get("prefecture","")}{prof.get("city","")}{prof.get("address","")} {prof.get("building","")}'.strip()
    if re.search(r"性別", t):
        g = str(prof.get("gender", "")); return next((o for o in q["options"] if g and o.startswith(g[:1])), None)
    if re.search(r"(年齢|年代)", t):
        a = int(prof.get("age") or 0)
        if q["kind"] == "text": return str(a)
        for o in q["options"]:
            nums = [int(x) for x in re.findall(r"\d+", o)]
            if len(nums) >= 2 and nums[0] <= a <= nums[1]: return o
            if len(nums) == 1 and (("代" in o and nums[0] <= a < nums[0] + 10) or ("未満" in o and a < nums[0]) or ("以上" in o and a >= nums[0])): return o
    return None

def fill(page, prof):
    """個人情報を入力し、(入力数, 残った質問リスト) を返す。"""
    qs = page.evaluate(SCAN); n = 0; rest = []
    for q in qs:
        v = personal_value(q, prof)
        if v:
            try: choose(page, q, v); n += 1
            except Exception: rest.append(q)
        else: rest.append(q)
    return n, rest
