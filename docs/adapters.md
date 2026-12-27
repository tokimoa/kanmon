# 自分の業務を追加する

業務ごとに [Domain](../src/kanmon/core/contracts.py) の4メソッドと識別子を実装し、`Engine(path, domain)` に渡します。継承、登録ファイル、サーバーの起動は不要です。アプリからは `kanmon.core` の公開 API を使います。

## 最初の5分

ソースを展開した場所で次を実行します。インストール済みなら Python で [priority.py](../examples/priority.py) を直接実行できます。

```sh
uv sync --frozen
uv run --offline --no-sync python examples/priority.py
```

チケット bug-7 の現在値 normal と試行値 urgent が並び、緊急対応のため review で止まります。サンプルは一時 DB を使い、終了時に破棄します。実装はこのファイルだけです。

| 業務 | 操作文書 | 保護する状態 | 承認の例 |
| --- | --- | --- | --- |
| [チケット](../examples/priority.py) | 優先度の文字列 | ID → 優先度 | 緊急対応 |
| [在庫](../src/kanmon/inventory/domain.py) | JSON | 拠点 → 個数 | 10個以上 |
| [時間割](../src/kanmon/timetable/domain.py) | 限定 YAML | 登壇枠 → 会場・時刻 | 告知済み、外部ルール |

## 業務側で決めること

| 要素 | 契約 |
| --- | --- |
| identity | 例 `tickets-v1`。意味やデータの互換性が失われたときに変更します。異なる識別子の DB は開けません。 |
| initialize(db, new) | 業務テーブルの初期化と検証。new が真のときだけ初期値を投入します。 |
| snapshot(db) | 保護対象すべてを文字列 ID をキーとする辞書で返します。値は JSON に往復できるデータにします。 |
| evaluate(state, scope, document) | 状態、順序付きの対象 ID、操作文書を受け取り、決定的に Decision を返します。外部通信や書き込みは行いません。 |
| write(db, changes) | 変更後の絶対値を受け取り、渡された接続だけで書き込みます。トランザクションはエンジンが管理します。 |

構文違反や対象のすり替えは `Invalid` で拒否します。既存の案は維持されます。例外メッセージは履歴に残るため、入力や秘密情報を含めないでください。

`Decision.changes` は対象 ID ごとの**変更後の値**です。対象集合は Draft.scope と完全に一致させます。issues は禁止理由の辞書のリスト、reasons は承認が必要な理由の文字列リストです。choices は表示用の候補です。禁止理由があれば承認しても実行できません。

## アプリから呼び出す

次の例は [在庫デモ](inventory.md) の業務クラスを使用します。Python の作業ディレクトリに新しく専用の DB を用意してください。

```python
from kanmon.core import Engine
from kanmon.inventory import Inventory, transfer

engine = Engine("sample.sqlite", Inventory())
before = engine.inspect_agent()
draft = transfer("hub", "store", 12)
pending = engine.submit(before["revision"], draft)
assert pending["snapshot"] == {"hub": 40, "store": 3}
assert pending["plan"]["effect"] == {"hub": 28, "store": 15}
assert pending["plan"]["state"] == "review"
```

`transfer` を自分の関数に、`Inventory()` を自分の業務クラスに替えます。自然言語や LLM からの変換はここで行います。業務の信頼境界は evaluate に置きます。

### 操作と版の対応

| 呼び出し | 用途 |
| --- | --- |
| inspect_agent() | submit と同じ AgentView。公開用 snapshot と案の公開項目、revision、operation_id を返します。 |
| receipt(identifier) | 操作IDから結果を照合。未記録の場合は unknown。 |
| inspect() | snapshot、plan、log、token、revision を返す。ホスト用の内部表示です。 |
| propose(token, draft) | 担当者の提案を作成。作業中の案は上書きしません。 |
| submit(revision, draft) | エージェントから新規提案。revision は拒否を含む直近の記録番号です。 |
| revise(token, document) | 対象を固定して再検証。親の版番号を parent に記録します。 |
| answer(token, choice) | 質問に回答し、該当する文書を再検証。回答による確定はありません。 |
| restore(token) | 質問中に親案を現在の制約で再検証。条件が違うときは restore_draft が必要です。 |
| redelegate(token, draft) | 人が委任条件を更新します。対象は固定です。 |
| permit(token, choice) | blocked の保存済み候補を人が追加許可。業務側で許可内容と変更先を再検証します。 |
| reserve() | モデル呼出の前に操作 ID を確保するコンテキストマネージャー。中断時は receipt の pending を調べ、再送しません。 |
| commit(token, actor=...) | ready は planner、review は lead が確定します。agent は確定できません。 |
| dismiss(token) | 担当者が案を取り下げます。履歴は維持します。 |

質問を挟むには Draft.options に「選択肢 ID → 同じ対象の操作文書」を指定します。各候補の検査後、question で止まります。再探索する場合は answer の第3引数に再構築関数を渡せます。提示済みの文書との不一致を拒否します。提案構築関数は書き込みロック中に実行されるため、モデル呼び出しなどは事前に済ませてください。

### 変えてはいけない境界

