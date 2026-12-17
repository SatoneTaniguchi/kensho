# kensho(懸賞自動応募ツール)
目的: koubo.jp から会員登録不要の懸賞を集め、本人情報(profile.yaml)でフォーム入力・送信する。
## やること
1. profile.yaml が無ければ profile.example.yaml をコピーし、ユーザーに実在情報の記入を依頼
2. `pip install -r requirements.txt && playwright install chromium`
3. `./run_daily.sh` を実行し、ログと DB(kensho.db の note 列)を確認
4. failed の理由を見て、entry.py の入力ルール(RULES)や discover.py の解析を実サイトに合わせて修正
5. `python3 tests/test_entry.py` が PASS することを確認
## 守ること
- CAPTCHA・ログイン・カード入力は回避せず見送る
- 偽の個人情報は使わない
- アクセス間隔(request_interval_sec)を短くしない
