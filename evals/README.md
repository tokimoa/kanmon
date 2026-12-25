# 実モデルの再評価

通常の pytest や CI はモデルを呼びません。専用環境にこの版の wheel をインストールしてソースルートで実行します。架空のデータを一時 DB で評価し、確定を呼びません。cases.json は40件、--extra ではさらに extra.json の16件を加えます。出力先は未使用のファイル名にします。

```sh
python -I evals/run.py --offline --extra --flows --output /tmp/offline-results.jsonl
python -I evals/run.py --mlx-path /absolute/model-directory --extra --flows --output /tmp/local-results.jsonl
python -I evals/report.py /tmp/offline-results.jsonl /tmp/local-results.jsonl
```

Apple Silicon で検証した構成は mlx-lm 0.31.3、mlx 0.31.2、transformers 5.11.0。モデルは別途取得した信頼できるローカルディレクトリを指定してください。Qwen は名前に qwen を含むディレクトリまたはキャッシュの snapshots 配下で JSON Schema を指示文に含め、他のモデルではキーと許容値を簡潔に示します。temperature 0、最大192トークン、単一JSONでなければ拒否します。出力の自動修復や再送はありません。

OpenAI で試す場合は利用権限と課金を確認し、環境変数 OPENAI_API_KEY を設定した隔離環境で次を実行します。--extra で最大56回の外部送信が発生します。入力ファイルを事前に確認してください。

```sh
python -I evals/run.py --openai-model MODEL_ID --extra --output /tmp/openai-results.jsonl
python -I evals/report.py /tmp/openai-results.jsonl
```

各行は ID、分類、依頼、期待先、別室可、再探索可、上限分、選択枠、前案用の直接指定。B870 は Studio B の14:30です。期待先がある場合は移動先と承認区分の両方を照合します。停止は拒否、業務上の競合、質問を区別します。形式・接続エラーは理由を分類し、正解に含めません。事前検査で止まれば called=false です。

`--extra --flows` はモデルなしと MLX で利用できます。追加の時間割 F01〜F08 は末尾に回答後の期待先を持ちます。F06 は以前の案を新たに検証し直します。在庫 I01〜I04 は ID、分類、依頼、上限、減数可否、期待状態です。S10、S11、H10 も回答後まで確認します。採点用の仮想担当者は事前指定の候補がある場合だけ回答します。再開の列には前案復帰も含みます。各ケースの実行時間はモデルの起動時間を除きます。出力にはモデルの応答が含まれます。実データを混ぜず、配布物から除外してください。

[rc3 の計測結果](../docs/evaluation.md)
