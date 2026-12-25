"""One afternoon at Kite Summit. Times are minutes since midnight, JST."""

from dataclasses import dataclass

OPEN, CLOSE, STEP = 780, 1080, 15


@dataclass(frozen=True)
class Room:
    name: str
    seats: int
    stream: bool


@dataclass(frozen=True)
class Talk:
    title: str
    speaker: str
    duration: int
    audience: int
    announced: bool = True
    stream: bool = False


@dataclass(frozen=True)
class Slot:
    room: str
    start: int


ROOMS = {
    "A": Room("Hall A", 240, True),
    "B": Room("Studio B", 120, True),
    "C": Room("Lab C", 48, False),
}
TALKS = {
    "sky": Talk("オープニング・キーノート", "星野 澪", 75, 188, stream=True),
    "edge": Talk("エッジで動かす AI", "川瀬 晃", 60, 135),
    "night": Talk("開発者のための未来図", "南 杏奈", 60, 166),
    "grid": Talk("余白の設計", "白井 凛", 60, 76),
    "orbit": Talk("デザインシステム", "青木 蓮", 60, 93, stream=True),
    "ink": Talk("文字とインターフェース", "森 咲", 60, 65),
    "wave": Talk("音をかたちにする", "永井 薫", 60, 54, False),
    "lens": Talk("小さなデータ可視化", "岡 蒼", 60, 24, False),
    "tool": Talk("プロトタイプ実践", "星野 澪", 75, 36, False),
    "map": Talk("街を歩く地図アプリ", "青木 蓮", 60, 30),
}
INITIAL = {
    "sky": Slot("A", 780),
    "edge": Slot("A", 945),
    "night": Slot("A", 1020),
    "grid": Slot("B", 780),
    "orbit": Slot("B", 855),
    "ink": Slot("B", 930),
    "wave": Slot("B", 1005),
    "lens": Slot("C", 810),
    "tool": Slot("C", 900),
    "map": Slot("C", 990),
}
# Earliest arrival, latest departure.
AVAILABILITY = {"青木 蓮": (825, 1065), "星野 澪": (780, 990), "森 咲": (915, 1020)}
