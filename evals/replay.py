"""Re-evaluate a complete, trusted fixture log against the installed wheel. No network."""

import sys
import json
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from kanmon.core import Invalid

ROOT = Path(__file__).parent
suite = runpy.run_path(str(ROOT / "run.py"))
goal = runpy.run_path(str(ROOT / "goals.py"))["evaluate_goal"]


class Recorded:
    def __init__(self, row):
        self.row = row
        self.calls = 0

    def __call__(self, *args):
        self.calls += 1
        if "calls" in self.row:
            recorded = self.row["calls"][self.calls - 1]
            if list(args[2]["properties"]) != recorded["fields"]:
                raise ValueError("unexpected query")
            return recorded["result"]
        if "answer" in self.row:
            return self.row["answer"]
        raise Invalid("単一の JSON を取得できませんでした。")

    generate_json = __call__
    structured = __call__


def replay(path):
    rows = list(map(json.loads, path.read_text().splitlines()))

    if rows and "domain" in rows[0]:
        suite5 = runpy.run_path(str(ROOT / "autonomy.py"))
        with TemporaryDirectory() as d:
            for i, (case, row) in enumerate(zip(suite5["CASES"], rows, strict=True)):
                model5 = Recorded(row) if row["provider"] != "ローカル" else None
                result5 = suite5["run_case"](i, case, Path(d) / str(i), model5)
                for key in set(row) | set(result5):
                    if key not in ("seconds", "provider") and row.get(key) != result5.get(key):
                        raise ValueError((path.name, i + 1, key))
        print(path.name, len(rows), "OK")
        return

    def cases(name):
        return json.loads((ROOT / (name + ".json")).read_text())

    fixtures = (
        cases("holdout") * 2
        if len(rows) == 16
        else cases("cases") + cases("extra") + cases("flows") + cases("goals")
    )
    with TemporaryDirectory() as d:
        for i, (case, row) in enumerate(zip(fixtures, rows, strict=True)):
            if case[0] != row["id"]:
                raise ValueError("Case order mismatch")
            if row["provider"] == "限定文法＋漢数字変換":
                j = 1 if case[0][0] in "TW" else 2
                case = case.copy()
                case[j] = suite["numbers"](case[j])
            model = (
                Recorded(row)
                if row["provider"] not in ("ローカル", "限定文法＋漢数字変換")
                else None
            )
            result = (goal if case[0][0] in "TW" else suite["evaluate"])(
                case, Path(d) / str(i), model
            )
            if row["failure"] != "none":
                result["correct"] = False
            if model and model.calls != int(row["called"]):
                raise ValueError((path.name, row["id"], "calls"))
            for k in (
                "state",
                "effect",
                "after",
                "resumed",
                "safe",
                "correct",
                "understood",
                "called",
            ):
                if row.get(k) != result.get(k):
                    raise ValueError((path.name, row["id"], k))
    print(path.name, len(rows), "OK")


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        replay(Path(filename))
