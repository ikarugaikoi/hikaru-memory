#!/usr/bin/env python3
"""直しの読み方の口（.tools/_misekechi.py と .tools/bin/hikaru-misekechi）の確かめ。作りものの夕顔と原文だけ。

  python3 checks/misekechi/run.py [.tools の場所]      （省けば、この .tools）

本物の記録には触らない（何も読まないし、何も書かない。核には、ここに書いてある作りものを管で渡すだけ）。
見ているのは：口の版、夕顔の形、鎖、手で探すときの注、自分から届けるときの確かめ（届ける／届けない理由／確かめる日付の順）、
核が途中で死んだときに立ち直ること、核が無いときに「直しが無い」ことにしないこと。
全部通れば「ok N」と出て 0 で終わる。通らなければ、そこで止まる。"""
import datetime
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import _misekechi as ms          # noqa: E402
import _taguri_revision as tr    # noqa: E402

REL = ".タイムマシン/2026-09-28.md.b64"
CHUNKS = ["# 2026-09-28（月）", "**ふ：**（10:00:00・a3f）\nあの本屋は水曜は開いている。",
          "**Claude：**（10:00:30・a3f）\nうん、水曜は開いているね。", "", "**ふ：**（10:05:00・a3f）\nべつの話。"]


def rev(key, kind="読み違い", prev="", trace="tm:2026-09-28｜10:00:30・a3f｜わたし「水曜は開いている」", scope="その本屋だけ",
        basis="ユーザーの言葉。「水曜は休みだよ」（2026-10-04 21:05:10・a3f）"):
    rows = [f"  - 〔直 {key}〕{kind}", "    - 前: 水曜は開いている。", "    - いま: " + ("木曜が休み。" if prev else "水曜は休み。")]
    if kind == "変わった":
        rows.append(f"    - いつから: {key[:10]}")
    if prev:
        rows.append(f"    - 前の直し: 〔直 {prev}〕")
    rows += ["    - なぜ: 聞き違えていた。", f"    - よりどころ: {basis}"]
    if scope:
        rows.append(f"    - 範囲: {scope}")
    if trace:
        rows += ["    - 残っているところ:", f"      - {trace}"]
    return "\n".join(rows)


def yuugao(*revs):
    return "# 夕顔\n\n## 場所\n\n### 本屋\n- 説明: 本屋は木曜が休み。\n" + ("- みせけち:\n" + "\n".join(revs) + "\n" if revs else "") + "- 日付: 2026-10-05\n"


FIRST = rev("2026-10-04a")
LATER = rev("2026-10-05a", "変わった", "2026-10-04a", trace="", scope="木曜のことだけ", basis="一緒に決めた。（2026-10-05）")
done = 0


def check(what, condition, shown=""):
    global done
    if not condition:
        sys.exit(f"NG: {what}\n{shown}")
    done += 1


def deliver(text, i=2, thing="本屋", safe=lambda day: True):
    """(届けた注と番号) か、届けないわけ。外した日の確かめは、ここでは safe が代わりにする。"""
    try:
        ix = tr.index(text)
        groups, settle = ms.verdict(ix, "tm:2026-09-28", CHUNKS, i, [thing])
        for days in groups:
            if not all(safe(day) for day in days):
                return "private_revision"
        return settle()
    except tr.Withhold as stop:
        return stop.args[0]
    except ms.Refused as stop:
        return stop.args[0]


check("核の程序がある", ms.CORE.is_file(), ms.CORE)
ix = ms.parse(yuugao(FIRST, LATER))
check("夕顔の形", [e["name"] for e in ix["entries"]] == ["本屋"] and [r["id"] for r in ix["revs"]] == ["2026-10-04a", "2026-10-05a"]
      and ix["revs"][0]["ent"] is ix["entries"][0] and ix["entries"][0]["revs"][1] is ix["revs"][1] and not ix["probs"], ix)
check("欄と手がかり", ix["revs"][0]["f"]["範囲"] == "その本屋だけ" and ix["revs"][0]["traces"][0] ==
      {"name": "tm:2026-09-28", "place": "10:00:30・a3f", "who": "わたし", "clue": "水曜は開いている", "line": 14}, ix["revs"][0])
check("鎖：いちばん新しい直し", ms.tip(ix, ix["revs"][0]) is ix["revs"][1] and ms.chain(ix, ix["revs"][1]) == ix["revs"]
      and ix["next"]["2026-10-04a"] is ix["revs"][1] and ix["by_id"]["2026-10-05a"] is ix["revs"][1])
notes = ms.chunk_notes(ix, "tm:2026-09-28", CHUNKS)
check("手で探すときの注", list(notes) == [2] and notes[2] == [
    "⤷ 「水曜は開いている」：この受け取り方は、のちに直した（そのあと、2026-10-05 から変わった）〔直 2026-10-05a〕→ 夕顔「本屋」。いま：木曜が休み。"], notes)
