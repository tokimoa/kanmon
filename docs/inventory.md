# 在庫移動で動作を確かめる

時間割の画面やモデル接続を使わず、CLI と MCP で同じ制御機構を試せます。架空の単一商品の拠点間移動です。倉庫 hub は40個、店舗 store は3個で始まります。倉庫の上限は80個、店舗は20個です。

## 1. 依頼と試行

ソース版は `uv sync --frozen` の後、各コマンドの kanmon の前に `uv run --offline --no-sync` を付けてください。インストール済みならそのまま使えます。新しい作業ディレクトリで実行します。

```sh
kanmon inventory show
kanmon inventory propose '倉庫から店舗へ12個'
```

balances は現在の在庫、plan.effect は試行結果です。10個以上なので state は review になります。

| 拠点 | 確定前 | 試行 |
| --- | ---: | ---: |
| 倉庫 | 40 | 28 |
| 店舗 | 3 | 15 |
| 合計 | 43 | 43 |

## 2. 人が操作文書を修正する

表示された plan.document の JSON を編集し、transfer.json として保存します。[編集例](../examples/transfer.json) も使えます。

```json
{"from":"hub","to":"store","units":7}
```

以下の TOKEN は手順1の提案結果にある token に置き換えます。

```sh
kanmon inventory edit transfer.json --token TOKEN
```

7個なら ready です。再検証後に表示された **新しい版** の token を使って確定します。

```sh
kanmon inventory commit --actor planner --token NEW_TOKEN
kanmon inventory show
kanmon inventory history
```

倉庫33個、店舗10個になります。12個の案をそのまま承認する場合は、編集を省いて `kanmon inventory commit --actor lead --token TOKEN` を使います。

## 3. 拒否を試す

初期状態で「倉庫から店舗へ18個」は店舗の上限超過、「店舗から倉庫へ4個」は在庫不足で blocked になります。数量を直して再検証するか `kanmon inventory dismiss --token TOKEN` で取り下げます。

既定の保存先は `.kanmon-demo/inventory.sqlite` です。違う名前の DB で別の操作を試せます。

```sh
kanmon inventory --db trial.sqlite propose '店舗から倉庫へ4個'
```

## 4. MCP から提案する

ソース版で `uv sync --frozen --extra mcp` を実行します。下の例の絶対パスを置き換え、先に同じファイルに対して `kanmon inventory --db /absolute/path/inventory.sqlite show` を実行します。

```toml
[mcp_servers.kanmon_inventory]
command = "/absolute/path/kanmon/.venv/bin/kanmon"
args = ["inventory", "--db", "/absolute/path/inventory.sqlite", "mcp"]
```

1. inspect_inventory から revision と在庫を取得します。
2. propose_transfer に `{"revision":0,"source":"hub","target":"store","units":12}` を渡します。revision は直前の読取値にします。
3. 人が CLI の show で内容を確認し、必要に応じて編集・承認します。エージェントは inspect_inventory で結果を確認できます。

MCP は提案と参照の2ツールだけです。外部アプリに渡す数量はデモ用に限ります。CLI の役割指定は模擬操作です。実運用には独立した認証と DB・シェル権限の分離が必要です。
