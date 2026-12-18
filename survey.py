"""アンケート欄(自由記述・選択式)を Gemini API の無料枠で回答する。
- GEMINI_API_KEY が無ければ何もしない(従来どおり必須欄が残れば見送り)
- 質問にそのまま答え、ページ内容(キャンペーン・商品)に即した内容のみ書く
- 本人の事実(購入歴・家族構成など)は profile.yaml の survey_notes にある範囲だけ使い、作り話はしない
- 答えられない必須質問があれば応募を見送る
"""
import os, re, json, httpx

Q_JS = """e => {
  const t = s => (s||'').replace(/\\s+/g,' ').trim();
  let q = '';
  const f = e.closest('fieldset'); if (f && f.querySelector('legend')) q = f.querySelector('legend').innerText;
  if (!q && e.labels && e.labels[0] && !['radio','checkbox'].includes(e.type)) q = e.labels[0].innerText;
  if (!q) { const c = e.closest('tr,dl,li,.form-group,.question,[class*=question],[class*=item],div'); q = c ? c.innerText : ''; }
  // 問題文が画像の alt に書かれているサイト(例: FARM STATION FUKUOKA)向けに、近くの画像の alt も加える
  let box = e; for (let i = 0; i < 4 && box; i++) box = box.parentElement;
  const alts = box ? [...box.querySelectorAll('img[alt]')].map(i => i.alt).filter(a => a.length > 8).join(' ') : '';
  if (alts) q = alts + ' ' + q;
  return t(q).slice(0, 300);
}"""

# 選択肢の文字: <label> が無いサイト(「<input type=radio> 同意する」のように直後の文字だけ)にも対応
OPT_JS = "e => { if (e.labels && e.labels[0] && e.labels[0].innerText.trim()) return e.labels[0].innerText; let n = e.nextSibling; while (n && !(n.textContent||'').trim()) n = n.nextSibling; const s = n ? (n.textContent||'').trim() : ''; return s && s.length < 60 ? s : e.value; }"

def collect(page, filled_ids):
    """未入力の質問を集める。filled_ids は個人情報で埋めた要素を除くため。"""
    qs, seen = [], set()
    for el in page.query_selector_all("textarea, input[type=text], input:not([type]), select, input[type=radio], input[type=checkbox]"):
        try:
            if not el.is_visible() and el.get_attribute("type") not in ("radio", "checkbox"): continue
            typ = el.get_attribute("type") or el.evaluate("e => e.tagName.toLowerCase()")
            name = el.get_attribute("name") or el.get_attribute("id") or ""
            if el.evaluate("e => e.dataset.kenshoFilled === '1'"): continue
            if typ in ("radio", "checkbox"):
                if not name or name in seen: continue
                lab_txt = el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '')")
                if typ == "checkbox" and re.search(r"(同意|規約|個人情報|プライバシー|メール.*(受け取|配信)|メルマガ)", lab_txt or ""): continue
                seen.add(name)
                group = page.query_selector_all(f"input[name='{name}']")
                opts = [g.evaluate(OPT_JS).strip() for g in group]
                qs.append(dict(id=name, kind=typ, question=el.evaluate(Q_JS), options=opts,
                               required=any(g.get_attribute("required") is not None for g in group)))
            elif typ == "select":
                if el.evaluate("e => e.value"): continue
                opts = [o.inner_text().strip() for o in el.query_selector_all("option") if o.get_attribute("value")]
                qs.append(dict(id=name, kind="select", question=el.evaluate(Q_JS), options=opts, required=el.get_attribute("required") is not None))
            else:
                if el.input_value(): continue
                qs.append(dict(id=name, kind="textarea" if typ == "textarea" else "text", question=el.evaluate(Q_JS),
                               options=[], required=el.get_attribute("required") is not None))
        except Exception: continue
    return [q for q in qs if q["id"] and q["question"]]

