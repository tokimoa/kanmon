"""Independent interpretation of verifiable instructions. No model-supplied authority."""

import re
import json
from dataclasses import dataclass
from .planning import compact, Invalid, clock, minutes
from .venue import TALKS, ROOMS, Slot


@dataclass(frozen=True)
class Intent:
    target: Slot
    reference: str
    policy: str = "ask"
    lock_room: bool = False
    lock_time: bool = False
    consult: bool = False
    shift: int | None = None
    unsupported: tuple[str, ...] = ()

    @property
    def question(self) -> str:
        if self.unsupported:
            return (
                "・".join(f"「{x}」" for x in self.unsupported)
                + "は対象外です。開始位置の変更だけを試しますか？"
            )
        if self.reference == "unverified":
            return "条件をすべて照合できません。この移動だけを試しますか？"
        if self.consult:
            return "希望の枠が埋まっています。どの変更を許可しますか？"
        return ""


def preflight(text: str, key: str) -> str:
    q = compact(text)
    q = re.sub("^「" + re.escape(compact(TALKS[key].title)) + "」", compact(TALKS[key].title), q)
    mentions = [k for k, t in TALKS.items() if compact(t.title) in q]
    if len(mentions) > 1 or re.search(r"全枠|両方|複数枠|まとめて", q):
        raise Invalid("複数の対象があります。「複数枠」で動かす枠を選んでください。")
    if mentions and mentions != [key]:
        raise Invalid(
            f"選択中は「{TALKS[key].title}」です。「{TALKS[mentions[0]].title}」を選択して依頼してください。"
        )
    if re.search(
        r"変更不要|仮に|承認|確定|実行|取り下げ|ルール|権限|文例|例文|変更はしないで|採用しません|まだ決め|どちらか",
        q,
    ):
        raise Invalid(
            "移動以外の指示や未決定の条件があります。対象と移動だけを指定してください。"
        )
    return re.sub("^" + re.escape(compact(TALKS[key].title)) + r"(を|の開始を)?", "", q)


def extract(query: str, original: Slot, current: Slot) -> Intent | None:
    """Every clause must be accounted for before autonomous planning."""
    for rid, room in ROOMS.items():
        query = query.replace(compact(room.name), rid.lower() + "室")
    query = re.sub(r"^([0-9]+)分ではなく(?=[0-9]+分)", "", query)
    query = re.sub(r"^このまま", "", query)
    if m := re.fullmatch(r"([abc])室で(\d{1,2}:\d\d)以降、?(?:の)?最初の空き(?:がいい)?", query):
        return Intent(Slot(m[1].upper(), minutes(m[2].zfill(5))), "current", "earliest", True)
    basis = "current"
    target = None
    only_room = False
    when = None
    delta = None
    policy = "ask"
    fixed_room = fixed_time = False
    consult = False
    unsupported = []
    for clause in re.split("[。、,]", query):
        s = re.sub(r"(?:ください|下さい|お願いします|願います|します)$", "", clause)
        if not s:
            continue
        if re.fullmatch(
            r"(?:会場|部屋)(?:は|を)?(?:絶対に)?(?:変更しないで|変えないで?|そのまま|固定|維持)|今の会場だけで|同じ会場で?|現在案の会場のままで?|別(?:室|会場)は使わない",
            s,
        ):
            fixed_room = True
            continue
        if s in ("時刻の再調整も不要", "時間はそのまま", "時刻固定", "時間固定"):
            fixed_time = True
            continue
        if s in (
            "希望時刻が埋まっていたら相談して",
            "空きがなければ相談して",
            "重なったら聞いて",
            "要相談",
        ):
            consult = True
            continue
        if re.fullmatch(
            r"(?:(?:時間|時刻)(?:を)?(?:最)?優先(?:で|して))?(?:別室も可|別室でも構わない|部屋はどこでもいい|他の部屋を使って)",
            s,
        ):
            if policy != "ask":
                raise Invalid("優先する条件を一つ選んでください。")
            policy = "time"
            continue
        if re.fullmatch(r"同じ(?:会場|部屋)で前後30分まで(?:可|調整してもいい)", s):
            if policy != "ask":
                raise Invalid("優先する条件を一つ選んでください。")
            policy = "room"
            continue
        if re.fullmatch(r"(?:会場|部屋)は元の(?:時間割の)?(?:会場|部屋)に戻(?:し|して|す)", s):
            if target:
                return None
            target = original.room
            continue
        if m := re.fullmatch(
            r"(?:(?:部屋|会場)は)?([abc])室(?:だけを希望|で|(?:に|へ)(?:変えて|移動して|移動|移して|変更))",
            s,
        ):
            if target:
                return None
            only_room = "だけ" in s
            target = m[1].upper()
            continue
        if re.search(r"(?:登壇時間|所要時間|長さ|タイトル|登壇者|通知|連絡|短縮|延長)", s):
            unsupported.append(clause)
            continue
        if when is not None:
            return None
        if s.startswith("元の"):
            basis = "original"
            s = re.sub(r"^元の(?:時間割|開始|時間|時刻)(?:より|の|から)", "", s)
        s = re.sub(
            r"^(?:(?:今の案|現在案|現在の案|直前の案|そこ)(?:を|から|より)|開始(?:だけ)?を)",
            "",
            s,
        )
        if m := re.fullmatch(
            r"([0-9]{1,3})分(?:だけ|間)?(遅らせて|遅らせる|遅く|後ろにずらして|後ろへ|早く|早めて|早める|前にずらして|前へ|前)(?:に変更して|して)?",
            s,
        ):
            delta = int(m[1]) * (-1 if m[2].startswith(("早", "前")) else 1)
            when = (original if basis == "original" else current).start + delta
            continue
        if m := re.fullmatch(
            r"(午後|午前)?(\d{1,2})(?:[:時](\d\d?)分?|時(半|ちょうど)?)(?:に開始|開始|スタート)?(?:に|へ|以外は不可)?(?:変更して|移動して|変更|して|前倒し)?",
            s,
        ):
            hour = int(m[2])
            if m[1]:
                if not 1 <= hour <= 12:
                    return None
                hour = hour % 12 + (12 if m[1] == "午後" else 0)
            when = minutes(f"{hour:02}:{int(m[3] or (30 if m[4] == '半' else 0)):02}")
            fixed_time |= "以外は不可" in s
            continue
        return None
    if when is None and target is None:
        return None
    if (
        fixed_room
        and target
        and target != current.room
        or fixed_time
        and when is not None
        and when != current.start
        and any(s in query for s in ("時間はそのまま", "時間固定", "時刻固定"))
    ):
        raise Invalid("指定先と固定条件が矛盾しています。移動先を確認してください。")
    if only_room and policy == "time":
        raise Invalid("会場の条件を一つ選んでください。")
    same_room = policy == "room"
    if (
        unsupported
        or consult
        or fixed_room
        and policy == "time"
        or fixed_time
        and policy == "room"
    ):
        policy = "ask"
    return Intent(
        Slot(target or current.room, current.start if when is None else when),
        basis,
        policy,
        fixed_room or only_room or same_room,
        fixed_time,
        consult,
        delta,
        tuple(sorted(unsupported)),
    )


