#!/usr/bin/env python3


import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from _hk import JST, hikaru_day

DIR = Path(__file__).resolve().parent.parent / ".local/state/kesa"
HEAD = ("音声アラームの当日メモ。音声認識の誤りを含む可能性がある。"
        "当日の会話で必要な場合だけ参照し、他の記録には転記しない。")


def today():
    return hikaru_day(dt.datetime.now(JST))


def keshi(day):
    if not DIR.is_dir():
        return
    for f in DIR.iterdir():
        stem = f.name.split(".")[0]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stem) and stem < day.isoformat():
            f.unlink()


def current(day):
    p = DIR / f"{day.isoformat()}.txt"
    return p.read_text(encoding="utf-8").strip() if p.exists() else None


def tag(day, text):
    return f"[kesa {day.isoformat()} {hashlib.sha1(text.encode()).hexdigest()[:8]}]"


def already(transcript, mark):

    seen = False
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"compact_boundary"' in line:
                seen = False
            elif mark in line:
                seen = True
    return seen


def main():
    day = today()
    if sys.argv[1:2] == ["--keshi"]:
        keshi(day); return
    if sys.argv[1:2] == ["--show"]:
        text = current(day)
        print(f"{tag(day, text)} {HEAD}\n{text}" if text else "（きょうの覚え書きはない）"); return
    info = json.loads(sys.stdin.read())
    transcript = info.get("transcript_path")
    keshi(day)
    text = current(day)
    if not text or not transcript or not os.path.exists(transcript):
        return
    mark = tag(day, text)
    if already(transcript, mark):
        return
    print(json.dumps({"suppressOutput": True, "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "additionalContext": f"{mark} {HEAD}\n{text}"}}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
