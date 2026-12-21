#!/usr/bin/env python3
"""ストロボメモリーの見出しが、読めない日（暦にない日、暦の両端の年）だったときの確かめ。作りものの文だけ。

  python3 checks/strobe-day/run.py [.tools の場所]      （省けば、この .tools）

本物の記録には触らない（読む関数は、ここに書いてある作りものを返すものに差し替える。何も書かない）。
見ているのは：目録（_koyori）、出どころの索引（_dedokoro）、手で探すとき（omoide）、見張りの印（_tomonari_koe）、ことづて（kotozute）が、
そういう見出しで止まらないこと、その下を次の日の読める見出しまで出さないこと、前の見出しの日のものにしないこと、
日の読める見出し（全角の数字も）はこれまでどおりなこと、同じ文が二か所にあっても、その行のある断片を目録に入れること。
全部通れば「ok N」と出て 0 で終わる。通らなければ、そこで止まる。"""
import random
import sys
from datetime import date, datetime
from pathlib import Path

TOOLS = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
import _dedokoro as index         # noqa: E402
import _hk                        # noqa: E402
import _koyori as k               # noqa: E402
from _koyori_types import KeepReport  # noqa: E402
import _tomonari_koe as voice     # noqa: E402
import kotozute                   # noqa: E402
import omoide                     # noqa: E402

FIRST, UNDER, MEMO, WIDE, TIGHT = ("はじめの日に交わした約束", "読めない日に交わした約束", "見出しをはさんだ約束",
                                   "全角の日に交わした約束", "空行なしで並んだ約束")


def strobe(heading, tight=False):
    gap = "" if tight else "\n"
    return ("# ストロボメモリー\n\n前書き。\n\n# このごろ\n\n"
            f"## 2026年10月1日\n{gap}- はじめの日。「{FIRST}」（ねゆき）\n{gap}"
            f"{heading}\n{gap}- その下の一行。\n- その下の約束。「{UNDER}」（ねゆき）\n\n"
            f"## 覚え\n\n- 見出しをはさんだ一行。「{MEMO}」（いけび）\n\n"
            f"## ２０２６年１０月３日\n\n- 全角の日。「{WIDE}」（ねゆき）\n")


done = 0


def check(what, condition, shown=""):
    global done
    if not condition:
        sys.exit(f"NG: {what}\n{shown}")
    done += 1


def reading(text):
    k.read_protected_text = voice.read_protected_text = lambda path: text


def keeps():
    return [(day, quotes[0]) for day, _, quotes, _ in k.read_keep_inputs(k.STROBE)]


def rows(text):
    return [(r["day"], r["unreadable"]) for r in index.parse_strobe(text)]


def shown(text, ranges=()):
    """手で探すときに出る断片に入っている、目印の言葉。"""
    cs = omoide.chunks(text)
    hidden = omoide.hidden_chunks([(k.STROBE.name, 0, cs)], ranges).get(k.STROBE.name, ())
    return [w for w in (FIRST, UNDER, MEMO, WIDE) if any(w in c for j, c in enumerate(cs) if j not in hidden)]


def told(text, today=date(2026, 10, 4)):
    """ことづてが届ける行に入っている、目印の言葉。"""
    lines = [line for _, line in kotozute.recent(text, today)]
    return [w for w in (FIRST, UNDER, MEMO, WIDE) if any(w in line for line in lines)]


D1, D3 = date(2026, 10, 1), date(2026, 10, 3)
check("日の読める見出し", _hk.strobe_day("## 2026年10月1日") == D1 and _hk.strobe_day("## 2026年10月1日（書き添え）") == D1)
check("全角の数字の見出しは、これまでどおり読む", _hk.strobe_day("## ２０２６年１０月３日") == D3)
check("日付の形でない見出し", _hk.strobe_day("## 覚え") is None and _hk.strobe_day("## 2026年10月") is None and _hk.strobe_day("- 2026年13月45日") is None)
check("暦の端の年のとなりは、ふつうの日", _hk.strobe_day("## 0002年1月1日") == date(2, 1, 1) and _hk.strobe_day("## 9998年12月31日") == date(9998, 12, 31))
for heading in ("## 2026年13月45日", "## 2026年2月30日", "## 0000年1月1日", "## ２０２６年１３月４５日", "## 9999年12月31日", "## 9999年1月1日",
                "## 0001年1月1日", "## 0001年12月31日"):
    check(f"読めない日：{heading}", _hk.strobe_day(heading) == _hk.UNREADABLE)
    text = strobe(heading)
    reading(text)
    check(f"{heading}：目録は止まらず、その下の項目を入れない（前の日のものにもしない）", keeps() == [(D1, FIRST), (D3, WIDE)], keeps())
    check(f"{heading}：出どころの索引は止まらず、その下の行に日をつけない",
          rows(text) == [(D1, False), (None, True), (None, True), (None, True), (D3, False)], rows(text))
    check(f"{heading}：手で探しても、次の日の読める見出しまで出さない", shown(text) == [FIRST, WIDE], shown(text))
    day1 = [(datetime(2026, 10, 1, 12, 0, tzinfo=_hk.JST), datetime(2026, 10, 1, 12, 5, tzinfo=_hk.JST))]
    check(f"{heading}：前の日が外してあっても、なくても、出さない", shown(text, day1) == [WIDE], shown(text, day1))
    check(f"{heading}：見張りの印に入れない", sorted(voice.layer0(())) == sorted([FIRST, WIDE]), sorted(voice.layer0(())))
    check(f"{heading}：ことづては止まらず、その下の行を届けない", told(text) == [FIRST, WIDE] and all(heading not in h for h, _ in kotozute.recent(text, date(2026, 10, 4))), told(text))
    check(f"{heading}：ともなりは、これまでどおり（書いてあるとおりの月/日）", sorted(voice.layer0()) == sorted([FIRST, UNDER, MEMO, WIDE]), sorted(voice.layer0()))
