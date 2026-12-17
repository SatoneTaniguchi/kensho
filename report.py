"""応募記録を results.md に書き出す(応募済み・失敗・見送りすべて)。個人情報は含めない。"""
import json, os
from db import connect
db = connect()
LABEL = {"entered": "✅ 応募済み", "entered?": "⚠️ 送信したが完了未確認", "failed": "❌ 失敗", "approved": "⏳ 応募待ち"}
out = ["# 懸賞 応募記録", "", "失敗・未確認のものは、URLから手動で応募できます。", ""]
for st in ["entered", "entered?", "failed", "approved"]:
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
n = db.execute("SELECT status, COUNT(*) FROM campaigns GROUP BY status").fetchall()
out += ["## 集計", "", " / ".join(f"{s}: {c}" for s, c in n)]
open("results.md", "w").write("\n".join(out) + "\n")
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a").write("\n".join(out) + "\n")
print("results.md を更新")
