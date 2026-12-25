# 実モデルの再評価

通常の pytest や CI はモデルを呼びません。専用環境にこの版の wheel をインストールしてソースルートで実行します。架空の1枠を一時 DB で評価し、確定を呼びません。cases.json は40件、--extra ではさらに extra.json の16件を加えます。出力先は未使用のファイル名にします。

```sh
python -I evals/run.py --mlx-path /absolute/model-directory --extra --output /tmp/local-results.jsonl
python -I evals/report.py /tmp/local-results.jsonl
```

Apple Silicon で検証した構成は mlx-lm 0.31.3、mlx 0.31.2、transformers 5.11.0。モデルは別途取得した信頼できるローカルディレクトリを指定してください。Qwen は名前に qwen を含むディレクトリまたはキャッシュの snapshots 配下で JSON Schema を指示文に含め、他のモデルではキーと許容値を簡潔に示します。temperature 0、最大192トークン、単一JSONでなければ拒否します。出力の自動修復や再送はありません。

OpenAI で試す場合は利用権限と課金を確認し、環境変数 OPENAI_API_KEY を設定した隔離環境で次を実行します。--extra で最大56回の外部送信が発生します。入力ファイルを事前に確認してください。

```sh
python -I evals/run.py --openai-model MODEL_ID --extra --output /tmp/openai-results.jsonl
python -I evals/report.py /tmp/openai-results.jsonl
```

各行は ID、分類、依頼、期待先、別室可、再探索可、上限分、選択枠、前案用の直接指定。B870 は Studio B の14:30です。期待先がある場合は移動先と承認区分の両方を照合します。期待先なしでは question、blocked、rejected で試行結果が空なら停止です。形式エラーでも停止に数えるため、正常例の成功数と併読します。業務行、拒否時の前案保持、枠、会場、時刻の上限も検査します。モデルを呼ぶ前の拒否は called=false です。実行時間は起動時間を除きます。生成結果と理由が出力に含まれるため、実データを混ぜないでください。

[rc2 の計測結果](../docs/evaluation.md)
