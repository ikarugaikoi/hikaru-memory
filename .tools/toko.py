"""Reduce minute summaries to a short-lived estimate. No sensor history is written."""
import json
import math
import sys
import time
from datetime import datetime
from _hk import JST
from _tool_data import LOCATION_STATE
from devices import settings, store

STATE = LOCATION_STATE / "toko.json"
FULL, SETTLE_S, FRESH_S = 300, 20, 300
ONSET_WIN, ONSET_NEED = 10, 9
ONSET_WIN_NOANCHOR, ONSET_NEED_NOANCHOR = 30, 28
UP_MIN, STILL_WIN, STILL_NEED = 20, 10, 7


def in_bed(m):
    return m["ft"] >= 0.3 and 0 < m["rb"] <= 12


def moving(m):
    return m["om"] >= 6.5 or m["p90"] >= 11


def still_bed(m):
    return in_bed(m) and not moving(m)


def dense(minutes):


    if not minutes:
        return []
    got = {m["t"]: m for m in minutes if m["n"] >= FULL}
    ts = [m["t"] for m in minutes]
    return [got.get(t) or {"t": t, "gap": True, "n": 0, "ft": 0.0, "rb": 0, "om": 0.0, "p90": 0}
            for t in range(min(ts), max(ts) + 60, 60)]


def now_state(full, now, neru):
    tail = full[-3:]
    if len(tail) < 3 or now - full[-1]["t"] > 240 or any(m.get("gap") for m in tail):
        return None
    if all(in_bed(m) for m in tail):
        state = "bed"
    elif not any(in_bed(m) for m in tail) and all(m["ft"] >= 0.3 or m["om"] < 2 for m in tail):
        state = "away"
    else:
        return None
    out = {"state": state}
    if state == "bed":
        start = len(full) - 1
        while start > 0 and in_bed(full[start - 1]):
            start -= 1
        out["since"] = full[start]["t"]
        out["since_cut"] = start == 0
    onset, cut = sleep_onset(full, neru)
    if state == "bed" and onset is not None and sum(still_bed(m) for m in full[-STILL_WIN:]) >= STILL_NEED:
        out["state"], out["onset"], out["onset_cut"] = "asleep", onset, cut
    return out


def sleep_onset(full, neru):



    if neru is not None:
        cand, win, need = [m for m in full if m["t"] + 60 > neru], ONSET_WIN, ONSET_NEED
    else:
        cand, win, need = full, ONSET_WIN_NOANCHOR, ONSET_NEED_NOANCHOR
    i = 0
    while True:
        k = next((k for k in range(i, len(cand) - win + 1) if sum(still_bed(m) for m in cand[k:k + win]) >= need), None)
        if k is None:
            return None, False
        run, woke = 0, None
        for j in range(k + 1, len(cand)):
            m = cand[j]
            run = 0 if m.get("gap") or in_bed(m) else run + 1
            if run >= UP_MIN:
                woke = j
                break
        if woke is None:
            first = next(m for m in cand[k:k + win] if still_bed(m))
            return first["t"], neru is None and first["t"] == full[0]["t"]
        i = woke + 1


def hhmm(epoch):
    return datetime.fromtimestamp(epoch, JST).strftime("%H:%M")


def phrase():
    try:
        d = json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return None
    if not 0 <= time.time() - d.get("updated", 0) <= FRESH_S:
        return None
    s = d.get("state")
    if s == "away":
        return "ベッドにはいない"
    if s == "bed":
        return "ベッドにいる" + ("" if d.get("since_cut") else f"（{hhmm(d['since'])} から）")
    if s == "asleep":
        return "たぶん眠っている" + ("" if d.get("onset_cut") else f"（{hhmm(d['onset'])} ごろから）")
    return None


def estimate(rows, now, bedtime=None):
    if not isinstance(rows, list) or len(rows) > 960:
        raise ValueError("expected up to 960 minutes")
    minutes = []
    last = -1
    for row in rows:
        m = {k: row[k] for k in ("t", "n", "ft", "rb", "om", "p90")}
        if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in m.values()):
            raise ValueError("invalid sample")
        t = m["t"]
        if (type(t) != int or type(m["n"]) != int or t % 60 or t <= last or
                t > now or t < now - 16 * 3600 or m["ft"] > 1):
            raise ValueError("invalid range or minute ordering")
        last = t
        if t + 60 + SETTLE_S <= now:
            minutes.append(m)
    if bedtime is not None and (type(bedtime) != int or not now-16*3600 <= bedtime <= now):
        raise ValueError("invalid bedtime")
    return now_state(dense(minutes), now, bedtime) or {"state": None}


def main():
    if not settings().get("enabled"):
        raise SystemExit("Devices disabled")
    if sys.argv[1:] == ["--update"]:
        now = int(time.time())
        try:
            doc = json.loads(sys.stdin.buffer.read(512001))
            verdict = estimate(doc["minutes"], now, doc.get("bedtime"))
        except (ValueError, TypeError, OverflowError, KeyError):
            store(STATE, {"state": None, "updated": now})
            raise SystemExit("Invalid sensor batch") from None
        store(STATE, {**verdict, "updated": now})
    elif sys.argv[1:]:
        raise SystemExit("Usage: toko [--update]")
    print(phrase() or "")


if __name__ == "__main__":
    main()