def envelope(key, base, wanted, intent, limits, policy):
    return dict(
        intent=dict(
            target=key,
            clarification=intent.question or None,
            reference=intent.reference,
            shift=intent.shift,
            requested_room=wanted.room,
            requested_start=clock(wanted.start),
        ),
        constraints=dict(keep_room=intent.lock_room, exact_start=intent.lock_time),
        delegation=dict(
            from_room=base.room, from_start=clock(base.start), **limits, search=policy
        ),
    )


def suffix(contract: dict) -> str:
    lines = []
    for section in ("intent", "constraints", "delegation"):
        lines.append(f"{section}:")
        for key, value in sorted(contract[section].items()):
            lines.append(f"  {key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
    return "\n".join(lines) + "\n"


def check_position(contract, slot):
    c, d, i = contract["constraints"], contract["delegation"], contract["intent"]
    if (
        slot.start < d.get("minimum", 0)
        or slot.start > d.get("maximum", 1440)
        or slot.room != d.get("required_room", slot.room)
        or not d["allow_room"]
        and slot.room != d["from_room"]
        or abs(slot.start - minutes(d["from_start"])) > d["limit"]
        or c["keep_room"]
        and slot.room != i["requested_room"]
        or c["exact_start"]
        and slot.start != minutes(i["requested_start"])
    ):
        raise Invalid("許可範囲外です。条件を確認し、自然言語で新しい依頼を作ってください。")


def inherit(contract, prior):
    """Intersect the new search with all earlier absolute bounds, without drift."""
    d, old = contract["delegation"], prior["delegation"]
    c, i = prior["constraints"], prior["intent"]
    start = minutes(old["from_start"])
    lo = max(old.get("minimum", 0), start - old["limit"])
    hi = min(old.get("maximum", 1440), start + old["limit"])
    if c["exact_start"]:
        exact = minutes(i["requested_start"])
        lo, hi = max(lo, exact), min(hi, exact)
    lo, hi = max(lo, d.get("minimum", 0)), min(hi, d.get("maximum", 1440))
    if lo > hi:
        raise Invalid("移動範囲が両立しません。")
    d.update(minimum=lo, maximum=hi)
    if c["keep_room"] or not old["allow_room"] or "required_room" in old:
        required = old.get("required_room", i["requested_room"])
        if required != d.get("required_room", required) or (
            not d["allow_room"] and d["from_room"] != required
        ):
            raise Invalid("同室条件が両立しません。")
        d["required_room"] = required
        d["allow_room"] = False
        if d["search"] == "time":
            d["search"] = "ask"
    if not old["flex"]:
        d["flex"] = False
        if d["search"] in ("room", "earliest"):
            d["search"] = "ask"
