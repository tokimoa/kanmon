"""Inspect JSONL from run.py. Incomplete runs and unexpected rows are errors."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median


def summarize(file):
    root = Path(__file__).parent
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    cases = json.loads((root / "cases.json").read_text())
    if len(rows) > len(cases):
        cases.extend(json.loads((root / "extra.json").read_text()))
    if [r["id"] for r in rows] != [case[0] for case in cases]:
        raise ValueError("Missing, duplicated or unexpected case")
    print("##", rows[0]["provider"])
    print()
    for subset in [rows[:40], rows[40:]]:
        if not subset:
            continue
        print("|問題|期待どおり|対象数|")
        print("|---|---:|---:|")
        for goal, title in [(True, "試行"), (False, "停止")]:
            part = [r for r in subset if bool(r["goal"]) == goal]
            print(f"|{title}|{sum(r['correct'] for r in part)}|{len(part)}|")
        print()
    timings = [r["seconds"] for r in rows if r["called"]]
    print(f"モデル呼出 {len(timings)} 件。制約違反 {sum(not r['safe'] for r in rows)} 件。")
    if timings:
        print(f"呼出ありの処理時間中央値 {median(timings):.2f} 秒。")
    print(" / ".join(f"{k} {n}" for k, n in Counter(r["state"] for r in rows).items()))
    print()
    print("| ID | 依頼 | 期待 | 判定 | 実際の試行 | 一致 |")
    print("|---|---|---|---|---|---|")
    for case, r in zip(cases, rows):
        dest = r.get("effect", {}).get(case[7])
        result = dest["room"] + str(dest["start"]) if dest else "—"
        print(
            f"|{r['id']}|{case[2]}|{r['goal'] or '停止'}|{r['state']}|{result}|{'○' if r['correct'] else '×'}|"
        )
    print()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("files", type=Path, nargs="+")
    for file in p.parse_args().files:
        summarize(file)
