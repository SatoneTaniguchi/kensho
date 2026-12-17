"""アンケート欄(自由記述・選択式)を GitHub Models(無料枠)で回答する。
- GITHUB_TOKEN が無ければ何もしない(従来どおり必須欄が残れば見送り)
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
  return t(q).slice(0, 300);
}"""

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
                opts = [g.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : e.value)").strip() for g in group]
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
4. 本人の事実がないと答えられない質問は null にする(推測で選ばない)。
5. 感想・期待・応援の気持ちを問う自由記述は、ページ内容の具体的な点に触れながら、本人の言葉として温かく熱意のある自然な日本語で書く。目安は質問の求める量、指定がなければ120〜250字。誇張、虚偽、他社批判、個人情報、URLは書かない。
6. 選択式は options の文字列を一字一句そのまま返す(checkbox は配列)。
出力は JSON のみ: {"answers": [{"id": "...", "value": ... }]}"""

def _call(model, system, user, token):
    r = httpx.post("https://models.github.ai/inference/chat/completions", timeout=120,
                   headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
                   json=dict(model=model, temperature=0.7,
                             messages=[{"role": "system", "content": system}, {"role": "user", "content": user}]))
    r.raise_for_status()
    try: return r.json()["choices"][0]["message"]["content"]
    except Exception: raise RuntimeError(f"AIの応答が不正(HTTP {r.status_code}): {r.text[:120]!r}")

def answer(qs, page_text, title, prof, cfg):
    """GitHub Models(無料枠)で回答。Actions の GITHUB_TOKEN を使うので追加の登録・課金は不要。
    無料枠の上限に達した場合はエラーになるだけで課金はされない(有料化は自分で設定しない限り無効)。"""
    token = os.environ.get("GITHUB_TOKEN")
    if not token or not qs: return {}
    user = json.dumps(dict(campaign_title=title, campaign_page=page_text[:6000],
                           本人メモ=prof.get("survey_notes", ""), 年齢=prof.get("age"), 性別=prof.get("gender"),
                           都道府県=prof.get("prefecture"), questions=qs), ensure_ascii=False)
    last = None
    for model in cfg.get("llm_models", ["openai/gpt-4o", "openai/gpt-4o-mini"]):
        try:
            text = _call(model, SYSTEM, user, token); break
        except httpx.HTTPStatusError as e:
            last = e
            if e.response.status_code in (429, 404, 400): continue  # 上限・未対応なら次のモデル
            raise
    else:
        raise RuntimeError(f"アンケート回答AIの無料枠が上限か利用不可: {last}")
    m = re.search(r"\{.*\}", text or "", re.S)
    try: data = json.loads(m.group(0)) if m else {"answers": []}
    except json.JSONDecodeError: raise RuntimeError(f"AIの回答を読み取れず: {(text or '')[:80]!r}")
    return {a["id"]: a.get("value") for a in data.get("answers", []) if a.get("id")}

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
                    lab = g.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : e.value)").strip()
                    if lab in vals: g.check(force=True)
            elif q["kind"] == "select":
                page.select_option(f"select[name='{q['id']}']", label=str(v))
            else:
                page.fill(f"[name='{q['id']}']", str(v))
            log.append({"q": q["question"][:120], "a": v})
        except Exception:
            if q["required"]: missing.append(q["question"][:40])
    return log, missing
