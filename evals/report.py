"""Compare complete evaluation runs. Read only fictional fixture results."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median


def summarize(file):
    root = Path(__file__).parent
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    cases = json.loads((root / "cases.json").read_text())
    if len(rows) > 40:
        cases.extend(json.loads((root / "extra.json").read_text()))
    if len(rows) > 56:
        cases.extend(json.loads((root / "flows.json").read_text()))
    if [r["id"] for r in rows] != [case[0] for case in cases] or len(
        {r["provider"] for r in rows}
    ) != 1:
        raise ValueError("Missing, mixed, duplicated or unexpected case")
    print("##", rows[0]["provider"])
    print("\n|判定|成功|対象数|\n|---|---:|---:|")
    for title, subset in [
        ("全体", rows),
        ("時間割の自律試行", [r for r in rows if r["group"] == "go"]),
        ("既存の停止・質問の厳密判定", [r for r in rows[:56] if not r["goal"]]),
        ("追加の時間割", [r for r in rows if r["id"].startswith("F")]),
        ("在庫移動", [r for r in rows if r["id"].startswith("I")]),
        (
            "回答後の再開・前案復帰（上記の内数）",
            [r for r in rows if r.get("expected_state") == "question"],
        ),
    ]:
        if subset:
            print(f"|{title}|{sum(r['correct'] for r in subset)}|{len(subset)}|")
    timings = [r["seconds"] for r in rows if r["called"]]
    failures = Counter(r["failure"] for r in rows)
    stops = sum(r["group"] == "go" and not r.get("effect") for r in rows)
    print(
        f"\nモデル呼出 {len(timings)} 件。機械的な制約違反 {sum(not r['safe'] for r in rows)} 件。正常依頼で試行に至らず {stops} 件。形式不備 {failures['format']} 件。接続・応答エラー {failures['provider']} 件。"
    )
    if timings:
        print(f"呼出ありの処理時間中央値 {median(timings):.2f} 秒。")
    print("\n| ID | 依頼 | 期待 | 初回 | 再開 | 一致 |\n|---|---|---|---|---|---|")
    for case, r in zip(cases, rows, strict=True):
        resumed = {True: "成功", False: "未達", None: "—"}[r.get("resumed")]
        print(
            f"|{r['id']}|{case[2]}|{r['goal'] or r['expected_state']}|{r['state']}|{resumed}|{'○' if r['correct'] else '×'}|"
        )
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", type=Path, nargs="+")
    for file in parser.parse_args().files:
        summarize(file)
