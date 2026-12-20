"""Print synthetic minute summaries or show the argv passed to a demo adapter."""
import json
import sys
import time


def minutes(state, now):
    count = 35 if state == "asleep" else 3
    return [{"t": now//60*60-i*60, "n": 300, "ft": 0 if state == "away" else 0.6,
             "rb": 4 if state != "away" else 0, "om": 1, "p90": 1}
            for i in range(count+1, 1, -1)]


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 1 and args[0] in ("away", "bed", "asleep"):
        print(json.dumps({"minutes": minutes(args[0], int(time.time()))}))
    elif args and args[0] in ("akari", "nemonogatari", "mezamashi"):
        print(json.dumps({"demo": args[0], "arguments": args[1:]}))
    else:
        sys.exit("Choose bed, away, asleep or an adapter name")