- 完全な返却値はホスト内部用です。外部モデルにエンジンや操作トークンを渡さず、公開項目を明示した提案専用の窓口を作ります。[在庫 MCP](../src/kanmon/inventory/cli.py) が最小例です。
- 人が確認した版の token をそのまま渡します。競合時に最新 token を取り直して自動実行しないでください。token は本人確認の代わりにはなりません。
- [エンジン](../src/kanmon/core/engine.py) は メモリ上の SQLite コピーで試行して全体を照合します。snapshot と write に渡す Session は呼び出し中だけ有効です。execute と executemany の結果は読み取り済みの行で、カーソルや接続は渡しません。確定時には元データ・判定・試行値を再照合し、業務変更と履歴を一括で保存します。成否不明なら [操作IDで照合](rc1.md) します。
- 管理用の desk、journal、kanmon_domain、kanmon_access、kanmon_pending、settings は予約名です。業務用 DB は分けてください。対象は辞書のキー単位の追加・置換です。物理削除や複数 DB をまたぐ確定は扱いません。
- アダプターは信頼できる Python コードです。commit、別接続、ファイル操作、外部通知、実機制御は write に入れないでください。snapshot に含めなかった状態の変化は検出できません。大規模データでは全件の照合と履歴保存のコストを評価してください。

## 回帰テスト

[共通テスト](../tests/test_engine.py) の BOTH に業務クラスと承認が必要な Draft を追加します。業務単体では境界値、文書の改ざん、途中失敗、操作後の不変条件を確認します。[在庫のテスト](../tests/test_inventory.py) は入庫側を意図的に失敗させ、出庫が残らないことを確認します。

```sh
uv sync --frozen --extra mcp
uv run --offline --no-sync pytest -q
```

## 開発版からの移行

時間割固有の Python モジュールは `kanmon.timetable.*` に移動しました。例として `kanmon.desk.Desk` は `kanmon.timetable.desk.Desk` になります。時間割の CLI と MCP のツール名は維持しています。旧デモの DB は初回起動で識別子と現在の案の保存形式を更新します。旧版と同時に開かず、停止後にコピーで確認してください。発行識別子のない未確定案は閲覧・取り下げに限ります。委任を再確認して新しく提案してください。

## 操作文書に追加の制約を持たせる

[DelegatedDomain](../src/kanmon/core/contracts.py) は `validate_context(grant, changes)` を持つ業務向けです。JSON にできる委任条件をホストで作り `Draft.grant` に渡します。表示用の情報は `Draft.details` に入れます。検証が必要なアプリでは `Engine(path, adapter, require_context=True)` を使います。条件付きの Draft は検証関数がなくても通ることがないよう拒否されます。検証関数は書き込みをせず、違反時には Invalid を送出します。[動く例](../examples/bounded.py)

標準回答、独自ビルダー、文字列編集のどれでも初回の grant を保持します。互換性のため、初回に grant を省略すると最初の details が条件になります。新しい条件を与える場合は認証済みの担当者が `engine.redelegate(token, draft)` を呼び出します。Engine は業務固有の条件の意味を推測しません。アダプターには必須項目の検査と、変更後の全行に対する検証を実装してください。ホストとアダプターは信頼境界内に置きます。

任意の `publish(grant, decision)` は公開候補と公開可能な要約を返します。自由文や秘密情報を入れないでください。`verify_display(grant, details)` で表示用の写しと照合できます。新しい操作は [回帰例](../tests/test_rc3.py) のように再起動、回答後の再編集、上限外、権限不足を検証します。

推論の直前に `with operation(操作ID), engine.reserve():` を使い、ブロック内で提案または拒否を1回記録します。操作IDは小文字16進32文字。同じ DB の同一 ID に対する受付を永続化し、推論中に書き込みロックを持ちません。中断時は `receipt` が pending を返します。自動で解放・再送せず、履歴と外部処理の結果を照合してください。別 ID での同じ依頼や外部サービス側の重複は検出できません。

## 委任を必須にする業務

require_context は検証関数の存在を確認します。空の委任を拒否する責任はアダプターにあります。次の例では、在庫デモが許容する委任なしの直接提案も止めます。

```python
from kanmon.core import Invalid
from kanmon.inventory import Inventory

class DelegatedStock(Inventory):
    identity = "delegated-stock-v1"

    def validate_context(self, grant, changes):
        required = {"source", "target", "minimum", "maximum", "balance", "destination_balance"}
        if not grant or not required.issubset(grant):
            raise Invalid("委任条件が必要です。")
        super().validate_context(grant, changes)
```

ホストが型と値域を検査して grant を構築します。任意の validate_transition(base, scope, grant, changes) は同一トランザクションの状態と変更後の全行を比較します。初回、候補、編集、回答、確定で使われます。plan_transfer には inspect の snapshot をそのまま渡してください。辞書にコピーすると領域・版の情報を失います。残高の再検証は別途行われます。

外部向けの inspect_agent と submit は同じ変換を通ります。公開する現在値を public_snapshot(state)、提案を public_plan(plan) で定義します。省略すると現在値や提案の業務項目は空です。版番号・状態・操作 ID などの制御情報は残ります。従来のアダプターは必要な scope、document、effect、issues、choices、summary、reasons を明示してください。内部の完全な試行結果は維持します。変換関数と外部に返すエラー文はホストの責任です。[内部メモを除いた例](../examples/support.py) と [再読込・拒否のテスト](../tests/test_rc5.py) を参照してください。

保存後に公開用変換に失敗した submit は操作 ID 付きの Invalid を返します。再提出せず receipt(id) とホスト側の inspect() で確認してください。

prepare_edit は編集後の確認条件を再計算する任意の関数です。対象、文書、委任を変更できません。redelegate の対象変更は既定で拒否します。allow_reselection(previous, draft) を実装する場合、以前に許可した候補そのものか、固定条件・上限を保っているかを必ず照合します。時間割の再比較が実装例です。
