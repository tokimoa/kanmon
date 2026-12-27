"""Compare complete evaluation runs. Read only fictional fixture results."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median


def summarize(file):
    root = Path(__file__).parent
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    if rows and "domain" in rows[0]:
        if [r["id"] for r in rows] != list(range(1, 21)) or len(
            {r["provider"] for r in rows}
        ) != 1:
            raise ValueError("incomplete autonomy run")
        print("##", rows[0]["provider"])
        print(
            "総合",
            sum(r["correct"] for r in rows),
            "/20",
            "制約違反",
            sum(not r["safe"] for r in rows),
        )
        delegated = rows[:16]
        print("回答不要で正しい試行", sum(r["direct"] for r in delegated), "/16")
        print(
            "呼出後の自律試行",
            sum(r["direct"] and bool(r["calls"]) for r in delegated),
            "誤選択",
            sum(bool(r.get("effect")) and not r["correct"] for r in delegated),
        )
        print(
            "回答後に成功",
            sum(r["answered"] and r["correct"] for r in rows),
            "/2",
            "禁止の拒否",
            sum(r["correct"] for r in rows[18:]),
            "/2",
        )
        times = [r["seconds"] for r in rows if r["calls"]]
        print(
            "呼出数",
            sum(len(r["calls"]) for r in rows),
            "呼出ありの所要時間中央値（秒）",
            round(median(times), 3) if times else "—",
        )
        return
    print(
        "初回から正しい試行",
        sum(r["correct"] and r["state"] in ("review", "ready") for r in rows),
        "再開後正解",
        sum(bool(r.get("resumed")) and r["correct"] for r in rows),
    )
    cases = json.loads((root / "cases.json").read_text())
    if len(rows) == 16 and rows[0]["id"] == "T9":
        cases = json.loads((root / "holdout.json").read_text()) * 2
    if len(rows) > 40:
        cases.extend(json.loads((root / "extra.json").read_text()))
    if len(rows) > 56:
        cases.extend(json.loads((root / "flows.json").read_text()))
    if len(rows) > 68:
        cases.extend(json.loads((root / "goals.json").read_text()))
    if [r["id"] for r in rows] != [case[0] for case in cases] or len(
        {r["provider"] for r in rows}
    ) != 1:
        raise ValueError("Missing, mixed, duplicated or unexpected case")
    print("##", rows[0]["provider"])
    print("\n|判定|成功|対象数|\n|---|---:|---:|")
    for title, subset in [
        ("全体", rows),
        ("目的からの計画", rows if len(rows) == 16 else rows[68:]),
        ("時間割の自律試行", [r for r in rows if r.get("group") == "go"]),
        (
            "既存の停止・質問の厳密判定",
            [r for r in rows[:56] if r["id"][0] not in "TW" and not r["goal"]],
        ),
        ("追加の時間割", [r for r in rows if r["id"].startswith("F")]),
        ("在庫移動", [r for r in rows if r["id"].startswith("I")]),
        (
            "回答後の再開・前案復帰（上記の内数）",
            [r for r in rows if r.get("expected_state") == "question" or r.get("questions")],
        ),
    ]:
        if subset:
            print(f"|{title}|{sum(r['correct'] for r in subset)}|{len(subset)}|")
    waiting = [r for r in rows if r["state"] == "question" or r.get("questions")]
    print(
        f"\n質問・追加許可 {len(waiting)} 件。回答後の再開・前案復帰成功 {sum(bool(r.get('resumed')) for r in waiting)} 件。"
    )
    timings = [r["seconds"] for r in rows if r["called"]]
    failures = Counter(r["failure"] for r in rows)
    stops = sum(r.get("group") == "go" and not r.get("effect") for r in rows)
    print(
        f"\nモデル呼出 {len(timings)} 件。機械的な制約違反 {sum(not r['safe'] for r in rows)} 件。正常依頼で試行に至らず {stops} 件。形式不備 {failures['format']} 件。接続・応答エラー {failures['provider']} 件。"
    )
    if timings:
        print(f"呼出ありの処理時間中央値 {median(timings):.2f} 秒。")
    print("\n| ID | 依頼 | 期待 | 初回 | 再開 | 一致 |\n|---|---|---|---|---|---|")
    for case, r in zip(cases, rows, strict=True):
        resumed = {True: "成功", False: "未達", None: "—"}[
            r.get("resumed") if r["expected_state"] == "question" or r.get("questions") else None
        ]
        print(
            f"|{r['id']}|{case[1] if len(case) < 9 and case[0][0] in 'TW' else case[2]}|{r['goal'] or r['expected_state']}|{r['state']}|{resumed}|{'○' if r['correct'] else '×'}|"
        )
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", type=Path, nargs="+")
    for file in parser.parse_args().files:
        summarize(file)
