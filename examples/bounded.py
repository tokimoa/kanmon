"""Run in a temporary directory. No model, network or commit."""

from pathlib import Path
from tempfile import TemporaryDirectory

from kanmon.core import DelegatedDomain, Engine, Invalid
from kanmon.inventory import Inventory, assist, transfer


def main() -> None:
    adapter: DelegatedDomain = Inventory()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "bins.db"
        engine = Engine(path, adapter, require_context=True)
        before = engine.inspect()
        waiting = assist(
            engine, before["token"], "倉庫から店舗へ12個", source="hub", target="store", maximum=5
        )
        plan = waiting["plan"]
        assert plan and plan["state"] == "question" and not plan["effect"]
        print("提案", plan["document"], plan["summary"])
        # Simulated planner response to the fixture, after reopening.
        engine = Engine(path, adapter, require_context=True)
        trial = engine.answer(waiting["token"], "accept")
        try:
            engine.revise(trial["token"], transfer("hub", "store", 6).document)
        except Invalid:
            print("6個への増量は拒否")
        else:
            raise AssertionError("grant lost")
        revised = engine.revise(trial["token"], transfer("hub", "store", 4).document)
        final = revised["plan"]
        assert final and final["effect"] == {"hub": 36, "store": 7}
        assert revised["snapshot"] == before["snapshot"]
        print("試行", final["effect"], "現在", revised["snapshot"])


if __name__ == "__main__":
    main()
