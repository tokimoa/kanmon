# 在庫移動で動作を確かめる

時間割の画面やモデル接続を使わず、CLI と MCP で同じ制御機構を試せます。架空の単一商品の拠点間移動です。倉庫 hub は40個、店舗 store は3個で始まります。倉庫の上限は80個、店舗は20個です。

## 判断が必要なところだけ人に聞く

新規の専用 DB で実行します。以下の TOKEN は毎回、直近の結果の token に置き換えます。

```sh
kanmon inventory --db stock.sqlite assist '倉庫から店舗へ12個' --source hub --target store --minimum 2 --maximum 5
kanmon inventory --db stock.sqlite answer accept --token TOKEN
kanmon inventory --db stock.sqlite document > bounded.json
```

出庫可能数40個、空き17個、上限5個なので、5個への減数について1回尋ねます。回答後は推論を繰り返さず、試行残高は35個と8個です。依頼と上限の小さい方が今回の数量上限です。初回に `--partial` で減数を許せば自動で試行します。下限未満のときは止まります。10個以上の試行結果は責任者待ちです。

bounded.json の transfer.units を 4 に変更します。以下の操作で再検証した後、自然言語で追加依頼できます。

```sh
kanmon inventory --db stock.sqlite edit bounded.json --token TOKEN
kanmon inventory --db stock.sqlite replan '倉庫から店舗へ3個' --token TOKEN
```

経路や委任範囲は維持されます。手修正で6個は拒否します。追加依頼の質問を取り消すには `restore --token TOKEN` を使います。前案を新しい版として検証します。従来の transfer 単体の JSON も同じ上限で検査します。文書に権限はありません。

Apple Silicon の専用環境では assist と replan に `--mlx-path /absolute/model-directory` を追加できます。モデルに渡すのは依頼文だけです。独立に読めた依頼と矛盾する解釈、経路違い、形式不備は拒否します。未知の言い換えからの候補は、減数許可があっても人の回答を待ちます。単独の Python 例は `python examples/bounded.py` です。[実モデルの検証環境](../evals/README.md)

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
