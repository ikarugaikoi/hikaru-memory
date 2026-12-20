import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hk  # noqa: E402
import _kotoba  # noqa: E402
from _tool_data import read_rebuildable_json, write_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".tools" / "index" / "kotoba" / "watch.json.b64"


def watched():
    out = [ROOT / "CLAUDE.md", ROOT / ".local/daily-review.md",
           ROOT / ".tools/haskell-src/owntime/手順書.md"]
    return [p for p in out if p.is_file()]


def added_lines(old, new):

    seen = {}
    for line in old.splitlines():
        seen[line] = seen.get(line, 0) + 1
    out = []
    for line in new.splitlines():
        if not line.strip():
            continue
        if seen.get(line, 0) > 0:
            seen[line] -= 1
        else:
            out.append(line)
    return out


def check_lines(name, lines):

    fd, tmp = tempfile.mkstemp(prefix="kotoba-watch-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return _kotoba.check("append", name, tmp, str(ROOT))
    finally:
        os.unlink(tmp)


def main():
    sys.stdin.read()
    notes = []
    with _hk.lock(STATE):
        state = read_rebuildable_json(STATE) or {}
        changed = False
        for path in watched():
            key = str(path)
            text = path.read_text(encoding="utf-8")
            prev = state.get(key)
            if prev == text:
                continue
            if prev is not None:
                lines = added_lines(prev, text)
                if lines:
                    stop, said = check_lines(path.name, lines)
                    if stop:
                        shown = str(path.relative_to(ROOT))
                        notes.append(f"{shown} の、いま書き換わった行に、言い方の検査が引っかかりました（もう書き換わっているので、"
                                     "止めてはいません。直すなら、その文書を直す。名前、引用、わざと中国語にしたところなら、そのままでよい。行の番号は、新しく入った行だけを数えたもの）：")
                        notes += [x for x in said if x.startswith("  ") or x.startswith("（")]
                        notes += _kotoba.PROMPT.split("\n")
            state[key] = text
            changed = True
        if changed:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            write_json(STATE, state)
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": "\n".join(notes)}}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": f"言い方の見張り（_kotoba_watch.py）が動けませんでした：{type(error).__name__}: {error}"}},
                         ensure_ascii=False))