text = strobe("## 2026年10月2日")
reading(text)
check("日の読める見出しなら、これまでどおり", keeps() == [(D1, FIRST), (date(2026, 10, 2), UNDER), (date(2026, 10, 2), MEMO), (D3, WIDE)]
      and rows(text) == [(D1, False), (date(2026, 10, 2), False), (date(2026, 10, 2), False), (None, False), (D3, False)]
      and shown(text) == [FIRST, UNDER, MEMO, WIDE] and sorted(voice.layer0(())) == sorted([FIRST, UNDER, MEMO, WIDE]), (keeps(), rows(text), shown(text)))
check("ことづて：日の読める見出しなら、これまでどおり（日付でない見出しの下と、七日より前の日は届けない）",
      told(text) == [FIRST, UNDER, WIDE] and told(text, date(2026, 10, 9)) == [UNDER, WIDE], (told(text), told(text, date(2026, 10, 9))))
tight = strobe("## 2026年13月45日", tight=True)
check("同じ断片に日の読める行があっても、断片ごと出さない", shown(tight) == [WIDE], shown(tight))

# 断片の番号を、行から。分け方が omoide.chunks と食い違わないこと（でたらめな文で）
rng = random.Random(20261221)
PARTS = ["一行め", "  字下げの行", "", " ", "\t", "## 2026年10月1日", "- 項目。「言葉」（ねゆき）", "**ふ：**（10:00:00・a3f）", "\\**ふ：**（10:00）", "終わり　"]
for _ in range(4000):
    text = rng.choice(["\n", "\r\n", "\n\n", "\n \n", "\r", "\x0c", "\u2028"]).join(rng.choice(PARTS) for _ in range(rng.randrange(0, 12))) + rng.choice(["", "\n", "\n\n"])
    cs, owner, lines = omoide.chunks(text), omoide.chunk_of_lines(text), text.splitlines()
    used = [j for j in owner if j is not None]
    if not (len(owner) == len(lines) and used == sorted(used) and sorted(set(used)) == list(range(len(cs)))
            and all(line.strip() in cs[j] for line, j in zip(lines, owner) if j is not None)
            and all(not line.strip() for line, j in zip(lines, owner) if j is None)):
        check("行から断片の番号：chunks と同じ分け方", False, repr(text))
check("行から断片の番号：chunks と同じ分け方", True)


def entered(text):
    """目録に、ストロボの項目として入った断片の番号（項目ごと）。"""
    reading(text)
    cs = omoide.chunks(text)
    parts = cs, omoide.chunk_of_lines(text), omoide.hidden_chunks([(k.STROBE.name, 0, cs)], ()).get(k.STROBE.name, ())
    entries = []
    for day, mark, quotes, line in k.read_keep_inputs(k.STROBE):
        k.add_strobe(entries, KeepReport(day.isoformat(), mark, line, len(quotes), 0, 0), parts, k.STROBE.name)
    return [(e.day, cs[e.source.i]) for e in entries]


same = f"- 同じ文の約束。「{FIRST}」（ねゆき）"
got = entered(f"# ストロボメモリー\n\n## 2026年13月45日\n\n{same}\n- 読めない日の下の行。\n\n## 2026年10月2日\n\n{same}\n- 二日の行。\n")
check("同じ文が読めない日の下にもあっても、日の読める行は、その行の断片で入る", got == [("2026-10-02", same + "\n- 二日の行。")], got)
got = entered(f"# ストロボメモリー\n\n## 2026年10月1日\n\n{same}\n- 一日の行。\n\n## 2026年10月2日\n\n{same}\n- 二日の行。\n")
check("同じ文が二つの日にあれば、それぞれ、その日の断片で入る", got == [("2026-10-01", same + "\n- 一日の行。"), ("2026-10-02", same + "\n- 二日の行。")], got)
cs = omoide.chunks(strobe("## 2026年13月45日"))
check("ほかの記録は、外した範囲がなければ見ない", omoide.hidden_chunks([(".夕顔.md.b64", 0, cs)], ()) == {})
print(f"ok {done}")
