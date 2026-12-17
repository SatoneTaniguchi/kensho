"""応募記録を results.md に書き出す(応募済み・失敗・見送りすべて)。個人情報は含めない。"""
import json, os
from db import connect
db = connect()
LABEL = {"captcha": "🧩 Claudeと仕上げる(reCAPTCHA・アンケート・クイズあり。Claude がChromeで入力、確認と送信はご自身で)", "entered": "✅ 応募済み", "entered?": "⚠️ 送信したが完了未確認", "failed": "❌ 失敗", "approved": "⏳ 応募待ち"}
out = ["# 懸賞 応募記録", "", "失敗・未確認のものは、URLから手動で応募できます。", ""]
for st in ["captcha", "entered", "entered?", "failed", "approved"]:
    rows = db.execute("SELECT * FROM campaigns WHERE status=? ORDER BY updated DESC", (st,)).fetchall()
    out += [f"## {LABEL[st]}({len(rows)}件)", ""]
    if not rows: out += ["なし", ""]; continue
    out += ["| 更新 | 懸賞 | 締切 | 結果・理由 | 応募先 |", "|---|---|---|---|---|"]
    for r in rows:
        t = (r["title"] or "").replace("|", "/")
        if not t or "コンペ情報なら" in t: t = "(名称未取得)"
        note = (r["note"] or "").replace("|", "/").replace("\n", " ")[:120]
        out.append(f"| {(r['updated'] or '')[:16]} | [{t[:40]}]({r['koubo_url']}) | {r['deadline'] or ''} | {note} | [開く]({r['entry_url']}) |")
    out.append("")
    if st in ("entered", "entered?"):
        for r in rows:
            qa = json.loads(r["answers"] or "[]")
            if qa:
                out += [f"<details><summary>アンケート回答: {(r['title'] or '')[:40]}</summary>", ""]
                out += [f"- **Q** {x['q']}\n  - **A** {x['a']}" for x in qa] + ["", "</details>", ""]
# 許可リスト外で見送った応募先(信頼できる大手なら trusted_domains.txt に追加すると応募対象になる)
rows = db.execute("SELECT note, title, entry_url FROM campaigns WHERE note LIKE '許可リスト外%' ORDER BY updated DESC").fetchall()
if rows:
    from collections import OrderedDict
    doms = OrderedDict()
    for r in rows:
        d = r["note"].split(":")[-1].strip(); doms.setdefault(d, []).append((r["title"] or "")[:40])
    out += ["## 🔎 許可リスト外で見送った応募先", "", "信頼できる大手・公式なら、ドメインを trusted_domains.txt に1行追加すると次回から応募対象になります。", "",
            "| ドメイン | 件数 | 懸賞の例 |", "|---|---|---|"]
    out += [f"| {d} | {len(t)} | {t[0].replace('|', '/')} |" for d, t in list(doms.items())[:40]] + [""]
n = db.execute("SELECT status, COUNT(*) FROM campaigns GROUP BY status").fetchall()
out += ["## 集計", "", " / ".join(f"{s}: {c}" for s, c in n)]
open("results.md", "w").write("\n".join(out) + "\n")
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a").write("\n".join(out) + "\n")
print("results.md を更新")
