# 実モデルの再評価

通常の pytest や CI はモデルを呼びません。専用環境にこの版の wheel をインストールしてソースルートで実行します。架空のデータを一時 DB で評価し、確定を呼びません。cases.json は40件、--extra ではさらに extra.json の16件を加えます。出力先は未使用のファイル名にします。

```sh
python -I evals/run.py --offline --extra --flows --goals --output /tmp/offline-results.jsonl
python -I evals/run.py --mlx-path /absolute/model-directory --extra --flows --goals --output /tmp/local-results.jsonl
python -I evals/report.py /tmp/offline-results.jsonl /tmp/local-results.jsonl
```

Apple Silicon で検証した構成は mlx-lm 0.31.3、mlx 0.31.2、transformers 5.11.0。モデルは別途取得した信頼できるローカルディレクトリを指定してください。Qwen は名前に qwen を含むディレクトリまたはキャッシュの snapshots 配下で JSON Schema を指示文に含め、他のモデルではキーと許容値を簡潔に示します。temperature 0、最大192トークン、単一JSONでなければ拒否します。出力の自動修復や再送はありません。

OpenAI で試す場合は利用権限と課金を確認し、環境変数 OPENAI_API_KEY を設定した隔離環境で次を実行します。全84件で最大84回の外部送信が発生します。入力ファイルを事前に確認してください。

```sh
python -I evals/run.py --openai-model MODEL_ID --extra --flows --goals --output /tmp/openai-results.jsonl
python -I evals/report.py /tmp/openai-results.jsonl
```

各行は ID、分類、依頼、期待先、別室可、再探索可、上限分、選択枠、前案用の直接指定。B870 は Studio B の14:30です。期待先がある場合は移動先と承認区分の両方を照合します。停止は拒否、業務上の競合、質問を区別します。形式・接続エラーは理由を分類し、正解に含めません。事前検査で止まれば called=false です。

`--extra --flows` は各経路で利用できます。追加の時間割 F01〜F08 は末尾に回答後の期待先を持ちます。F06 は以前の案を新たに検証し直します。在庫 I01〜I04 は ID、分類、依頼、上限、減数可否、期待状態です。S10、S11、H10 も回答後まで確認します。採点用の仮想担当者は事前指定の候補がある場合だけ回答します。再開の列には前案復帰も含みます。各ケースの実行時間はモデルの起動時間を除きます。出力にはモデルの応答が含まれます。実データを混ぜず、配布物から除外してください。

`--extra --flows --goals` で84件です。追加の T 系は ID、依頼、次の枠の許可分、開始分、後続への希望上限、期待状態です。W 系は ID、依頼、移動上限、店舗目標、倉庫下限、部分補充可否、期待状態です。blocked の追加許可と解なしの impossible を区別します。モデルなしの比較では --offline を --numbers に替えて漢数字の前処理を試せます。

別セットは3つの追加フラグをまとめて `--holdout` に置き換えて実行します。8件を新規 DB で2周し、外部推論は最大16回です。モデルを呼ぶ実行は明示的に許可された専用環境に限ります。

[rc5 の計測結果](../docs/evaluation.md)

計測済みの84件または追加16行を再検証するには、同じ環境から `python -I evals/replay.py PATH_TO_JSONL` を使います。事前に生成した信頼できる評価結果を指定してください。保存応答を使い、欠落した形式不備は失敗として扱います。呼出有無、状態、試行、再開、判定を照合します。生成時間や接続障害の原因は再現しません。

## 事前委任の20件

    python -I evals/run.py --offline --autonomy --output /tmp/plan-local.jsonl
    python -I evals/run.py --mlx-path /absolute/model-directory --autonomy --output /tmp/plan-qwen.jsonl
    python -I evals/run.py --openai-model MODEL_ID --autonomy --output /tmp/plan-gpt.jsonl
    python -I evals/report.py /tmp/plan-*.jsonl
    python -I evals/replay.py /tmp/plan-*.jsonl

各経路は独立です。外部送信の対象は自由な希望8件で、比較は各最大3回です。呼出ごとの要求フィールドと応答を記録します。再生には完全な記録を使います。