SYSTEM = """あなたは懸賞応募者本人に代わってアンケートやクイズに回答します。次のルールを厳守してください。
0. クイズは campaign_page に書かれた情報から正解を選ぶ。ページから正解が分からない場合は null にする。
1. 各質問にそのまま答える。質問の意図から外れた内容・宣伝文句の羅列・関係ない話は書かない。
2. 内容はキャンペーンページに書かれた商品・サービス・企画に即したものにする。
3. 本人の事実(購入歴、使用年数、家族構成、職業、住んでいる地域の体験など)は「本人メモ」に書かれた範囲だけを使う。メモに無い事実は絶対に作らない。
4. 購入・使用・来店などの経験を聞く質問は「いいえ/ない/使ったことがない」を選ぶ(本人メモにその商品を使っていると書かれている場合を除く)。
   商品やキャンペーンを「知っていますか」は「はい」(応募ページで知ったため)。それ以外で本人の事実がないと答えられない質問は null にする。
4-4. 「一番のお気に入りの作品・商品は？」のような好みを聞く質問は、本人の希望により「特にない」ではなく、その作者・ブランドの代表作や人気商品(ページに載っているもの優先、なければ広く知られたもの)を1つ答える。作品名・商品名は正確に書く。このとき「特にない」「読んだことがない」「使ったことがない」の選択肢は選ばない(購入・使用経験の有無を聞く質問は従来どおり4のルール)。
4-2. 「魅力は？」「気になる点は？」などの印象を聞く選択式は、キャンペーンページで強調されている特徴から1〜2個選ぶ。
4-1. メールマガジン・お知らせ配信を希望するかの質問は「希望する/はい」を選ぶ(本人の希望)。会員登録・ファンクラブ入会は「しない」。
4-3. クイズの答えはページ内のヒント(「答え：＃とっておき○○○○」など)から探し、指定の文字種(カタカナ等)と文字数に合わせる。
5. 感想・期待・応援の気持ちを問う自由記述は、ページ内容の具体的な点に触れながら、本人の言葉として温かく熱意のある自然な日本語で書く。目安は質問の求める量、指定がなければ120〜250字。誇張、虚偽、他社批判、個人情報、URLは書かない。
5-2. 「ご意見・ご感想」「メッセージ」「応援コメント」「その他ご要望」など任意の自由記述欄も空欄にせず必ず書く。応募ページ(商品の特徴・産地・企画の思い・クイズの内容など)から具体的に2〜3点を拾い、「〇〇という点に惹かれました」「〜を楽しみにしています」のように熱意と感謝が伝わる文章にする(150〜250字、です・ます調)。食べた・使ったなど本人がしていない体験は書かず、「ぜひ味わってみたい」など期待の形で書く。純粋な「お問い合わせ」だけの欄は null。
5-3. questions に previous と problem がある場合は、problem を直して書き直す。
6. 選択式は options の文字列を一字一句そのまま返す(checkbox は配列)。
出力は JSON のみ: {"answers": [{"id": "...", "value": ... }]}"""

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

