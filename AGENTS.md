# 開発ガイド

Python 3.11 以上と uv を使用します。専用の作業コピーで実行してください。

```sh
uv sync --frozen --extra mcp
uv run --offline --no-sync pytest -q
uv run --offline --no-sync kanmon demo --new
```

表示された URL のポートを使い、別のターミナルでブラウザ検証を実行します。初期状態の専用 DB を使ってください。テストは時間割を変更します。

```sh
npm install --prefix .venv/browser --no-save --ignore-scripts playwright@1.62.1
.venv/browser/node_modules/.bin/playwright install chromium --only-shell
NODE_PATH="$PWD/.venv/browser/node_modules" node tests/browser.cjs PORT
```

- [業務アダプター](docs/adapters.md) を参照。core は個別業務を import しません。共通の回帰テストは tests/test_engine.py、在庫移動は tests/test_inventory.py に追加します。
- [複数枠と MCP](docs/cooperation.md) の変更は tests/test_cooperation.py で stdio まで検証します。外部エージェントに回答や確定の権限を足さないでください。
- [自動調整](docs/agent.md) の検証では外部モデルを呼ばず、tests/test_agent.py の模擬応答を使います。
- [設計](docs/design.md) を読み、入力、判定、保存を分けます。再検証と確定の両方で gate を通し、試行と反映には dryrun_plan と run_plan を使います。
- 役割の自己承認やエージェントによる確定は許可しません。古い案は再利用せず、成否が不明なら履歴を確認します。
- 操作を足すときは tests/test_desk.py で競合、拒否、試行後の不変性、同時操作を確認します。画面は src/kanmon/timetable/web と tests/browser.cjs を一緒に変更します。
- .kanmon-demo はローカル専用です。既存の DB を消したり、入力・実行ログ・認証情報を配布物に含めたりしないでください。

## リリース候補の検証

- tests/test_release.py は試行と確定の分離、役割変更、外部キー、操作ID、モデルの許可範囲を検査します。
- `uvx mypy@2.5.0 --python-executable .venv/bin/python --strict src/kanmon/core examples`
- `uvx mypy@2.5.0 --python-executable .venv/bin/python --check-untyped-defs src/kanmon`

- 委任条件は tests/test_delegation.py で確認します。標準のテストと CI では実モデルを起動しません。[実モデル評価](evals/README.md) は利用者が指定した場合に別の専用環境で実行します。

- rc3 の委任上限・語順・重複受付・再開は tests/test_rc3.py にあります。業務追加時は examples/bounded.py と docs/adapters.md を参照し、grant をモデルに作らせないでください。
- rc4 の計画と追加許可は [ガイド](docs/rc4.md) と tests/test_rc4.py を参照。別領域、版の変更、再開、削減後の増量、公開項目を検証します。

- [rc5 の委任と候補比較](docs/rc5.md) は tests/test_rc5.py と tests/browser.cjs で確認します。モデルの指標選択を権限に使わず、候補集合は業務側で再検証します。
