"""応募フォームへの個人情報入力(分割欄・選択欄・ラジオ・ひらがな等に対応)。
アンケート項目には触れない(survey.py が担当)。入力した要素には data-kensho-filled=1 を付ける。"""
import re

SCAN_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none') || e.type === 'radio'; };
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const rowOf = e => e.closest('tr,dl,li,fieldset,.form-group,.form-item,.form_item,.item,.row,p,div');
  const rowLabel = e => {
    if (e.labels && e.labels[0] && e.type !== 'radio' && e.type !== 'checkbox') return txt(e.labels[0].innerText);
    const tr = e.closest('tr'); if (tr && tr.querySelector('th')) return txt(tr.querySelector('th').innerText);
    const dl = e.closest('dl'); if (dl && dl.querySelector('dt')) return txt(dl.querySelector('dt').innerText);
    const fs = e.closest('fieldset'); if (fs && fs.querySelector('legend')) return txt(fs.querySelector('legend').innerText);
    const al = e.getAttribute('aria-labelledby'); if (al && document.getElementById(al)) return txt(document.getElementById(al).innerText);
    const prev = e.previousElementSibling || (e.parentElement && e.parentElement.previousElementSibling);
    if (prev && txt(prev.innerText) && txt(prev.innerText).length < 40) return txt(prev.innerText);
    const r = rowOf(e); return r ? txt(r.innerText).slice(0, 60) : '';
  };
  const out = []; let rid = 0; const rows = new Map();
  document.querySelectorAll('input, select, textarea').forEach((e, i) => {
    const t = (e.type || e.tagName).toLowerCase();
    if (['hidden','submit','button','image','reset','file','password','checkbox'].includes(t)) return;
    if (!vis(e) || e.disabled || e.readOnly) return;
    const fm = e.closest('form'); if (fm && /(役に立ちましたか|見つけやすかったですか|ページの評価|サイト内検索)/.test(fm.innerText.slice(0, 400))) return;
    if (e.tabIndex < 0 || e.getAttribute('aria-hidden') === 'true' || /honeypot|hp_|trap|dummy/i.test(e.name + ' ' + e.className)) return;
    if (/ignore this field|入力しないで|human/i.test((e.labels && e.labels[0] ? e.labels[0].innerText : '') + ' ' + (e.placeholder || ''))) return;
    const r = rowOf(e); if (r && !rows.has(r)) rows.set(r, rid++);
    e.dataset.kenshoI = String(i);
    out.push({ i, tag: e.tagName.toLowerCase(), type: t,
      attrs: [e.name, e.id, e.getAttribute('autocomplete'), e.className].filter(Boolean).join(' '),
      ph: e.placeholder || '', label: rowLabel(e), ctx: (() => { const r = rowOf(e); return r ? txt(r.innerText).slice(0, 80) : ''; })(), own: e.labels && e.labels[0] ? txt(e.labels[0].innerText) : '',
      row: r ? rows.get(r) : -1, maxlength: e.maxLength > 0 ? e.maxLength : null,
      options: e.tagName === 'SELECT' ? [...e.options].map(o => [txt(o.text), o.value]) : null,
      name: e.name || '', value: e.value || '' });
  });
  return out;
}"""

NOT_PERSONAL = r"(会社|企業|学校|店舗|団体|勤務|ニックネーム|nickname|ペンネーム|お子様|子ども|子供|ご家族|紹介者|コメント|感想|ご意見|質問|アンケート|理由|メッセージ)"

PH_HINT = {"山田": "name", "太郎": "name", "やまだ": "kana", "たろう": "kana", "ヤマダ": "kana", "タロウ": "kana",
           "mail@example.com": "email", "example@": "email", "09012345678": "phone", "090-1234-5678": "phone", "1234567": "zip", "123-4567": "zip"}
def classify(f):
    for k, v in PH_HINT.items():
        if f["ph"].strip().startswith(k): return v
    a = (f["attrs"] + " " + f["ph"]).lower(); lab = f["label"] + " " + f["own"]; both = a + " " + lab
    if f["tag"] == "select" and re.search(r"(職業|occupation|job)", both, re.I): return "occupation"
    if f["type"] == "radio" and re.search(r"(メルマガ|メールマガジン|配信|ご案内|お知らせメール|newsletter|会員登録|ファンクラブ|入会)", lab + " " + f.get("ctx", ""), re.I): return "optout"
    if re.search(NOT_PERSONAL, lab, re.I): return None
    if f["type"] == "radio":
        return "gender" if re.search(r"(性別|gender|sex)", both, re.I) or f["own"] in ("男性", "女性", "男", "女") else None
    if re.search(r"(twitter|x.?アカウント|ツイッター)", both, re.I): return "x_account"
    if re.search(r"(mail|メール)", both, re.I): return "email"
    if re.search(r"(tel|phone|電話|携帯|mobile)", both, re.I): return "phone"
    if re.search(r"(zip|postal|郵便|〒|yubin|postcode)", both, re.I): return "zip"
    if re.search(r"(pref|都道府県|todofuken)", both, re.I): return "prefecture"
    if re.search(r"(birth|生年月日|誕生)", both, re.I): return "birth"
    if re.search(r"(職業|occupation|job)", both, re.I): return "occupation"
    if re.search(r"年代", lab): return "age_range"
    if re.search(r"(\bage\b|年齢)", both, re.I): return "age"
    if re.search(r"(gender|\bsex\b|性別)", both, re.I): return "gender"
    if re.search(r"(city|市区町村|市町村)", both, re.I): return "city"
    if re.search(r"(building|建物|マンション|apartment|ビル名)", both, re.I): return "building"
    if re.search(r"(address|addr|番地|住所|jusho|street)", both, re.I): return "address"
    if re.search(r"(kana|カナ|かな|フリガナ|ふりがな|セイ|メイ|せい|めい|furigana|ruby)", both, re.I): return "kana"
    if re.search(r"(name|名前|氏名|姓|名|sei|mei|shimei)", both, re.I): return "name"
    return None

def side(f):
    a = (f["attrs"] + " " + f["ph"]).lower(); own = f["own"] or ""
    # 画面に見えるラベル・例文を属性名より優先(name="firstName" に「姓」と表示するフォームがある)
    if re.search(r"^(姓|セイ|せい|苗字|名字)", own) or re.search(r"^(姓|セイ|せい|苗字|名字)$", f["ph"]) or f["ph"] in ("山田", "ヤマダ", "やまだ"): return "last"
    if re.search(r"^(名|メイ|めい)(?!前)", own) or re.search(r"^(名|メイ|めい)$", f["ph"]) or f["ph"] in ("太郎", "タロウ", "たろう"): return "first"
    if re.search(r"(sei|last|family|_1\b|1$|01$)", a) or re.search(r"^(姓|セイ|せい)", own) or f["ph"] in ("山田", "ヤマダ", "やまだ"): return "last"
    if re.search(r"(mei|first|given|_2\b|2$|02$)", a) or re.search(r"^(名|メイ|めい)", own) or f["ph"] in ("太郎", "タロウ", "たろう"): return "first"
    return ""

def hira(s): return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)

PREFS = "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 熊本県 大分県 宮崎県 鹿児島県 沖縄県".split()

def pick_option(options, want, key=None):
    """select の option から want に合う value を返す。"""
    want = str(want)
    for t, v in options:
        if t == want or v == want: return v
    if key == "prefecture" and want in PREFS:
        code = PREFS.index(want) + 1
        for t, v in options:
            if t.startswith(want[:-1]) or v in (str(code), f"{code:02d}"): return v
    for t, v in options:
        if want and t and (t.startswith(want) or want.startswith(t)) and len(t) >= 1 and v: return v
    if key in ("age", "age_range") and str(want).rstrip("代").isdigit():
        a = int(str(want).rstrip("代")) if not str(want).endswith("代") else int(str(want)[:-1]) + 5
        for t, v in options:
            nums = [int(x) for x in re.findall(r"\d+", t)]
            if len(nums) >= 2 and nums[0] <= a <= nums[1]: return v
            if len(nums) == 1 and (("代" in t and nums[0] <= a < nums[0] + 10) or (re.search(r"(以下|未満)", t) and a <= nums[0] - ("未満" in t)) or ("以上" in t and a >= nums[0])): return v
    if key in ("birth_month", "birth_day", "birth_year"):
        for t, v in options:
            if re.sub(r"\D", "", t) == str(int(want)) or re.sub(r"\D", "", v) == str(int(want)): return v
    return None

def split_phone(p, n, maxl):
    p = re.sub(r"\D", "", p)
    if n == 3:
        if p[:2] in ("03", "06") and len(p) == 10: return [p[:2], p[2:6], p[6:]]
        if len(p) == 11: return [p[:3], p[3:7], p[7:]]
        return [p[:3], p[3:6], p[6:]]
    return [p]

def values_for(key, fields, prof):
    """同じ行・同じ種類の欄の並び(fields)に入れる値のリストを返す。"""
    n = len(fields); f0 = fields[0]
    lk, fk = prof.get("last_name_kana", ""), prof.get("first_name_kana", "")
    if key in ("name", "kana"):
        last, first = (prof.get("last_name", ""), prof.get("first_name", "")) if key == "name" else (lk, fk)
        if key == "kana" and re.search(r"(ひらがな|ふりがな|かな)", f0["label"] + f0["own"] + f0["ph"]) and not re.search(r"(カナ|カタカナ)", f0["label"] + f0["own"]):
            last, first = hira(last), hira(first)
        if n >= 2:
            sides = [side(f) for f in fields]
            return [first if s == "first" else last if s == "last" else (last if i == 0 else first) for i, s in enumerate(sides)][:n]
        s = side(f0)
        return [first if s == "first" else last if s == "last" else f"{last} {first}"]
    if key == "phone":
        p = str(prof.get("phone", ""))
        if n >= 3: return split_phone(p, 3, None)[:n]
        d = re.sub(r"\D", "", p)
        if "-" in f0["ph"]: return [f"{d[:3]}-{d[3:7]}-{d[7:]}" if len(d) == 11 else d]
        return [d]
    if key == "zip":
        z = re.sub(r"\D", "", str(prof.get("zip", "")))
        if n >= 2: return [z[:3], z[3:]]
        return [f"{z[:3]}-{z[3:]}" if "-" in f0["ph"] or (f0["maxlength"] or 0) == 8 else z]
    if key == "birth":
        y, m, d = prof.get("birth_year"), prof.get("birth_month"), prof.get("birth_day")
        if not y: return [None] * n
        if n >= 3: return [y, m, d]
        if f0["type"] == "date": return [f"{int(y):04d}-{int(m):02d}-{int(d):02d}"]
        sep = "/" if "/" in f0["ph"] else "-" if "-" in f0["ph"] else ""
        return [f"{int(y):04d}{sep}{int(m):02d}{sep}{int(d):02d}"]
    if key == "address":
        has_city = prof.get("_has_city"); has_pref = prof.get("_has_pref"); has_bld = prof.get("_has_building")
        parts = ([] if has_pref else [prof.get("prefecture", "")]) + ([] if has_city else [prof.get("city", "")]) + \
                [prof.get("address", "")] + ([] if has_bld else [prof.get("building", "")])
        return ["".join(str(x) for x in parts if x)] + [prof.get("building", "")] * (n - 1)
    if key == "age_range":
        age = int(prof.get("age") or 0); return [f"{age // 10 * 10}代"] if age else [None]
    return [prof.get(key, "")] * n

NEWSLETTER_OPTIN = True   # config.yaml の newsletter_optin で切替(entry.fill が設定)

def fill(page, prof, agree=False):
    """個人情報を入力し、入力できた欄の数を返す。"""
    fields = page.evaluate(SCAN_JS)
    for f in fields: f["key"] = classify(f)
    keys = {f["key"] for f in fields}
    prof = dict(prof, _has_city="city" in keys, _has_pref="prefecture" in keys, _has_building="building" in keys)
    filled = 0
    # ラジオ(性別)
    g = str(prof.get("gender", ""))
    for f in fields:
        if f["key"] == "gender" and f["type"] == "radio":
            if f["own"] and g and (f["own"].startswith(g[:1]) or g.startswith(f["own"][:1])):
                page.check(f'[data-kensho-i="{f["i"]}"]', force=True); filled += 1
            page.eval_on_selector(f'[data-kensho-i="{f["i"]}"]', "e => e.dataset.kenshoFilled = '1'")
    for f_ in fields:
        if f_["key"] != "optout": continue
        # メルマガ・お知らせ配信は「希望する」(当選に不利にならないよう本人の希望)。会員登録・ファンクラブ入会は作らない(しない)
        member = re.search(r"(会員登録|ファンクラブ|入会|アカウント)", f_.get("label", "") + " " + f_.get("ctx", ""))
        if NEWSLETTER_OPTIN and not member:
            want = re.search(r"^(希望する|受け取る|登録する|はい|購読する|配信を希望する|希望します)", (f_["own"] or "").strip()) and \
                   not re.search(r"(しない|不要|いいえ|受け取らない|購読済)", f_["own"] or "")
        else:
            want = re.search(r"(希望しない|受け取らない|登録しない|入会しない|不要|いいえ|しない)", f_["own"] or "")
        if want: page.check(f'[data-kensho-i="{f_["i"]}"]', force=True)
        page.eval_on_selector(f'[data-kensho-i="{f_["i"]}"]', "e => e.dataset.kenshoFilled = '1'")
    # 同じ行・同じ種類でまとめる
    groups = {}
    for f in fields:
        if f["key"] and f["type"] != "radio": groups.setdefault((f["row"], f["key"]), []).append(f)
    import time as _t
    order = sorted(groups.items(), key=lambda kv: 0 if kv[0][1] == "zip" else 1)
    auto_city = ""
    for (row, key), fs in order:
        if key in ("city", "address") and not auto_city:
            _t.sleep(1.0)   # 郵便番号から住所が自動入力されるのを待つ
            for g in fields:
                if g["key"] == "city":
                    try: auto_city = page.eval_on_selector(f'[data-kensho-i="{g["i"]}"]', "e => e.value") or ""
                    except Exception: pass
        if key == "city" and auto_city.replace(" ", "").startswith(str(prof.get("city", ""))):
            v0 = auto_city.replace(" ", "").replace("　", "")
            page.fill(f'[data-kensho-i="{fs[0]["i"]}"]', v0); filled += 1; continue
        if key == "address" and auto_city:
            town = auto_city.replace(" ", "").replace("　", "")[len(str(prof.get("city", ""))):]
            if town and str(prof.get("address", "")).startswith(town):
                prof = dict(prof, address=str(prof["address"])[len(town):])
        if key == "email": vals = [prof.get("email", "")] * len(fs)   # 確認用欄も同じ
        else: vals = values_for(key, fs, prof)
        if key == "birth" and len(fs) >= 3:
            fs = sorted(fs, key=lambda f: 0 if re.search(r"(year|年|yyyy)", f["attrs"] + f["own"] + f["ph"], re.I) else
                        1 if re.search(r"(month|月|mm)", f["attrs"] + f["own"] + f["ph"], re.I) else 2)
            vk = ["birth_year", "birth_month", "birth_day"]
        else: vk = [key] * len(fs)
        for f, v, k in zip(fs, vals, vk):
            if v in (None, ""): continue
            sel = f'[data-kensho-i="{f["i"]}"]'
            try:
                if f["tag"] == "select":
                    ov = pick_option(f["options"], v, "prefecture" if key == "prefecture" else k if key == "birth" else key)
                    if ov is None: continue
                    page.select_option(sel, value=ov)
                else:
                    page.fill(sel, str(v))
                page.eval_on_selector(sel, "e => e.dataset.kenshoFilled = '1'"); filled += 1
            except Exception: continue
    if agree:
        for cb in page.query_selector_all("input[type=checkbox]"):
            try:
                lab = cb.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '') + ' ' + ((e.closest('label,p,div,li')||{}).innerText||'').slice(0,80)")
                news = re.search(r"(メール|メルマガ|配信|案内を受け|お知らせ)", lab)
                member = re.search(r"(会員登録|ファンクラブ|入会|アカウント作成)", lab)
                if member: continue
                if (re.search(r"(同意|規約|個人情報|プライバシー|承諾)", lab) and not news) or (news and NEWSLETTER_OPTIN):
                    cb.check(force=True); cb.evaluate("e => e.dataset.kenshoFilled = '1'")
            except Exception: continue
    return filled
