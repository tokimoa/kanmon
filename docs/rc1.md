# v0.4.0rc1 導入ガイド

## 依頼をどこまで任せたか確認する

「直接指定」で試行し、競合した YAML の時刻を 14:45 から 14:30 に変更します。「読込」で同じ対象のファイルも使えます。編集内容は再検証まで未保存です。赤と緑の行が今回の編集で、左の時間割は最後に検証した版です。再検証中は入力を止めます。エラー時は入力を保ちます。

![時間割と未検証の編集行](working.png)

「複数枠」で「会場維持を優先」と回答すると、デザインシステムだけ希望より15分早く始まります。確認画面で選んだ条件、変更前後、版、承認理由と確定対象の YAML を照合できます。履歴からも開けます。

![回答後の確認画面](confirmation.png)

## 組み込み時の変更

- 公開する型と入口は `kanmon.core` の `__all__` を参照してください。業務ごとの実装は `kanmon.timetable` と `kanmon.inventory` に分かれます。
- `inspect_agent()` と `submit()` は AgentView を返し、トークン、履歴、依頼欄、内部の詳細を除きます。snapshot 全体や文書、候補には業務情報が含まれます。外部には必要な項目だけ渡してください。人の画面で改めて inspect して承認対象を確認します。
- `initialize` は信頼された初期化専用です。snapshot と write は Session を使います。トランザクション制御、スクリプト一括実行、管理表の変更を拒否します。全接続で開始前に外部キーを有効にし、遅延制約も検査します。試行は DB 全体をメモリに複製するため、対象は小規模なローカル DB です。
- 信頼したアダプターが snapshot に含めた SQLite の業務状態が照合対象です。任意の Python の隔離、外部 API やファイルの巻き戻し、DB に直接書き込める利用者への防御は含みません。

## ホストが本人を認証する場合

専用 DB の初回から、ホスト側が認証した一意で安定した ID と役割を渡します。役割変更後も同一人物には同じ ID を使います。本人情報を依頼文やリクエストの自己申告から生成しないでください。

```python
from kanmon.core import Engine, Principal
from kanmon.inventory import Inventory, transfer

agent = Engine("team.sqlite", Inventory(), principal=Principal("svc-7", "agent"))
proposal = agent.submit(agent.inspect_agent()["revision"], transfer("hub", "store", 12))
lead = Engine("team.sqlite", Inventory(), principal=Principal("staff-2", "lead"))
review = lead.inspect()
```

レビューが必要な案では、提案者と途中の編集者・回答者全員を承認者から除きます。ready は担当者が確定します。本人指定ありとデモ用 DB の混用は拒否します。認証基盤、利用者ごとの閲覧制御、DB ファイルのアクセス制御はホスト側で実装してください。外部エージェントにはホストの Python オブジェクトやシェルを渡さず、提案専用の窓口に限定します。

## 返事が届かなかった場合

操作ごとにランダムな小文字16進32桁を発行し、送信前に控えます。Web は X-Operation-Id、Python は `with operation(identifier):` で1件の操作を囲みます。Web は通信断時に照合だけを行います。手動なら同じサーバーの `/receipt/操作ID`、Python の `engine.receipt(identifier)`、在庫の `kanmon inventory receipt 操作ID` で確認します。

| 結果 | 意味 |
| --- | --- |
| ready / review / question / blocked | 案を保存。業務行は未確定 |
| denied | 入力や権限、制約による拒否 |
| failed | 処理途中の失敗を巻き戻し、失敗記録を保存 |
| done / closed | 確定 / 取り下げ |
| unknown または照合不能 | 未記録・処理中・DB 障害など。未実行とは判断できません |

結果不明時は再送せず、復旧後に操作ID、現在の業務行、履歴を照合してください。DB 自体に書き込めない場合は履歴も保証できません。操作IDは承認用のトークンとは別です。

## 以前のデモから移る

サーバーと MCP を停止し、作業ディレクトリの `.kanmon-demo` 全体を別の場所にコピーします。コピー側で起動して移行を確認してください。rc4 以前の発行識別子がない未確定案は取り下げて再提案してください。復帰時は元の環境と未変更の DB を組み合わせます。新規のデモには `--new` を使います。画面上の履歴は50件で、DB にはそれ以前の記録も残ります。自動消去はありません。