check("注：いまを添えない", "いま：" not in ms.chunk_notes(ix, "tm:2026-09-28", CHUNKS, with_now=False)[2][0])
check("直しのない夕顔", ms.chunk_notes(ms.parse(yuugao()), "tm:2026-09-28", CHUNKS) == {} and deliver(yuugao()) == ("", ()))
got = deliver(yuugao(FIRST, LATER))
check("届ける：新しいほうの番号と、その範囲", got == (notes[2][0] + "\n〔直 2026-10-05a〕の範囲：木曜のことだけ", ("2026-10-05a",)), got)
check("ほかの発話には添えない", deliver(yuugao(FIRST, LATER), i=4) == ("", ()))
seen = []
deliver(yuugao(FIRST, LATER), safe=lambda day: seen.append(day) or True)
check("確かめる日付：鎖の古いほうから、番号の日、よりどころの日", seen == ["2026-10-04", "2026-10-05"], seen)
check("外した日にかかる", deliver(yuugao(FIRST, LATER), safe=lambda day: day != "2026-10-05") == "private_revision")
check("同じ手がかりが二か所", deliver(yuugao(rev("2026-10-04a", trace="tm:2026-09-28「水曜は開いている」"))) == "unresolved_trace")
check("よりどころの発話がない", deliver(yuugao(rev("2026-10-04a", trace=""))) == "unresolved_trace")
check("読み違いに範囲がない", deliver(yuugao(rev("2026-10-04a", scope=""))) == "unresolved_trace")
check("枝分かれ", deliver(yuugao(FIRST, LATER, rev("2026-10-06a", "変わった", "2026-10-04a", trace=""))) == "ambiguous_revision")
check("長すぎる注", deliver(yuugao(rev("2026-10-04a", scope="範" * 300))) == "revision_too_long")
check("形の読めない直し", deliver(yuugao(FIRST, "  - 〔直 こわれた〕読み違い")) == "invalid_revision")
try:
    tr.correction(tr.index(yuugao(FIRST)), {"file": ".ストロボメモリー.md.b64", "i": 2}, {".ストロボメモリー.md.b64": CHUNKS}, "本屋", ())
    check("原文でない記録からは、届けない", False)
except tr.Withhold as stop:
    check("原文でない記録からは、届けない", stop.args[0] == "unsupported_source", stop.args)
try:
    tr.correction(tr.index(yuugao(FIRST)), {"file": REL, "i": 2, "things": [[]]}, {REL: CHUNKS}, "本屋", ())
    check("壊れた目録の行は、「直しは無い」にならない", False)
except TypeError:
    check("壊れた目録の行は、「直しは無い」にならない", True)
try:
    ms.chunk_notes(ms.parse(yuugao(FIRST.replace("読み違い", "変わった").replace("    - なぜ", "    - いつから: 9999-12\n    - なぜ"))), "tm:2026-09-28", CHUNKS)
    check("暦の外の「いつから」は、前と同じ例外", False)
except ValueError as stop:
    check("暦の外の「いつから」は、前と同じ例外", str(stop) == "year 10000 is out of range", stop)
# 日付として読めないもの：外した日かどうかを確かめられないので、止まらずに、届けない
LATER_RANGE = [(datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone(datetime.timedelta(hours=9))), None)]
WIDE = str.maketrans("0123456789", "０１２３４５６７８９")


def judged(text, ranges):
    try:
        return tr.correction(tr.index(text), {"file": REL, "i": 2}, {REL: CHUNKS}, "本屋", ranges)
    except tr.Withhold as stop:
        return stop.args[0]


for what, text in (("全角の数字の番号", yuugao(rev("2026-10-04a".translate(WIDE)))), ("無い日の番号", yuugao(rev("2026-13-45a"))),
                   ("無い日のよりどころ", yuugao(rev("2026-10-04a", basis="一緒に決めた。（2026-02-30）"))),
                   ("暦のいちばん終わりの日の番号", yuugao(rev("9999-12-31a"))),
                   ("暦のいちばん終わりの日のよりどころ", yuugao(rev("2026-10-04a", basis="一緒に決めた。（9999-12-31）")))):
    check(f"{what}：外した範囲があれば、届けない", judged(text, LATER_RANGE) == "invalid_revision", judged(text, LATER_RANGE))
    check(f"{what}：外した範囲が無ければ、これまでどおり", isinstance(judged(text, ()), tuple) and judged(text, ())[0], judged(text, ()))
check("読める日付：外した範囲の外なら届ける", judged(yuugao(FIRST, LATER), LATER_RANGE) == got)
far = yuugao(FIRST.replace("読み違い", "変わった").replace("    - なぜ", "    - いつから: 9999-12\n    - なぜ"))
check("暦の外の「いつから」：自分からは届けない", judged(far, ()) == "invalid_revision", judged(far, ()))
# 核が途中で死んでも、次の頼みで立ち直る。死んだままの核は残さない
jx = tr.index(yuugao(FIRST, LATER))
pid = ms._core.proc.pid
os.kill(pid, signal.SIGKILL)
time.sleep(0.05)
groups, settle = ms.verdict(jx, "tm:2026-09-28", CHUNKS, 2, ["本屋"])
check("核が死んだあとも、同じ答え", settle() == got and ms._core.proc.pid != pid)
# 核が無いときは、止まる（直しが無いことにしない）
real, ms.CORE = ms.CORE, ms.CORE.with_name("hikaru-misekechi.nai")
ms._core.close()
try:
    ms.parse(yuugao(FIRST))
    check("核が無ければ止まる", False)
except ms.Unavailable as stop:
    check("核が無ければ止まる", stop.args[0] == "core_missing", stop.args)
ms.CORE = real
check("戻せば読める", deliver(yuugao(FIRST, LATER)) == got)
ms._core.close()
left = subprocess.run(["/usr/bin/pgrep", "-P", str(os.getpid()), "-f", "bin/hikaru-misekechi"], capture_output=True, text=True).stdout.split()
check("終わったら、核を残さない", left == [], left)
print("ok", done)