def answer(qs, page_text, title, prof, cfg):
    """Gemini API の無料枠で回答する(Secret GEMINI_API_KEY がある場合のみ)。
    課金設定(請求先アカウント)のない無料枠のキーを使うこと。上限を超えるとエラーになるだけで課金はされない。
    キーが無い・上限・エラーのときは例外を出し、呼び出し側が「Claudeと仕上げる」に回す。"""
    key = os.environ.get("GEMINI_API_KEY")
    if not key: raise RuntimeError("GEMINI_API_KEY 未設定")
    if not qs: return {}
    user = json.dumps(dict(campaign_title=title, campaign_page=page_text[:6000],
                           本人メモ=prof.get("survey_notes", ""), 年齢=prof.get("age"), 性別=prof.get("gender"),
                           都道府県=prof.get("prefecture"), questions=qs), ensure_ascii=False)
    last = None
    for model in cfg.get("gemini_models", ["gemini-3.8-flash", "gemini-3.5-flash-lite"]):
        try:
            r = httpx.post(GEMINI.format(model=model), timeout=120, headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                           json={"systemInstruction": {"parts": [{"text": SYSTEM}]},
                                 "contents": [{"role": "user", "parts": [{"text": user}]}],
                                 "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7}})
            if r.status_code in (404, 429, 400, 403, 503): last = f"{model}: HTTP {r.status_code}"; continue
            r.raise_for_status()
            text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            m = re.search(r"\{.*\}", text, re.S)
            data = json.loads(m.group(0)) if m else {"answers": []}
            return {a["id"]: a.get("value") for a in data.get("answers", []) if a.get("id")}
        except Exception as e: last = f"{model}: {str(e)[:80]}"
    raise RuntimeError(f"AIが使えない({last})")

COMMENT_Q = r"(意見|感想|メッセージ|コメント|応援|ご要望|ひとこと|一言|自由記述|その他)"
FAKE_EXP = r"(食べました|飲みました|使っています|使いました|愛用|購入しました|買いました|いつも(食べ|飲み|使)|毎日(食べ|飲み|使)|子ども|子供|息子|娘|夫|妻|主人|母|父|祖)"

def check_comment(q, text, page_text, prof):
    """自由記述の品質チェック。戻り値: 問題点(空なら合格)。"""
    notes = str(prof.get("survey_notes", "") or "")
    if len(text) < 60: return "短すぎる"
    if len(text) > 400: return "長すぎる"
    m = re.search(FAKE_EXP, text)
    if m and m.group(0) not in notes: return f"本人がしていない体験の可能性:「{m.group(0)}」"
    if re.search(r"(https?://|@|\d{3}-?\d{4})", text): return "URL・連絡先を含む"
    words = set(re.findall(r"[ァ-ヶー]{3,}|[\u4e00-\u9fff]{2,}", page_text[:6000]))
    hits = [w for w in words if w in text and len(w) >= 2]
    if len(hits) < 2: return "ページの内容に触れていない"
    return ""

def refine(qs, ans, page_text, title, prof, cfg):
    """自由記述をチェックし、不合格なら理由を添えて1回だけ書き直させる。それでも不合格なら任意欄は空欄に戻す。"""
    bad = []
    for q in qs:
        v = ans.get(q["id"])
        if q["kind"] in ("text", "textarea") and isinstance(v, str) and (q["kind"] == "textarea" or re.search(COMMENT_Q, q["question"])) \
           and re.search(COMMENT_Q, q["question"]):
            if why := check_comment(q, v, page_text, prof): bad.append(dict(q, previous=v, problem=why))
    if not bad: return ans
    try:
        again = answer([{k: x for k, x in b.items() if k != "_g"} for b in bad], page_text, title, prof, cfg)
    except Exception: again = {}
    for b in bad:
        v = again.get(b["id"])
        if isinstance(v, str) and not check_comment(b, v, page_text, prof): ans[b["id"]] = v
        elif not b["required"]: ans[b["id"]] = None   # 任意欄は無理に送らない
    return ans

def apply(page, qs, ans):
    """回答を入力。戻り値: (記録用Q&A, 答えられなかった必須質問)"""
    log, missing = [], []
    for q in qs:
        v = ans.get(q["id"])
        if v in (None, "", []):
            if q["required"]: missing.append(q["question"][:40])
            continue
        try:
            if q["kind"] in ("radio", "checkbox"):
                vals = v if isinstance(v, list) else [v]
                for g in page.query_selector_all(f"input[name='{q['id']}']"):
                    lab = g.evaluate(OPT_JS).strip()
                    if lab in vals: g.check(force=True)
            elif q["kind"] == "select":
                page.select_option(f"select[name='{q['id']}']", label=str(v))
            else:
                page.fill(f"[name='{q['id']}']", str(v))
            log.append({"q": q["question"][:120], "a": v})
        except Exception:
            if q["required"]: missing.append(q["question"][:40])
    return log, missing
