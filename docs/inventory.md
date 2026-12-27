# 在庫移動で動作を確かめる

時間割の画面やモデル接続を使わず、CLI と MCP で同じ制御機構を試せます。架空の単一商品の拠点間移動です。倉庫 hub は40個、店舗 store は3個で始まります。倉庫の上限は80個、店舗は20個です。

## 目標から数量を決める

```sh
kanmon inventory --db goal.sqlite --summary goal '店舗を8個まで補充、倉庫は35個以上残して' --maximum 4
kanmon inventory --db goal.sqlite --summary answer accept --token TOKEN
kanmon inventory --db goal.sqlite document
```

最初の出力にある token を TOKEN に入れてください。5個必要ですが許可は4個です。試行後の店舗は7個、目標まであと1個です。別の新規 DB で最初のコマンドに `--partial` を付けると確認を省けます。`--reserve 36` を加えると倉庫の下限は依頼と設定の厳しい方になります。目標達成済み、移動余力なし、意図が不明な場合は試行しません。既定出力は JSON です。document の intent は固定欄、transfer は編集欄です。

goal、assist、replan は `--mlx-path` または `--openai-model` を指定できます。後者は環境変数 OPENAI_API_KEY を使い、外部送信と課金が生じ得ます。既知文法を優先し、文法外の依頼文と、goal では両拠点の現在数も送ります。例「今お店にある分にあと五つ追加。倉庫の残りは最低三十個で。」。モデルだけで解釈した候補は人が確認します。replan は移動数量を含む依頼を受け、上限と倉庫下限を継承します。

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

経路を維持し、訂正が3個なら以後の上限も3個になります。手修正で4個には増やせません。追加依頼の質問を取り消すには `restore --token TOKEN` を使います。前案を新しい版として検証します。従来の transfer 単体の JSON も同じ上限で検査します。文書に権限はありません。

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

## 優先条件と目標の変更

    kanmon inventory --db choice.sqlite --summary goal '店舗を10個まで補充、倉庫は35個以上残して' --maximum 6 --minimum 2 --partial --preference '倉庫の在庫を温存'

倉庫の下限から許される移動は最大5個です。部分補充を委任しているので、2〜5個を比較します。倉庫を優先すると2個、目標達成を優先すると5個です。自由な希望の比較で外部モデルを指定すると、希望、指標、制約の種類、候補番号と数値も送信され得ます。

replan は元の店舗目標を維持します。部分補充を許可していない状態で減数して目標を下回る場合は、手編集でも確認が必要です。accept はその版の数量にだけ有効です。目標自体を変えるときは同じ DB で次を使います。

    kanmon inventory --db choice.sqlite --summary retarget '店舗を7個まで補充、倉庫は35個以上残して' --token TOKEN

直前の移動上限、最低量、倉庫下限、部分補充の許可を引き継ぎます。上限を広げるには新しい依頼が必要です。document が発行する JSON は版と発行識別子を照合します。移動だけを記した素の JSON は現在の token に対する手入力として扱います。
