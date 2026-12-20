#!/usr/bin/env python3


import json
import sys
from datetime import datetime, timedelta
from _tool_data import LOCATION_CONFIG, LOCATION_STATE, read_json, run_cli

STATE_FILE = LOCATION_STATE / "doko.json"
PLACES_FILE = LOCATION_CONFIG / "doko_places.json"
STALE = timedelta(hours=24)


SETTLE = timedelta(minutes=5)


def load(path):
    try:
        value = read_json(path)
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def parse(stamp):
    if stamp is None:
        return None
    return datetime.fromisoformat(stamp)


def clock(moment, today):
    if moment is None:
        return "?"
    local = moment.astimezone()
    text = local.strftime("%H:%M")
    return text if local.date() == today else f"{local.month}/{local.day} {text}"


def entry(wifi, places):

    value = places.get(wifi)
    if isinstance(value, dict):
        label = value.get("name") or "登録した場所"
        return value.get("here") or f"{label}に着いた", value.get("away") or f"{label}を離れた"
    if isinstance(value, str) and value:
        return f"{value}に着いた", f"{value}を離れた"
    return "Wi-Fi につながった", "Wi-Fi が切れた"


def elapsed(moment, current):



    if moment is None:
        return "?"
    minutes = max(0, int((current - moment).total_seconds() // 60))
    if minutes < 1:
        return "1分たらず"
    if minutes < 60:
        return f"{minutes}分"
    hours, rest = divmod(minutes, 60)
    return f"{hours}時間{rest}分" if rest else f"{hours}時間"


def phrase(template, moment, today, current):


    since, ago = clock(moment, today), elapsed(moment, current)
    if "{t}" in template or "{ago}" in template:
        return template.replace("{t}", since).replace("{ago}", ago)
    return f"{template}（{since}。それから{ago}）"


def sentence():
    state = load(STATE_FILE)
    updated = parse(state.get("updated"))
    if updated is None:
        return None
    current = datetime.now().astimezone()
    if current - updated > STALE:
        return None
    places = load(PLACES_FILE)
    here = state.get("now") if isinstance(state.get("now"), dict) else {}
    before = state.get("before") if isinstance(state.get("before"), dict) else {}
    today = current.date()
    since = parse(here.get("since"))


    area = state.get("area") if isinstance(state.get("area"), dict) else {}
    left = state.get("left") if isinstance(state.get("left"), dict) else {}
    gone_at = parse(left.get("at")) if left.get("name") else None
    if not area.get("name") and gone_at is not None and not left.get("certain") and current - gone_at < SETTLE:
        area = {"name": left["name"], "since": left.get("since")}
    held = state.get("held") if isinstance(state.get("held"), dict) else {}
    if here.get("wifi") and held.get("wifi") == here.get("wifi"):

        value = places.get(here["wifi"])
        cut = value.get("cut") if isinstance(value, dict) and value.get("cut") else "Wi-Fi が切れた（まだ近くにいる）"
        text = "ユーザーは " + phrase(cut, parse(held.get("at")), today, current)
    elif here.get("wifi"):
        text = "ユーザーは " + phrase(entry(here["wifi"], places)[0], since, today, current)
    elif area.get("name"):

        moments = [m for m in (parse(area.get("since")), parse(here.get("since"))) if m is not None]
        text = "ユーザーは " + phrase(entry(area["name"], places)[0], max(moments) if moments else None, today, current)
    else:
        gone_wifi = parse(before.get("until")) if before.get("wifi") else None
        gone_area = parse(left.get("at")) if left.get("name") else None
        if gone_area is not None and (gone_wifi is None or gone_area >= gone_wifi):
            text = "ユーザーは " + phrase(entry(left["name"], places)[1], gone_area, today, current)
        elif before.get("wifi"):
            text = "ユーザーは " + phrase(entry(before["wifi"], places)[1], since, today, current)
        else:
            return None
    return text


TAIL = "（現在地は端末の信号からの推定。必要なときだけ参照する）"
BED_TAIL = "（直近のセンサー情報による推定。必要なときだけ参照する）"

TIME_CHECK = "たった時間（さっき、何分前、一時間ぶり など）を言うときは、冗談や言い回しの中でも、言う前に、そのことの時刻を見て引き算する（言うのは、ふつうはおおよそでいい）。"


def hook_line(data=None, now=None):


    from _turn_clock import TOKYO, line
    now = now or datetime.now(TOKYO)
    when = line(data if isinstance(data, dict) else {}, now)
    from devices import settings
    enabled = settings().get("enabled")
    where = sentence() if enabled else None
    try:
        from toko import phrase as toko_phrase
        bed = toko_phrase() if enabled else None
    except Exception:
        bed = None
    return (when + (f"。{where}{TAIL}" if where else "")
            + (f"。{bed}{BED_TAIL}" if bed else "") + TIME_CHECK)


def main():
    if "--hook" in sys.argv[1:]:
        try:
            data = json.load(sys.stdin)
        except ValueError:
            data = {}
        print(json.dumps({"suppressOutput": True, "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": hook_line(data)}}, ensure_ascii=False))
        return
    text = sentence()
    if text:
        print(text + TAIL)


if __name__ == "__main__":
    if "--hook" in sys.argv[1:]:
        try:
            main()
        except Exception:
            pass
    else:
        run_cli(main)
