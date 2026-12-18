# kensho: 会員登録不要の懸賞を集めて応募する個人用ツール

## 流れ
1. `cp profile.example.yaml profile.yaml` → 本名・実在の情報を記入(`agree_terms: true` も設定)
2. `python3 discover.py` … koubo.jp から「応募時の会員登録: 不要」で締切前のものを収集
3. `python3 entry.py list` … 候補を確認。主催者サイトで規約を読み、よければ
4. `python3 entry.py approve <ID> ...` … 承認したものだけが応募対象
5. `python3 entry.py run --review` … 入力まで自動、送信は自分で押す(既定)
   `config.yaml` の `auto_submit: true` にすると承認済みのみ自動送信

## 安全設計
- CAPTCHA・ログイン・カード入力・SNS連携が出たら見送る(回避しない)
- 規約に自動応募の禁止らしき記載があれば見送る
- 偽情報は使わない。同意チェックは profile の `agree_terms: true` のときだけ
- 取得は robots.txt で許可された /contest/<ID> のみ、3秒間隔
- 1回の応募数に上限

## 注意
- 多くの懸賞は規約で自動応募を禁止しており、発覚すると当選無効になり得ます。承認前に必ず規約を確認してください。
- 主催者サイトごとにフォームが違うため、入力は項目名からの推定です。入力項目が3つ未満なら見送ります。
- 実サイトでの動作はこの環境から確認できていません(ローカルのテストフォームのみ検証済み)。

## 全自動モード(現在の既定)
`config.yaml`: auto_submit / auto_approve = true、respect_bot_ban = false。
`./run_daily.sh` を cron などで毎日実行すれば、収集→応募まで無人で動きます。
CAPTCHA・ログイン・カード入力が出たものだけは見送り、`entry.py list` や DB の note で確認できます。
規約の確認と応募結果の責任は利用者本人にあります。

## PCを付けっぱなしにしない(GitHub Actionsで毎日自動実行)
1. このフォルダを **非公開(private)** の GitHub リポジトリに push
2. Settings → Secrets and variables → Actions → New repository secret
   名前 `PROFILE_YAML`、値に profile.yaml の中身をそのまま貼る
3. Actions タブで `kensho-daily` を有効化。毎日9:00(JST)に自動実行、手動実行も可
※ profile.yaml 自体はコミットしないこと(.gitignore済み)

## 購入・怪しいサイトの除外(常時有効)
- 応募先は https かつ企業・団体ドメイン(.co.jp .or.jp .go.jp .lg.jp .ac.jp .ne.jp)+ trusted_domains.txt。厳しくしたい場合は config.yaml の strict_mode を true に(許可リストのみ)
- それ以外(.com 等)は config.yaml の allowed_domains に自分で追加したものだけ許可
- 短縮URL・http は除外。blocked_domains で個別除外も可
- ページに「クレジットカード・決済・お支払い・購入・カート・送料・参加費・有料」等があれば応募しない

## 応募記録(results.md)
毎回の実行後、リポジトリ直下の results.md に「応募済み・未確認・失敗(理由)・応募待ち」とアンケート回答が保存されます。
Actions の実行ページの Summary にも同じ内容が出ます。

## アンケート・クイズ・reCAPTCHA の懸賞
自動では回答を作りません(GitHub Models は2026年7月30日に終了したため)。これらは results.md の「🧩 Claudeと仕上げる」に入ります。
チャットで Claude に「仕上げて」と頼むと、Claude in Chrome で各ページに入力し、送信の手前で止めます。確認・チェック・送信はご自身で行い、送信したURLを manual_done.txt に書くと応募済みになります。

## 収集元
- koubo.jp(サイトマップから「応募時の会員登録: 不要」のもの)
- Lucky Dip!(lucky.jp、1996年〜)の新着一覧。SNS・会員登録・購入・はがき・作品募集のタグや記載があるものは除外
- チャンスイット(chance.com)は自動アクセスを拒否しているため使いません
results.md の「許可リスト外で見送った応募先」に、信頼できる大手があれば trusted_domains.txt に追加してください。

## 賞品の好み(2026-12-18 時点)
- 欲しい: 金券(QUOカード・商品券・図書カードなど)、ちいかわ・サンリオなどの可愛いキャラクター、一般的なアニメ(劇場版・ポケモン・鬼滅など)
- いらない: カレンダー・手帳、絵本、子ども向け(おもちゃ・知育・ベビー・受験生向け)、ねじ、萌え・転生/異世界系、ソーシャルゲーム関連
- 応募しない: ログインが必要なもの(muse 担当)、地域限定で対象外、フリーメール不可、muse で応募済み(already_entered.txt)
- アンケート: 購入・使用経験は「いいえ」、知っているかは「はい」、魅力はページの強調点から選ぶ。職業は会社員
