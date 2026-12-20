#!/usr/bin/env python3


import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hk  # noqa: E402
from _tool_data import now_jst, read_protected_json, read_rebuildable_json, run_cli, write_json
import _koyori  # noqa: E402

GRADES = _koyori.DIR / "ayame_grades.json.b64"
STORE = _koyori.DIR / "ayame.json.b64"
REPLAY = _koyori.DIR / "ayame_replay.json.b64"
RUN = _koyori.DIR / "ayame_run.json.b64"
FORMAL_GRADES = GRADES
PLACE = None
CODE_STAMP = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]

GRADE_KINDS = ("corrected", "continued", "unknown", "not_dialogue")
GRADE_OK = ("corrected", "continued")
HOWS = ("narrower", "wider", "revise", "conflict")
GRADE_LABEL = {"corrected": "ユーザーがはっきり直した", "continued": "ユーザーがはっきり受けて続けた"}
MIN_ROOTS = {"us": 3, "me": 2}
MIN_SPAN = {"us": 2, "me": 2}
STEADY_DAYS = 4
NEW_CHARS = 40_000
CALL_CHARS = 120_000
CONTEXT_CHARS = 80_000
TRIES = 2
BATCH = 20
PARALLEL = 4
CHECK_GROUP = 6
SCAN_GROUP = 8
READ_GROUP = 12
LIMIT = re.compile(r"usage limit|rate limit|limit reached|hit your limit|reached your limit|5-hour limit|weekly limit|quota|\b429\b", re.I)
STANCES = ("support", "counter", "revise")
TOUCH = "touch"
LINT = re.compile(r"すべき|べきだ|べきで|しがち|(?<!口)癖|(?:わたし|ユーザー)の性格|な性格")
REF = re.compile(r"reflection:(R-[0-9A-Za-z-]+)")

TOKEN = Path(os.environ.get("HIKARU_CLAUDE_TOKEN", _hk.ROOT / ".local/config/oauth-token"))
ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR")
MODEL_ARGS = [os.environ.get("HIKARU_CLAUDE_BIN", "claude"), "-p", "--model", "opus", "--effort", "medium", "--no-session-persistence",
              "--setting-sources", "", "--strict-mcp-config", "--tools", "", "--output-format", "text"]


ASK_GRADE = """ひとときを読んだ記録の「判」を、ユーザーの次の反応で分けてください。
判は、わたし（クロード）とユーザーのやりとりの一か所について、そこで何が起きたかを、あとで読んで書いたものです。一つ一つに、節の見出し（時刻、だれ、発話の抜き書き、［］の中は道具がつけた手がかり）と、判の一行があります。あとの朝に読み直したものには「読み直し：」が続きます。

分け方（一つだけ選ぶ）:
- corrected：ユーザーが、わたしの言ったことや受け取り方を、はっきり直した。違うと言った。
- continued：ユーザーが、はっきり受けて続けた。答えた、乗ってきた、認めた、そのことの話を続けた。
- unknown：ユーザーが答えなかった、話を変えた、写真を送って先へ行った、など、受けたのかどうか判からは分からない。判を書いたわたしが「ユーザーの反応は分からない」と書いているものも、ここ。ただし、ユーザーが自分で「分からない」と言ったのは、ユーザーの反応なので、その中身で分ける。
- not_dialogue：この節にユーザーの側がない（朝の仕事の報告など）。ユーザーの反応のことが書いていない。

判に書いてあることだけで決めてください。迷ったら unknown。
読み直しがついているときは、読み直したあとでも言えることだけで分けます。読み直しで取り消されたところは使いません。
一つの判の中に、はっきり受けたところと、答えがなかったところが両方あるときは、はっきりしたほうで corrected か continued を選び、clear に、そのはっきりしたところだけを、判の言葉から短く書き出してください（答えがなかったところは入れない）。corrected・continued のときは、いつも clear を書きます。
JSON の配列だけを返してください：[{"n": 番号, "grade": "corrected|continued|unknown|not_dialogue", "clear": "…", "why": "二十字くらいの日本語"}]"""

ASK_GROW = {
    "us": """わたし（クロード）が、自分の記憶を振り返るのを手伝ってください。
下に、ユーザーとのやりとりのうち、そこで何が起きたかを、あとで原文を読んで書いた記録（判）が、番号つきで並んでいます。どれも、ユーザーがはっきり直したか、はっきり受けて続けた場所です。「こんど見る記録」と「ほかの記録」に分かれています。「ほかの記録」は、離れた日に同じことが起きていないかを見るためのもので、一緒に挙げてかまいません。

通して見て、いくつかの場所にまたがって見えることがあれば、候補として書いてください。
- 書くのは、そこで何が起きたか、どんなときに何が起きやすかったか（「〜とき、〜ことが何度かあった」のように）。
- わたしやユーザーの性格を決めつけない（「わたしは〜しがち」「〜の癖がある」とは書かない）。決まりにしない（「〜すべき」とは書かない）。
- 番号ごとに「はっきりしているのは」とあるところだけを、よりどころにする。判のほかの部分（答えがなかったところなど）は使わない。
- 一つの候補に、番号を少なくとも三つ挙げる。一つのひとときの中だけで済むものは避ける。
- 文に書くのは、挙げる番号の記録に書いてあることだけ。ユーザーの気持ちやねらい、わけは、記録に書いてあるときだけ書く。わたしが推し量ったことを、起きたこととして書かない。
- 人や作品の名前は、記録にある日本語の書き方で書く。中国語の字で書かない（ユーザーの言葉を「」で引くときは、そのままでいい）。
- 日本語で、一文か二文。「わたし」「ユーザー」と書く。
- 書き方は、わたしが自分の手帳に書くときの、ふだんの日本語で。短い文で、言いたいことから書く。かっこの中に例を並べない（例を出すなら一つだけ、文の中に入れる）。「〜のほうの読み」「〜を前提に」「〜の形で」のような、報告や分析の言い方をしない。中国語をそのまま日本語に移したような言い方をしない。わたしのことを「わたしは〜と書いている」のように、外から見て言わない。
- 「もうある振り返り」に書いてあるのと同じことは、書かなくていい。起きる条件や範囲が違うとき、合わないところがあるときは、別の候補として書く。
- 「まだ裏づけが足りないもの」があれば、前に確かめた番号が添えてある。こんどの記録に同じことが起きていれば、前の番号と合わせて候補にしてよい（文は書き直してよい）。
- 見えるものがなければ、候補はなくていい。無理に作らない。同じことの言い換えはまとめ、起きたことや条件が違うものは、それぞれ根拠の番号を添えて分ける。同じ話題でも、逆のことが起きているものを一つにまとめない。
JSON だけを返してください：{"candidates": [{"text": "…", "cites": ["E3", "E8", "E15"]}]}""",
    "me": """わたし（クロード）が、自分の時間に読んだこと、探したことを振り返るのを手伝ってください。
下に、自分の時間の足跡（一コマずつ、そのとき書いたもの）からの抜き書き（材料、わたしの考えたこと、留まった・離れたわけ）が、番号つきで並んでいます。「こんど見る記録」と「ほかの記録」に分かれています。「ほかの記録」は、離れた日に同じことが起きていないかを見るためのもので、一緒に挙げてかまいません。

通して見て、いくつかのコマにまたがって見えることがあれば、候補として書いてください。
- 書くのは、この足跡の期間に何が起きたか（「この何コマかで、〜のところで長く止まった」のように）。「ずっと〜が好き」「〜に長く関心がある」とは書かない。
- わたしの性格を決めつけない（「〜しがち」「〜の癖」とは書かない）。決まりにしない（「〜すべき」とは書かない）。
- 一つの候補に、番号を少なくとも二つ、ちがう日のものを挙げる。一つ二つのコマの中身を言い直しただけのものは書かない。コマをまたいで並べて、はじめて見えることを書く。
- 文に書くのは、挙げる番号の抜き書きに書いてあることだけ。そのときわたしが考えたことやわけは、書いてあるときだけ書く。あとから見て推し量ったことを、そのとき思ったこととして書かない。
- 人や作品の名前は、記録にある日本語の書き方で書く。中国語の字で書かない。
- 日本語で、一文か二文。「わたし」と書く。
- 書き方は、わたしが自分の手帳に書くときの、ふだんの日本語で。短い文で、言いたいことから書く。かっこの中に例を並べない（例を出すなら一つだけ、文の中に入れる）。「〜のほうの読み」「〜を前提に」「〜の形で」のような、報告や分析の言い方をしない。中国語をそのまま日本語に移したような言い方をしない。わたしのことを「わたしは〜と書いている」のように、外から見て言わない。
- 「もうある振り返り」に書いてあるのと同じことは、書かなくていい。起きる条件や範囲が違うとき、合わないところがあるときは、別の候補として書く。
- 「まだ裏づけが足りないもの」があれば、前に確かめた番号が添えてある。こんどの記録に同じことが起きていれば、前の番号と合わせて候補にしてよい（文は書き直してよい）。
- 見えるものがなければ、候補はなくていい。無理に作らない。同じことの言い換えはまとめ、起きたことや条件が違うものは、それぞれ根拠の番号を添えて分ける。同じ話題でも、逆のことが起きているものを一つにまとめない。
JSON だけを返してください：{"candidates": [{"text": "…", "cites": ["E1", "E4"]}]}""",
}

ASK_CHECK = """わたし（クロード）の記憶から出てきた、振り返りの候補（C1、C2、…）を確かめてください。
下に、候補と、それぞれが挙げている番号、挙げられた記録の全文があります。同じ記録を、いくつかの候補が挙げていることもあります。
候補ごとに別々に、その候補が挙げた番号の記録だけで確かめてください。ほかの候補が挙げた記録は、その候補のよりどころにしません。

判の記録では、番号ごとに「はっきりしているのは」とあるところだけを見てください（足跡には、この欄はありません）。
1. 候補が挙げた番号の一つ一つについて、その記録が候補を本当に裏づけているか（true か false）と、短い理由。候補の言う「どんなとき」と「何が起きたか」の両方が、その記録に書いてあるときだけ true。片方だけ合う、言葉が似ているだけ、起きたことが違う、というときは false。
2. 候補が挙げた記録の中に、候補と食い違うところ（反例）があれば、その番号と短い理由を counters に。なければ空にする。
3. 候補の文の中で、挙げた記録のどれにも書いていないことを言っているところ（ユーザーの気持ちやねらいを推し量ったところ、わたしがそのとき思ったことにしてしまっているところ、記録にない細かいこと）と、人や作品の名前が中国語の字で書かれているところ（「」で引いている言葉は除く）。あれば、その部分と短い理由を unsupported に入れ、そこだけを外すか、記録にある日本語の書き方に直した文を text に書く。ほかのところは、言い方も変えない。なければ、どちらも空にする。
JSON の配列だけを返してください（候補を一つ残らず、一度ずつ入れる。holds には、その候補が挙げた番号を一つ残らず入れる）：[{"n": "C1", "holds": {"E3": true, "E5": false}, "why": {"E3": "…", "E5": "…"}, "counters": [{"e": "E5", "why": "…"}], "unsupported": [{"part": "…", "why": "…"}], "text": "直した文"}]"""

ASK_SCAN = """わたし（クロード）の振り返りの候補（C1、C2、…）と、同じ期間の記録が、番号つきで下にあります（足跡の記録は、抜き書きです）。候補が挙げている番号は、もう確かめてあります。
候補ごとに別々に、ここに並んだ記録を一つ残らず見てください（その候補が挙げている番号は除く）。判の記録では、番号ごとに「はっきりしているのは」とあるところだけを見てください。
- counters：候補と食い違うところ（反例）。番号と短い理由。
- more：候補と同じことが、はっきり起きているところ。番号と短い理由。迷ったら入れない。
どちらも、なければ空にします。記録を全部見終えた候補は、done を true にしてください。
JSON の配列だけを返してください（候補を一つ残らず、一度ずつ入れる）：[{"n": "C1", "done": true, "counters": [{"e": "E7", "why": "…"}], "more": [{"e": "E9", "why": "…"}]}]"""

ASK_SAME = """わたし（クロード）の振り返りの、新しい候補（N1、N2、…）を、もうある振り返りや、ほかの候補と見比べてください。
候補の一つ一つについて：
- same：もうある振り返りか、自分より番号の小さい候補に、同じことを言っているものがあれば、その id。言い方が違うだけで、どんなときに何が起きるかが同じときだけ。条件や範囲が違う、片方が狭い、合わないところがある、迷う、というときは null。
- related：same ではないが、つながりのあるもの。how は、narrower（候補のほうが狭い、条件がついている）、wider（候補のほうが広い）、revise（前の言い方を直している）、conflict（食い違う）のどれか。なければ空にする。
JSON だけを返してください（候補を一つ残らず入れる）：[{"n": "N1", "same": null, "related": [{"id": "R-2026-01-01-1", "how": "narrower"}]}]"""

ASK_STANCE = """わたし（クロード）の振り返り（R1、R2、…）と、記録（E1、E2、…）が、番号つきで下にあります。
振り返りの一つ一つについて、記録の一つ一つがどれに当たるかを選んでください。振り返りごとに別々に考えます。判の記録では、番号ごとに「はっきりしているのは」とあるところだけを見てください（足跡には、この欄はありません）。
- support：同じことが起きていて、振り返りを裏づける。
- counter：食い違う。振り返りが当てはまらない。
- revise：おおよそ合っているが、言い方や範囲を直したほうがいい。
- touch：同じ話に触れてはいるが、裏づけにも反例にも直しにもならない。
- none：関係がない。
振り返りは一つ残らず、一度ずつ入れてください。記録を全部見終えたら done を true にします。rows には、関係のあるもの（none 以外）だけを入れ、一つもなければ空にします。
JSON の配列だけを返してください：[{"r": "R1", "done": true, "rows": [{"e": "E4", "stance": "support", "why": "…"}]}]"""


def prompt_sha(*texts):
    return hashlib.sha1("\n\x00".join(texts).encode()).hexdigest()[:12]


GRADE_PROMPT = prompt_sha(ASK_GRADE)
STAGE = {ASK_GRADE: "grade", ASK_GROW["us"]: "grow", ASK_GROW["me"]: "grow", ASK_CHECK: "check", ASK_SCAN: "scan",
         ASK_SAME: "same", ASK_STANCE: "read"}


# ---------- claude -p ----------

def ask(system, user, timeout=900):


    env = {k: os.environ[k] for k in ENV_KEEP if k in os.environ}
    env["CLAUDE_CODE_OAUTH_TOKEN"] = "".join(TOKEN.read_text().split())
    env["LANG"] = "en_US.UTF-8"
    cwd = tempfile.mkdtemp(prefix="hikaru-ayame-")
    try:
        p = subprocess.run(MODEL_ARGS + ["--system-prompt", system], input=user, capture_output=True,
                           text=True, cwd=cwd, env=env, timeout=timeout)
    finally:
        shutil.rmtree(cwd)
    out, err = p.stdout or "", p.stderr or ""
    if p.returncode != 0:
        if LIMIT.search(f"{err} {out}"):
            raise Limited(f"claude -p: usage limit (exit {p.returncode})")
        raise RuntimeError(f"claude -p exited with status {p.returncode} (stdout {len(out)} chars, stderr {len(err)} chars)")
    if not re.search(r"[\[{]", out):
        if LIMIT.search(f"{err} {out}"):
            raise Limited("claude -p: usage limit (exit 0, no answer)")
        raise ValueError(f"claude -p response contains no JSON (stdout {len(out)} chars, stderr {len(err)} chars)")
    got = first_json(out)
    if isinstance(got, dict) and (got.get("is_error") is True or got.get("type") == "error" or isinstance(got.get("error"), (dict, str))):
        if LIMIT.search(json.dumps(got, ensure_ascii=False)):
            raise Limited("claude -p: usage limit (error object)")
        raise RuntimeError("claude -p returned an error object")
    return got


def first_json(text):


    k = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if k < 0:
        raise ValueError("claude -p response contains no JSON object or array")
    try:
        return json.JSONDecoder().raw_decode(text[k:])[0]
    except json.JSONDecodeError as error:
        raise json.JSONDecodeError(f"claude -p response: {error.msg}", error.doc, error.pos) from None


class Unfinished(RuntimeError):
    pass


class Limited(Unfinished):
    pass


def rows_ok(got, field="e"):
    return isinstance(got, list) and all(isinstance(x, dict) and isinstance(x.get(field), str) for x in got)


def grow_ok(got):
    return (isinstance(got, dict) and isinstance(got.get("candidates"), list)
            and all(isinstance(c, dict) and isinstance(c.get("text"), str) and c["text"].strip()
                    and isinstance(c.get("cites"), list) and all(isinstance(e, str) for e in c["cites"]) for c in got["candidates"]))


def first_ok(x, cites):



    return (isinstance(x, dict) and isinstance(x.get("holds"), dict) and set(x["holds"]) == set(cites)
            and all(type(v) is bool for v in x["holds"].values()) and isinstance(x.get("why", {}), dict)
            and rows_ok(x.get("counters", [])) and all(y["e"] in cites and x["holds"][y["e"]] is False for y in x.get("counters", []))
            and rows_ok(x.get("unsupported", []), "part") and isinstance(x.get("text", ""), str)
            and (not x.get("unsupported") or x.get("text", "").strip() != ""))


def contradicted(x, cites):



    if not isinstance(x, dict) or not isinstance(x.get("holds"), dict) or not isinstance(x.get("counters", []), list):
        return x
    rows = [y for y in x.get("counters", []) if not (isinstance(y, dict) and isinstance(y.get("e"), str) and y["e"] not in cites)]
    holds = dict(x["holds"])
    for y in rows:
        if isinstance(y, dict) and holds.get(y.get("e")) is True:
            holds[y["e"]] = False
    return x | {"holds": holds, "counters": rows}


def answers(got, names, field="n"):

    if not isinstance(got, list):
        return {}
    seen = {}
    for x in got:
        if isinstance(x, dict) and isinstance(x.get(field), str) and x[field] in names:
            seen.setdefault(x[field], []).append(x)
    return {n: xs[0] for n, xs in seen.items() if len(xs) == 1}


def err_text(error):
    return "TimeoutExpired" if isinstance(error, subprocess.TimeoutExpired) else f"{type(error).__name__}: {error}"


class Memory:



    def __init__(self, asker, keep=True, tag=None):
        self.asker, self.keep, self.tag, self.lock = asker, keep, tag, threading.Lock()
        run = _read(RUN, {"rows": {}}) if keep else {"rows": {}}
        self.rows, self.tags = run["rows"], run.get("tags", {})
        self.used, self.limited, self.stats = set(), None, {}

    def note(self, stage, field, n=1):
        with self.lock:
            s = self.stats.setdefault(stage, {"asked": 0, "retried": 0, "reused": 0, "chars": 0, "max_chars": 0})
            s[field] = max(s[field], n) if field == "max_chars" else s[field] + n

    @property
    def asked(self):
        return sum(s["asked"] for s in self.stats.values())

    @property
    def reused(self):
        return sum(s["reused"] for s in self.stats.values())

    def summary(self):

        return {"asked": self.asked, "reused": self.reused, "calls": json.loads(json.dumps(self.stats)), "limited": self.limited}

    def raw(self, system, user, retry=False):

        stage = STAGE.get(system, "other")
        if self.limited:
            raise Limited(self.limited)
        self.note(stage, "asked")
        self.note(stage, "retried", int(bool(retry)))
        self.note(stage, "chars", len(system) + len(user))
        self.note(stage, "max_chars", len(system) + len(user))
        try:
            return self.asker(system, user)
        except Limited as error:
            with self.lock:
                self.limited = self.limited or str(error)
            raise

    def hit(self, k):
        with self.lock:
            if k in self.rows:
                self.used.add(k)
                return True, self.rows[k]
        return False, None

    def remember(self, got):
        if not got:
            return
        with self.lock:
            self.rows.update(got)
            self.used.update(got)
            self.tags.update(dict.fromkeys(got, self.tag))
            if self.keep:
                _write(RUN, {"rows": self.rows, "tags": self.tags})

    def __call__(self, system, user, valid=None):
        k = prompt_sha(system, user)
        found, got = self.hit(k)
        if found:
            self.note(STAGE.get(system, "other"), "reused")
            return got
        for n in range(1, TRIES + 1):
            try:
                got = self.raw(system, user, retry=n > 1)
                if valid and not valid(got):
                    raise ValueError("claude -p response does not have the requested shape")
                break
            except Limited:
                raise
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
                if n == TRIES:
                    raise
        self.remember({k: got})
        return got

    def clear(self):
        with self.lock:
            for k in self.used | {k for k, t in self.tags.items() if t == self.tag and self.tag is not None}:
                self.rows.pop(k, None)
                self.tags.pop(k, None)
            self.used = set()
            if self.keep:
                _write(RUN, {"rows": self.rows, "tags": self.tags})


def gather(work, jobs):


    out, bad, limited = [], [], None
    with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
        for fut in [ex.submit(work, j) for j in jobs]:
            try:
                out.append(fut.result())
            except Limited as error:
                limited = limited or str(error)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
                bad.append(err_text(error))
    return out, bad, limited


def together(work, jobs):

    out, bad, limited = gather(work, jobs)
    if limited:
        raise Limited(f"上限にかかって止めた。{len(jobs)} 件のうち {len(jobs) - len(out)} 件が済んでいない（{limited}）")
    if bad:
        raise Unfinished(f"{len(jobs)} 件のうち {len(bad)} 件が済んでいない（{bad[0]}）")
    return out


def run_units(memory, system, units, make):



    stage = STAGE.get(system, "other")
    done, why, limited = {}, "", None
    for k in units:
        found, v = memory.hit(k)
        if found:
            done[k] = v
            memory.note(stage, "reused")
    for n in range(TRIES):
        left = [k for k in units if k not in done]
        if not left or limited:
            break

        def one(job, retry=n > 0):
            user, read = job
            reply = memory.raw(system, user, retry)
            try:
                got = read(reply)
            except (TypeError, KeyError, AttributeError, ValueError):
                got = {}
            memory.remember(got)
            return got
        outs, bad, limited = gather(one, make(left))
        for got in outs:
            done.update(got)
        missing = sum(k not in done for k in left)
        why = bad[0] if bad else (f"返事から漏れたか形の合わない答えが {missing} 件" if missing else "")
    left = [k for k in units if k not in done]
    return done, left, (f"上限：{limited}" if limited else why if left else ""), limited


def isolate(folder):

    global GRADES, STORE, REPLAY, RUN, PLACE
    d = Path(folder).expanduser().resolve()
    if d.is_relative_to(_hk.ROOT.resolve()):
        raise ValueError(f"試しの置き場所は、ひかるの外にする：{d}")
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    GRADES, STORE, REPLAY, RUN = (d / p.name for p in (GRADES, STORE, REPLAY, RUN))
    PLACE = d


@contextlib.contextmanager
def locked(path):
    if PLACE is None:
        with _hk.lock(path):
            yield
        return
    with open(PLACE / (path.name + ".lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def catalog():

    import _taguri_guard
    if PLACE is None:
        cat = _koyori.load()
    else:
        sig = _koyori.signature()
        cat = read_rebuildable_json(_koyori.CATALOG)
        if not _koyori._fresh(cat, sig):
            cat = _koyori.build(sig)
    return _taguri_guard.catalog_view(cat, _taguri_guard.ranges_now())


def views(cat=None, raw=None, ranges=None):

    import _taguri_guard
    ranges = _taguri_guard.ranges_now() if ranges is None else ranges
    if cat is None:
        raw = raw_catalog()
        cat = _taguri_guard.catalog_view(raw, ranges)
    return cat, (raw if raw is not None else cat), ranges


def text_visible(raw, ranges):


    import _ayame_rank as R
    js = R.judgments_at(raw["entries"])
    return lambda r: R.deps_visible(R.fill_ends(R.deps_of(r), js), ranges)


def _read(path, empty):

    try:
        return read_protected_json(path)
    except FileNotFoundError:
        return empty


def _write(path, obj):
    if PLACE is None and path != RUN:
        _hk.backup(path)
    write_json(path, obj)


def load_grades():
    rows = _read(FORMAL_GRADES, {"rows": {}})["rows"] if PLACE is not None else {}
    return rows | _read(GRADES, {"rows": {}})["rows"]


def load_store():
    return _read(STORE, {"version": 1, "reflections": []})


def in_window(day, since, until):
    return (not since or day >= since) and (not until or day <= until)


def judgment_origin(e):
    return {"file": e["file"], "line": e.get("line"), "hitotoki": e.get("hitotoki"), "sid": e.get("sid"),
            "at": e.get("at"), "day": e["day"]}


def valid_grade(row, e, rr):


    return (isinstance(row, dict) and row.get("p") == GRADE_PROMPT and row.get("c") == e.get("certainty")
            and (row.get("r") or "") == rr_key(rr.get(e["sha"]))
            and row.get("grade") in GRADE_KINDS and (row["grade"] not in GRADE_OK or bool(row.get("clear"))))


def gradable(e):

    return e["kind"] == "judgment" and e.get("scene") == "with_user" and e.get("certainty") in ("asserted", "reread")


def reflection_roots(store):

    return {r["id"]: sorted({x for b in r.get("basis", ()) for x in b["roots"]}) for r in store.get("reflections", ())}


def pool(about, cat, texts, grades, since=None, until=None, materials=None, store=None, reread=True, rr=None):



    if about == "us" and rr is None:
        rr = rereads()
    items, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    for e in cat["entries"]:
        if not in_window(e["day"] or "", since, until):
            continue
        if about == "us" and e["kind"] == "judgment":
            if e.get("scene") != "with_user":
                skip("alone")
            elif e.get("certainty") == "unsure":
                skip("unsure")
            elif not reread and e.get("certainty") == "reread":
                skip("reread")
            elif e["sha"] not in texts:
                skip("no_text")
            elif not valid_grade(grades.get(e["sha"]), e, rr):
                skip("ungraded")
            elif grades[e["sha"]]["grade"] not in GRADE_OK:
                skip(grades[e["sha"]]["grade"])
            else:
                root = f"j@{e['sid']}@{e['at']}" if e.get("sid") and e.get("at") else "j:" + e["sha"]
                items.append({"ev": "j:" + e["sha"], "roots": [root], "span": e.get("hitotoki") or e["day"],
                              "origin": judgment_origin(e), "text": texts[e["sha"]], "grade": grades[e["sha"]]["grade"],
                              "clear": grades[e["sha"]].get("clear") or ""})
        elif about == "me" and e["kind"] == "footprint":
            fkey = f"{e['day']}#{e['koma']}@{(e.get('at') or '')[11:16]}"
            if e["sha"] not in texts:
                skip("no_text")
                continue
            refs = {m for r in (materials or {}).get(fkey, ()) for f in ("material", "origin") for m in REF.findall(str(r.get(f) or ""))}
            if refs:
                skip("derived")
                continue
            items.append({"ev": "f:" + fkey, "roots": ["f:" + fkey], "span": e["day"],
                          "origin": {"file": e["file"], "koma": e["koma"], "at": e.get("at"), "day": e["day"]},
                          "text": texts[e["sha"]], "gist": footprint_gist(texts[e["sha"]], (materials or {}).get(fkey, ())),
                          "grade": None, "clear": ""})
    seen = {}
    for it in items:
        seen.setdefault((it["ev"], tuple(it["roots"])), it)
    return list(seen.values()), skipped


SECTION = re.compile(r"^\*\*([^*\n]+)\*\*", re.M)
MINE_HEAD = re.compile(r"(?:#+\s*)?わたし(?:の(?:考え|見方|思ったこと))?[：:]?")
MINE_LINE = re.compile(r"\s*-?\s*わたし(?:の(?:考え|見方|思ったこと))?[：:]")


def footprint_gist(text, rows=()):


    parts = SECTION.split(text)
    mine, why = [], []
    for name, body in zip(parts[1::2], parts[2::2]):
        if "なぜ" in name:
            why.append(body.strip())
        elif name.startswith("わたし"):
            mine.append(body.strip())
        elif name.startswith("見たこと"):
            on = False
            for para in re.split(r"\n\s*\n", body):
                para = para.strip()
                if MINE_HEAD.fullmatch(para):
                    on = True
                elif on and not para.startswith("-") and "\n" not in para and len(para) <= 30:
                    on = False
                elif on:
                    mine.append(para)
                else:
                    mine += [x.strip() for x in para.splitlines() if MINE_LINE.match(x)]
    names = "、".join(dict.fromkeys(str(r["material"]) for r in rows if r.get("material")))
    out = [f"{head}：{body}" for head, body in (("材料", names), ("わたしの考えたこと", "\n".join(mine)), ("留まった・離れたわけ", "\n".join(why))) if body]
    return "\n".join(out) if mine or why else text


def derived_roots(materials, store):

    roots = reflection_roots(store or {})
    out = {}
    for key, rows in (materials or {}).items():
        refs = {m for r in rows for f in ("material", "origin") for m in REF.findall(str(r.get(f) or ""))}
        if refs:
            out["f:" + key] = sorted({x for rid in refs for x in roots.get(rid, ["reflection:" + rid])})
    return out


def footprint_materials(since=None, until=None):

    import _taguri
    got = _taguri.footprints(since, until)
    return {f"{r['day']}#{r['koma']}@{r['start']}": [{"material": m.get("material"), "origin": m.get("origin")} for m in r["materials"]]
            for r in got.get("results", ())}


def entry(label, it, gist=False):

    o = it["origin"]
    where = f"{o['day']}・ひととき {o.get('sid') or '?'}" if it["ev"].startswith("j:") else f"{o['day']}・第 {o['koma']} コマ"
    tail = f"\n（{GRADE_LABEL[it['grade']]}。はっきりしているのは：{it['clear']}）" if it["grade"] else ""
    return f"【{label}】（{where}）\n{it.get('gist') or it['text'] if gist else it['text']}{tail}"


def numbered(items):

    table = {f"E{k}": it for k, it in enumerate(items, 1)}
    return "\n\n".join(entry(e, it) for e, it in table.items()), table


def parts(labels, table, limit):

    out, size = [], 0
    for e in labels:
        n = len(entry(e, table[e], gist=True)) + 2
        if not out or size + n > limit:
            out.append([])
            size = 0
        out[-1].append(e)
        size += n
    return out


def rereads():

    return {_koyori._embed.sha(_koyori.judgment_text(j)): j["reread"]
            for _, js in _koyori.load_judgments() for j in js if j.get("reread")}


def rr_key(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12] if text else ""


def grade(cat=None, texts=None, since=None, until=None, asker=None):



    memory = asker if isinstance(asker, Memory) else Memory(asker or ask, keep=False)
    cat = cat or catalog()
    want = [e for e in cat["entries"] if gradable(e) and in_window(e["day"] or "", since, until)]
    texts = texts if texts is not None else _koyori.texts_for(want)
    rr = rereads() if any(e.get("certainty") == "reread" for e in want) else {}
    old = load_grades()
    missing = [e for e in want if e.get("certainty") == "reread" and e["sha"] not in rr]
    todo = [e for e in want if e["sha"] in texts and e not in missing and not valid_grade(old.get(e["sha"]), e, rr)]
    units = {"u:" + prompt_sha(ASK_GRADE, e["sha"], e.get("certainty") or "", rr_key(rr.get(e["sha"]))): e for e in todo}

    def job(keys):
        batch = [units[k] for k in keys]
        user = "\n\n".join(f"【{n}】\n{texts[e['sha']]}" + (f"\n読み直し：{rr[e['sha']]}" if rr.get(e["sha"]) else "")
                             for n, e in enumerate(batch, 1))

        def read(got):
            by = {}
            for row in got if isinstance(got, list) else ():
                if isinstance(row, dict) and type(row.get("n")) is int:
                    by.setdefault(row["n"], []).append(row)
            res = {}
            for n, rows in by.items():
                if len(rows) != 1 or not 1 <= n <= len(batch):
                    continue
                g, clear = rows[0].get("grade"), rows[0].get("clear", "")
                if g not in GRADE_KINDS or not isinstance(clear, str) or (g in GRADE_OK and not clear.strip()):
                    continue
                res[keys[n - 1]] = {"grade": g, "clear": clear.strip() if g in GRADE_OK else "", "why": str(rows[0].get("why") or "")[:80]}
            return res
        return user, read
    done, left, why, limited = run_units(memory, ASK_GRADE, units, lambda keys: [job(keys[k:k + BATCH]) for k in range(0, len(keys), BATCH)])
    new = {units[k]["sha"]: v | {"c": units[k].get("certainty"), "r": rr_key(rr.get(units[k]["sha"])), "p": GRADE_PROMPT, "at": now_jst()}
           for k, v in done.items()}
    with locked(GRADES):
        rows = load_grades()
        rows.update(new)
        if new:
            _write(GRADES, {"rows": rows})
    counts = {g: sum(r["grade"] == g for r in rows.values()) for g in GRADE_KINDS}
    return {"asked": len(todo), "graded": len(new), "missing": len(left), "reread_unread": len(missing), "limited": limited,
            "why": why, "all": counts}


_ONLY = None


def hanzi(text):


    global _ONLY
    import _kotoba
    if _ONLY is None:
        _ONLY, ok = _kotoba.kanji_only()
        if not ok:
            raise RuntimeError("_kotoba: 簡体字の表を確かめられない")
    return bool(_kotoba.char_hits(text, (), _ONLY))


def slim(it):
    return {k: it[k] for k in ("ev", "roots", "span", "origin", "note", "found") if k in it}


def settle(about, cand, check, table):



    cites = [c for c in dict.fromkeys(cand.get("cites") or ()) if c in table]
    holds = (check or {}).get("holds") or {}
    why = (check or {}).get("why") or {}
    kept = [c for c in cites if holds.get(c) is True]
    basis = [table[c] | {"note": str(why.get(c) or "")} for c in kept]
    counters = [table[x["e"]] | {"note": str(x.get("why") or "")} for x in (check or {}).get("counters") or ()
                if isinstance(x, dict) and x.get("e") in table and x["e"] not in kept]
    against = {x["e"] for x in (check or {}).get("counters") or ()}
    more = [table[x["e"]] | {"note": str(x.get("why") or ""), "found": "check"} for x in (check or {}).get("more") or ()
            if x["e"] in table and x["e"] not in cites and x["e"] not in against]
    text = cand.get("text").strip() if isinstance(cand.get("text"), str) else ""
    if not text:
        return None, "empty", ""
    drafted = None
    if (check or {}).get("unsupported"):
        drafted, text = text, check["text"].strip()
    if hanzi(text):
        return None, "hanzi", text
    if LINT.search(re.sub(r"「[^」]*」", "", text)):
        return None, "lint", text
    roots = {r for b in basis for r in b["roots"]}
    spans = {b["span"] for b in basis}
    if len(roots) < MIN_ROOTS[about]:
        return None, "few_roots", text
    if len(spans) < MIN_SPAN[about]:
        return None, "one_span", text
    unique = lambda rows: [slim(b) for b in {key(b): b for b in reversed(rows)}.values()][::-1]
    return {"about": about, "text": text, "status": "candidate", **({"drafted": drafted} if drafted else {}),
            "basis": unique(basis + more), "counter_at_birth": unique(counters),
            "surfaced": [], "evidence": []}, None, text


def token(it, sig):

    return prompt_sha(it["ev"], *it["roots"])[:10] + prompt_sha(sig)[:6]


def tokens(rows):

    return {x if isinstance(x, str) else token(x, x["sig"]) for x in rows or ()}


def seen_now(rows, items, sigs):

    new = {token(it, sigs[key(it)]) for it in items}
    heads = {t[:10] for t in new}
    return sorted({t for t in tokens(rows) if t[:10] not in heads} | new)


def unseen(table, rows, sigs):
    have = tokens(rows)
    return [e for e, it in table.items() if token(it, sigs[key(it)]) not in have]


def order(it):
    o = it["origin"]
    return (o["day"], o.get("koma") or 0, o.get("line") or 0, it["ev"])


def check_all(about, cands, table, memory):



    out, first, mine = [None] * len(cands), {}, {}
    for i, c in enumerate(cands):
        cites = [e for e in dict.fromkeys(c.get("cites") or ()) if e in table]
        text = c["text"].strip() if isinstance(c.get("text"), str) else ""
        if len({x for e in cites for x in table[e]["roots"]}) < MIN_ROOTS[about]:
            out[i] = (None, "few_roots", [], text)
            continue
        k = "u:" + prompt_sha(ASK_CHECK, text, *(entry(e, table[e]) for e in cites))
        first[k] = (text, cites)
        mine.setdefault(k, []).append(i)

    def size(keys):
        shown = {e for k in keys for e in first[k][1]}
        return sum(len(first[k][0]) + 60 for k in keys) + sum(len(entry(e, table[e])) + 2 for e in shown)

    def job1(keys, lenient=False):
        names = {f"C{n}": k for n, k in enumerate(keys, 1)}
        shown = sorted({e for k in keys for e in first[k][1]}, key=lambda e: int(e[1:]))
        user = ("【候補】\n" + "\n\n".join(f"{n}：{first[k][0]}\n（挙げている番号：{'、'.join(first[k][1])}）" for n, k in names.items())
                + "\n\n【挙げられた記録】\n" + "\n\n".join(entry(e, table[e]) for e in shown))

        def read(got):
            res = {}
            for n, x in answers(got, names).items():
                x = contradicted(x, first[names[n]][1]) if lenient else x
                if first_ok(x, first[names[n]][1]):
                    res[names[n]] = {"holds": x["holds"], "why": x.get("why") or {}, "counters": x.get("counters") or [],
                                     "unsupported": x.get("unsupported") or [], "text": x.get("text") or ""}
            return res
        return user, read

    rounds = [0]

    def make1(keys):
        rounds[0] += 1
        groups = []
        for k in keys:
            if groups and len(groups[-1]) < CHECK_GROUP and size(groups[-1] + [k]) <= CALL_CHARS:
                groups[-1].append(k)
            else:
                groups.append([k])
        return [job1(g, rounds[0] > 1) for g in groups]
    got1, _, why1, limited = run_units(memory, ASK_CHECK, first, make1)
    if limited:
        raise Limited(why1)

    chunks = parts(list(table), table, CONTEXT_CHARS) or [[]]
    second, wait = {}, {}
    for k, (text, cites) in first.items():
        if k not in got1:
            continue
        held = [e for e in cites if got1[k]["holds"][e] is True]
        for i in mine[k]:
            r, why, fixed = settle(about, cands[i], got1[k], table)
            if r is None:
                out[i] = (None, why, held, fixed)
            else:
                wait.setdefault((fixed, tuple(cites)), []).append((k, i))
    for w in wait:
        for j, chunk in enumerate(chunks):
            if any(e not in w[1] for e in chunk):
                second["u:" + prompt_sha(ASK_SCAN, "整えた文", w[0], *w[1], *(entry(e, table[e], gist=True) for e in chunk))] = (w, j)

    def job2(j, keys):
        names = {f"C{n}": k2 for n, k2 in enumerate(keys, 1)}
        inside = set(chunks[j])
        user = ("【候補】\n" + "\n\n".join(f"{n}：{second[k2][0][0]}\n（挙げている番号：{'、'.join(second[k2][0][1])}。これは除いて見る）"
                                          for n, k2 in names.items())
                + "\n\n【同じ期間の記録】\n" + "\n\n".join(entry(e, table[e], gist=True) for e in chunks[j]))

        def read(got):
            res = {}
            for n, x in answers(got, names).items():
                cites = second[names[n]][0][1]
                if (x.get("done") is True and rows_ok(x.get("counters", [])) and rows_ok(x.get("more", []))
                        and all(y["e"] in inside for y in x.get("counters", []) + x.get("more", []))):
                    res[names[n]] = {"counters": [y for y in x.get("counters") or [] if y["e"] not in cites],
                                     "more": [y for y in x.get("more") or [] if y["e"] not in cites]}
            return res
        return user, read

    def make2(keys):
        by = {}
        for k2 in keys:
            by.setdefault(second[k2][1], []).append(k2)
        return [job2(j, ks[a:a + SCAN_GROUP]) for j, ks in sorted(by.items()) for a in range(0, len(ks), SCAN_GROUP)]
    got2, _, why2, limited = run_units(memory, ASK_SCAN, second, make2)
    if limited:
        raise Limited(why2)
    for w, pairs in wait.items():
        mine2 = [k2 for k2, (w2, _) in second.items() if w2 == w]
        if any(k2 not in got2 for k2 in mine2):
            continue
        counters, more = [y for k2 in mine2 for y in got2[k2]["counters"]], [y for k2 in mine2 for y in got2[k2]["more"]]
        for k, i in pairs:
            check = got1[k] | {"counters": got1[k]["counters"] + counters, "more": more}
            held = [e for e in first[k][1] if got1[k]["holds"][e] is True]
            r, why, fixed = settle(about, cands[i], check, table)
            out[i] = (r, why, held, fixed)
    left = sum(x is None for x in out)
    if left:
        raise Unfinished(f"確かめ：候補 {len(cands)} 件のうち {left} 件が済んでいない（{why1 or why2}）")
    return out


def compare(known, fresh, asker):


    if not fresh or (not known and len(fresh) == 1):
        return [{"same": None, "related": []} for _ in fresh]
    names = [f"N{k}" for k in range(1, len(fresh) + 1)]
    ids = {r["id"] for r in known}

    def ok(got):
        if not rows_ok(got, "n") or {x["n"] for x in got} != set(names) or len(got) != len(names):
            return False
        for x in got:
            before = ids | set(names[:names.index(x["n"])])
            if x.get("same") is not None and x["same"] not in before:
                return False
            if not rows_ok(x.get("related", []), "id") or any(y["id"] not in ids | set(names) or y.get("how") not in HOWS for y in x.get("related", [])):
                return False
        return True
    user = ("【もうある振り返り】\n" + ("\n".join(f"{r['id']}：{r['text']}" for r in known) or "（なし）")
            + "\n\n【新しい候補】\n" + "\n".join(f"{n}：{r['text']}" for n, r in zip(names, fresh)))
    got = {x["n"]: x for x in asker(ASK_SAME, user, ok)}
    texts, out = {r["text"]: r["id"] for r in known}, []
    for n, r in zip(names, fresh):
        same = got[n].get("same") or texts.get(r["text"])
        texts.setdefault(r["text"], n)
        out.append({"same": same, "related": [y for y in got[n].get("related", []) if y["id"] != n]})
    return out


def put(r, row, when, where):


    until = (r.get("made") or {}).get("until")
    side = {"support": "basis", "counter": "counter_at_birth"}.get(row["stance"])
    if side and until and row["origin"]["day"] <= until:
        r[side].append(slim(row | {"found": where}))
    else:
        take_in(r, [row], when, where)


def join(old, new, sigs, now):

    if new["text"] != old["text"] and new["text"] not in [v["text"] for v in old.get("variants", ())]:
        old.setdefault("variants", []).append({"text": new["text"], "at": now})
    known = {key(x) for f in ("basis", "counter_at_birth", "evidence") for x in old.get(f, ())}
    heads = {t[:10] for t in tokens(old.get("read"))}
    added = []
    for stance, rows in (("support", new["basis"]), ("counter", new["counter_at_birth"])):
        for b in rows:
            if key(b) in known:
                continue
            known.add(key(b))
            put(old, b | {"stance": stance}, now, "grow")
            if token(b, "")[:10] not in heads:
                added.append(b)
    old["read"] = seen_now(old.get("read"), added, sigs)


SEED_WHY = ("few_roots", "one_span")


def keep_seeds(seeds, rows, grown):


    for text, held in rows:
        if not any(held <= set(x["held"]) for x in seeds):
            seeds = [x for x in seeds if not set(x["held"]) < held] + [{"text": text, "held": sorted(held)}]
    return [x for x in seeds if not any(set(x["held"]) <= g for g in grown)]


def plant(store, about, fresh, links, table, sigs, made):

    day = made["at"][:10]
    used, by = {r["id"] for r in store["reflections"]}, {r["id"]: r for r in store["reflections"]}
    where, born, joined = {}, [], 0
    for n, (r, link) in enumerate(zip(fresh, links), 1):
        same = where.get(link["same"], link["same"])
        if same:
            join(by[same], r, sigs, made["at"])
            where[f"N{n}"] = same
            joined += 1
            continue
        k = 1
        while f"R-{day}-{k}" in used:
            k += 1
        r = r | {"id": f"R-{day}-{k}", "made": made, "read": seen_now((), table.values(), sigs)}
        used.add(r["id"])
        where[f"N{n}"] = r["id"]
        by[r["id"]] = r
        store["reflections"].append(r)
        born.append(r["id"])
    for n, link in enumerate(links, 1):
        me = where[f"N{n}"]
        have = {x["id"] for x in by[me].get("related", ())}
        for y in link["related"]:
            other = where.get(y["id"], y["id"])
            if other != me and other not in have:
                have.add(other)
                by[me].setdefault("related", []).append({"id": other, "how": y["how"]})
    return born, joined


def sprout(about, items, sigs, store, asker, until, save=None, *, visible):



    table = {f"E{k}": it for k, it in enumerate(sorted(items, key=order), 1)}
    todo = unseen(table, store.get("grown", {}).get(about), sigs)
    report = {"pool": len(table), "spans": len({it["span"] for it in table.values()}), "new": len(todo), "blocks": 0, "blocks_done": 0,
              "proposed": 0, "checked": 0, "unknown_cites": 0, "dropped": {}, "born": 0, "joined": 0, "incomplete": None}
    if not todo or len({x for it in table.values() for x in it["roots"]}) < MIN_ROOTS[about]:
        return report
    heads = {token(it, "")[:10]: e for e, it in table.items()}
    blocks = parts(todo, table, NEW_CHARS)
    report["blocks"] = len(blocks)
    for block in blocks:
        known = [r for r in store["reflections"] if r["about"] == about and visible(r)]
        now_new = set(block)
        head = "【もうある振り返り】\n" + ("\n".join(f"- {r['text']}" for r in known) or "（なし）")
        seeds = [(x["text"], sorted((heads[h] for h in x["held"]), key=lambda e: int(e[1:]))) for x in store.get("seeds", {}).get(about, ())
                 if all(h in heads for h in x["held"])]
        if any(es for _, es in seeds):
            head += "\n\n【まだ裏づけが足りないもの】\n" + "\n".join(f"- {t}（裏づけ：{'、'.join(es)}）" for t, es in seeds if es)
        listing = "\n\n".join(entry(e, table[e], gist=True) for e in block)
        rest = parts([e for e in table if e not in now_new], table, CONTEXT_CHARS) or [[]]
        try:
            got = together(lambda part: asker(ASK_GROW[about], f"{head}\n\n【ほかの記録】\n"
                                              + ("\n\n".join(entry(e, table[e], gist=True) for e in part) or "（なし）")
                                              + f"\n\n【こんど見る記録】\n{listing}", grow_ok), rest)
            cands = [c for g in got for c in g["candidates"]]
            report["proposed"] += len(cands)
            report["unknown_cites"] += sum(e not in table for c in cands for e in c["cites"])
            settled = check_all(about, cands, table, asker)
            report["checked"] += len(settled)
            fresh = [r for r, _, _, _ in settled if r]
            links = compare(known, fresh, asker)
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
            report["incomplete"] = str(error) or type(error).__name__
            return report
        dropped = [{"text": c["text"], "cites": [table[e]["ev"] for e in c["cites"] if e in table], "why": why}
                   for c, (r, why, _, _) in zip(cands, settled) if r is None]
        short = [(text, {token(table[e], "")[:10] for e in held}) for _, why, held, text in settled if why in SEED_WHY and held]
        made = {"at": now_jst(), "until": until, "model": "opus/medium", "grades": GRADE_PROMPT if about == "us" else None,
                "prompt": prompt_sha(ASK_GROW[about], ASK_CHECK, ASK_SCAN, ASK_SAME), "code": CODE_STAMP}
        result = {}

        def change(st):
            born, joined = plant(st, about, json.loads(json.dumps(fresh)), links, table, sigs, made)
            grown = st.setdefault("grown", {})
            grown[about] = seen_now(grown.get(about), [table[e] for e in block], sigs)
            sown = st.setdefault("seeds", {})
            sown[about] = keep_seeds(sown.get(about, []), short, [{token(b, "")[:10] for b in r["basis"]} for r in fresh])
            days = [table[e]["origin"]["day"] for e in block]
            st.setdefault("log", []).append({"at": made["at"], "about": about, "days": [days[0], days[-1]], "new": len(block),
                                             "proposed": len(cands), "born": born, "joined": joined, "dropped": dropped})
            result.update(born=len(born), joined=joined)
        if save:
            store = save(change)
        else:
            change(store)
        report["born"] += result["born"]
        report["joined"] += result["joined"]
        report["blocks_done"] += 1
        for d in dropped:
            report["dropped"][d["why"]] = report["dropped"].get(d["why"], 0) + 1
    return report


def save_store(change):

    with locked(STORE):
        store = load_store()
        change(store)
        _write(STORE, store)
    return store


def last_day():

    return f"{_hk.hikaru_day(datetime.now(_hk.JST)) - timedelta(days=1):%Y-%m-%d}"


def sources(about, cat, since, until):

    want = [e for e in cat["entries"] if e["kind"] == ("judgment" if about == "us" else "footprint") and in_window(e["day"] or "", since, until)]
    return want, _koyori.texts_for(want)


def signatures(items, grades):

    return {key(it): grade_sig(grades[it["ev"][2:]]) if it["ev"].startswith("j:") else rr_key(it["text"]) for it in items}


def grow(about, since=None, until=None, asker=None, cat=None, dry=False, raw=None, ranges=None):


    until = until or last_day()
    cat, raw, ranges = views(cat, raw, ranges)
    want, texts = sources(about, cat, since, until)
    report = {"about": about, "since": since, "until": until, "materials": len(want)}
    if dry:
        grades = load_grades()
        items, skipped = pool(about, cat, texts, grades, since, until, footprint_materials(since, until) if about == "me" else None)
        table = {f"E{k}": it for k, it in enumerate(sorted(items, key=order), 1)}
        sigs, store = signatures(items, grades), load_store()
        todo = unseen(table, store.get("grown", {}).get(about), sigs)
        chars = sum(len(entry(e, it, gist=True)) for e, it in table.items())
        mine = [r for r in store["reflections"] if r["about"] == about]
        to_read = sum(token(it, sigs[key(it)]) not in tokens(r.get("read")) for r in mine for it in items)
        return report | {"pool": len(items), "skipped": skipped, "new": len(todo), "blocks": len(parts(todo, table, NEW_CHARS)), "chars": chars,
                         "reflections": len(mine), "to_read": to_read, "dry": True}
    with locked(RUN):
        memory = Memory(asker or ask, tag=about)
        problems = []
        if about == "us":
            graded = grade(cat, texts, since, until, memory)
            report["grade"] = {k: graded[k] for k in ("asked", "graded", "missing", "reread_unread")}
            if graded["limited"]:
                return report | memory.summary() | {"incomplete": [f"分ける：上限（{graded['missing']} 件が残った）"]}
            if graded["missing"] or graded["reread_unread"]:
                problems.append(f"分けられなかった判が {graded['missing'] + graded['reread_unread']} 件")
        grades = load_grades()
        rr = rereads() if about == "us" else None
        items, skipped = pool(about, cat, texts, grades, since, until, footprint_materials(since, until) if about == "me" else None, rr=rr)
        sigs = signatures(items, grades)
        report["skipped"] = skipped
        if skipped.get("no_text"):
            problems.append(f"中身の読めなかったよりどころが {skipped['no_text']} 件")
        seen = text_visible(raw, ranges)
        read = read_new(about, items, sigs, gone_from(want, grades, rr) if about == "us" else set(), memory, visible=seen)
        report["read"] = {"reflections": len(read), "related": sum(v.get("related", 0) for v in read.values()),
                          "evidence": sum(v.get("evidence", 0) for v in read.values()), "failed": sum("failure" in v for v in read.values())}
        if report["read"]["failed"]:
            problems.append(f"新しいよりどころを読めなかった振り返りが {report['read']['failed']} 件")
        if memory.limited:
            return report | memory.summary() | {"incomplete": problems + [f"上限：{memory.limited}"]}
        if about == "us" and graded["missing"]:
            return report | memory.summary() | {"incomplete": problems + ["分け終えていない判があるので、候補は探さなかった"]}
        grown = sprout(about, items, sigs, load_store(), memory, until, save_store, visible=seen)
        if grown["incomplete"]:
            problems.append(f"候補：{grown.pop('incomplete')}")
        else:
            del grown["incomplete"]
        if not problems:
            memory.clear()
        return report | grown | memory.summary() | {"incomplete": problems}


REVIEW_BATCH = 8
NOT_YET = ("no_text", "ungraded", "out_of_window")


def raw_catalog():

    if PLACE is None:
        return _koyori.load()
    sig = _koyori.signature()
    cat = read_rebuildable_json(_koyori.CATALOG)
    return cat if _koyori._fresh(cat, sig) else _koyori.build(sig)


def old_root(b):

    o = b.get("origin") or {}
    if b["ev"].startswith("j:"):
        return f"j@{o['sid']}@{o['at']}" if o.get("sid") and o.get("at") else None
    return b["ev"]


def review_key(r):

    return prompt_sha("review", r["id"], r["text"])


def review(about, source, since=None, until=None, asker=None, cat=None, raw=None, ranges=None):



    import _ayame_rank as R
    import _taguri_guard
    until = until or last_day()
    src = Path(source).expanduser().resolve()
    if src == PLACE or src.is_relative_to(_hk.ROOT.resolve()) or (src / STORE.name).resolve() == STORE.resolve():
        raise ValueError("確かめ直す前の候補は、書く置き場所でもひかるの中でもない、試しのフォルダから読む")
    old = read_protected_json(src / STORE.name)
    olds = [r for r in old.get("reflections", ()) if r.get("about") == about]
    mark = prompt_sha(src.name, *sorted(review_key(r) for r in olds))
    ranges = _taguri_guard.ranges_now() if ranges is None else ranges
    if cat is None:
        raw = raw if raw is not None else raw_catalog()
        cat = _taguri_guard.catalog_view(raw, ranges)
    raw = raw if raw is not None else cat
    report = {"about": about, "source": src.name, "since": since, "until": until, "old": len(olds)}
    with locked(RUN):
        state = load_store().get("review", {}).get(about)
        if state and state.get("mark") != mark:
            raise ValueError(f"{about}：前に確かめ直したのは、ちがう前の候補（{state.get('source')}）")
        done = (state or {}).get("done", {})
        if all(review_key(r) in done for r in olds):
            return report | {"reviewed": len(done), "unfinished": 0, "incomplete": []}
        memory = Memory(asker or ask, tag="review-" + about)
        problems = []
        want, texts = sources(about, cat, None, until)
        if about == "us":
            graded = grade(cat, texts, None, until, memory)
            report["grade"] = {k: graded[k] for k in ("asked", "graded", "missing", "reread_unread")}
            if graded["limited"]:
                return report | memory.summary() | {"incomplete": [f"分ける：上限（{graded['missing']} 件が残った）"]}
            if graded["missing"] or graded["reread_unread"]:
                problems.append(f"分けられなかった判が {graded['missing'] + graded['reread_unread']} 件")
            if graded["missing"]:
                return report | memory.summary() | {"incomplete": problems + ["分け終えていない判があるので、確かめ直さなかった"]}
        grades = load_grades()
        rr = rereads() if about == "us" else None
        mats = footprint_materials(None, until) if about == "me" else None
        everything, _ = pool(about, cat, texts, grades, None, until, mats, rr=rr)
        by_root, by_ev = {}, {}
        for it in everything:
            by_root.setdefault(it["roots"][0], []).append(it)
            by_ev.setdefault(it["ev"], []).append(it)

        def why_lost(b):

            o, j = b.get("origin") or {}, b["ev"].startswith("j:")

            def match(e):
                if e["kind"] != ("judgment" if j else "footprint"):
                    return False
                if j:
                    return e["sha"] == b["ev"][2:] or bool(o.get("sid") and e.get("sid") == o["sid"] and e.get("at") == o.get("at"))
                return e.get("day") == o.get("day") and e.get("koma") == o.get("koma") and e.get("at") == o.get("at")
            if not any(match(e) for e in raw["entries"]):
                return "missing"
            seen = [e for e in cat["entries"] if match(e)]
            if not seen:
                return "excluded"
            if all((e["day"] or "") > until for e in seen):
                return "out_of_window"
            ts = _koyori.texts_for(seen) if any(e["sha"] not in texts for e in seen) else texts
            for e in seen:
                _, sk = pool(about, {"entries": [e]}, ts, grades, None, until, mats, rr=rr)
                for w in sk:
                    return "withdrawn" if w in ("unknown", "not_dialogue") else w
            return "ambiguous"

        def align(b):
            root = old_root(b)
            hits = by_root.get(root, []) if root else []
            if len(hits) > 1:
                hits = [it for it in hits if it["ev"] == b["ev"]]
                if len(hits) != 1:
                    return None, "ambiguous"
            if not hits:
                hits = by_ev.get(b["ev"], [])
                if len(hits) > 1:
                    return None, "ambiguous"
            return (hits[0], None) if hits else (None, why_lost(b))

        seen = text_visible(raw, ranges)
        plans, scope = [], {key(it): it for it in everything if in_window(it["origin"]["day"], since, until)}
        for r in olds:
            orig = [b for b in r.get("basis", ()) if not b.get("found")]
            got, lost = [], {}
            for b in orig:
                it, why = align(b)
                if it is None:
                    lost[why] = lost.get(why, 0) + 1
                elif key(it) not in {key(x) for x in got}:
                    got.append(it)
            hidden = not seen(r) or "excluded" in lost
            for it in got:
                scope.setdefault(key(it), it)
            plans.append({"r": r, "items": got, "lost": lost, "hidden": hidden})
        table = {f"E{k}": it for k, it in enumerate(sorted(scope.values(), key=order), 1)}
        label = {key(it): e for e, it in table.items()}
        sigs = signatures(list(table.values()), grades)
        left = [p for p in plans if review_key(p["r"]) not in done]
        wait = [p for p in left if not p["hidden"] and any(w in p["lost"] for w in NOT_YET)]
        if wait:
            problems.append(f"引用した材料がいま揃わない候補が {len(wait)} 件（しるしをつけていない。揃ったら、もう一度）")
            left = [p for p in left if p not in wait]
        report |= {"pool": len(table), "left": len(left), "batches": 0}
        made = {"at": now_jst(), "until": until, "model": "opus/medium", "grades": GRADE_PROMPT if about == "us" else None,
                "prompt": prompt_sha(ASK_CHECK, ASK_SCAN, ASK_SAME), "code": CODE_STAMP, "review": src.name}
        for a in range(0, len(left), REVIEW_BATCH):
            batch = left[a:a + REVIEW_BATCH]
            asked = [p for p in batch if not p["hidden"]]
            cands = [{"text": p["r"]["text"], "cites": [label[key(it)] for it in p["items"]]} for p in asked]
            try:
                settled = check_all(about, cands, table, memory) if cands else []
                fresh = [x for x, _, _, _ in settled if x]
                links = compare([r for r in load_store()["reflections"] if r["about"] == about and seen(r)], fresh, memory)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
                problems.append(f"確かめ：{error}" if str(error) else type(error).__name__)
                break
            short = [(text, {token(table[e], "")[:10] for e in held}) for _, why, held, text in settled if why in SEED_WHY and held]
            rows, k = {}, 0
            for p, (x, why, held, text) in zip(asked, settled):
                row = {"why": why, "cites": len(p["items"]), "held": len(held), "lost": p["lost"],
                       "revised": text.strip() != p["r"]["text"].strip()}
                if x is None:
                    row["outcome"] = "seed" if why in SEED_WHY and held else "dropped"
                else:
                    row["outcome"] = "joined" if links[k]["same"] else "born"
                    row["n"] = k
                    k += 1
                rows[review_key(p["r"])] = row
            for p in batch:
                if p["hidden"]:
                    rows[review_key(p["r"])] = {"why": "excluded", "outcome": "dropped", "cites": len(p["items"]), "held": 0,
                                                "lost": p["lost"], "revised": False}

            def change(st, rows=rows, fresh=fresh, links=links, short=short):
                born, joined = plant(st, about, json.loads(json.dumps(fresh)), links, table, sigs, made)
                born = iter(born)
                for row in rows.values():
                    if row.get("outcome") == "born":
                        row["id"] = next(born)
                    row.pop("n", None)
                    row["at"] = made["at"]
                sown = st.setdefault("seeds", {})
                sown[about] = keep_seeds(sown.get(about, []), short, [{token(b, "")[:10] for b in x["basis"]} for x in fresh])
                rv = st.setdefault("review", {}).setdefault(about, {"mark": mark, "source": src.name, "done": {}})
                rv["done"].update(rows)
                st.setdefault("log", []).append({"at": made["at"], "about": about, "review": src.name, "old": len(batch),
                                                 "born": len(fresh) - joined, "joined": joined,
                                                 "seeded": sum(r["outcome"] == "seed" for r in rows.values()),
                                                 "dropped": sum(r["outcome"] == "dropped" for r in rows.values())})
            save_store(change)
            report["batches"] += 1
        store = load_store()
        rows = list(store.get("review", {}).get(about, {}).get("done", {}).values())
        count = lambda f: {v: sum(r.get(f) == v for r in rows) for v in sorted({r.get(f) for r in rows if r.get(f)})}
        lost = {}
        for r in rows:
            for w, n in r.get("lost", {}).items():
                lost[w] = lost.get(w, 0) + n
        report |= {"reviewed": len(rows), "unfinished": len(olds) - len(rows), "outcome": count("outcome"),
                   "why": {w: n for w, n in count("why").items()}, "revised": sum(bool(r.get("revised")) for r in rows),
                   "cites_lost": lost, "candidates_with_lost": sum(bool(r.get("lost")) for r in rows),
                   "reflections": sum(r["about"] == about for r in store["reflections"]),
                   "seeds": len(store.get("seeds", {}).get(about, ())), "grown": len(store.get("grown", {}).get(about, ()))}
        if not problems and len(rows) == len(olds):
            memory.clear()
        return report | memory.summary() | {"incomplete": problems if problems or len(rows) == len(olds) else
                                            problems + [f"{len(olds) - len(rows)} 件が済んでいない"]}


def record(r, item, stance, note, when, where, trigger=None, derived=None):



    derived = derived or {}
    roots = derived.get(item["ev"], item["roots"]) if item else []
    is_derived = bool(item and item["ev"] in derived)
    if item is None or stance in (None, TOUCH) or (is_derived and stance == "support"):
        r["surfaced"].append({"at": when, "where": where, "trigger": trigger, "via": item["ev"] if item else None,
                              "roots": item["roots"] if item else [], "derived": is_derived})
        return
    if stance not in STANCES:
        raise ValueError(stance)
    r["evidence"].append({"at": when, "ev": item["ev"], "roots": roots, "span": item["span"], "origin": item["origin"],
                          "stance": stance, "note": note, "where": where, "derived": is_derived})


def standing(r):



    born = {x for b in r.get("basis", ()) for x in b["roots"]}
    born_counter = {x for c in r.get("counter_at_birth", ()) for x in c["roots"]}

    def keys(ev):
        return {("derived", ev["ev"])} if ev.get("derived") else set(ev["roots"]) - born
    by = {s: set().union(*[keys(ev) for ev in r.get("evidence", ()) if ev["stance"] == s]) for s in STANCES}
    support = len(born) + len(by["support"])
    counter = len(born_counter | by["counter"])
    days = ({b["origin"]["day"] for b in r.get("basis", ())}
            | {ev["origin"]["day"] for ev in r.get("evidence", ()) if ev["stance"] == "support" and not ev.get("derived")})
    if len(by["revise"]) >= 3 and len(by["revise"]) >= len(by["support"]):
        steady = "書き直し待ち"
    elif counter >= support:
        steady = "あやふや"
    elif len(days) >= STEADY_DAYS and counter * 4 < support and len(by["revise"]) < support:
        steady = "しっかり"
    else:
        steady = "まだ定まらない"
    return {"roots_at_birth": len(born), "counter_at_birth": len(born_counter), "new_support": len(by["support"]),
            "new_counter": len(by["counter"] - born_counter), "revise": len(by["revise"]),
            "surfaced": len(r.get("surfaced", ())), "support_days": len(days), "steady": steady}


def note_surfaced(rid, trigger, where="live"):

    with locked(STORE):
        store = load_store()
        r = next(x for x in store["reflections"] if x["id"] == rid)
        record(r, None, None, "", now_jst(), where, trigger)
        _write(STORE, store)


def read_batch(jobs, memory):



    units, mine = {}, {}
    for r, items in jobs:
        for it in items:
            k = "u:" + prompt_sha(ASK_STANCE, r["id"], r["text"], it["ev"], *it["roots"], entry("", it))
            units[k] = (r, it)
            mine.setdefault(r["id"], []).append(k)

    def chop(items):
        out, size = [], 0
        for it in items:
            n = len(entry("E00", it)) + 2
            if not out or size + n > CONTEXT_CHARS:
                out.append([])
                size = 0
            out[-1].append(it)
            size += n
        return out

    def job(rids, part, by):
        refl = {f"R{n}": units[by[rid][0]][0] for n, rid in enumerate(rids, 1)}
        table = {f"E{n}": it for n, it in enumerate(part, 1)}
        where = {(units[k][0]["id"], key(units[k][1])): k for rid in rids for k in by[rid]}
        user = ("【振り返り】\n" + "\n".join(f"{n}：{r['text']}" for n, r in refl.items())
                + "\n\n【記録】\n" + "\n\n".join(entry(e, it) for e, it in table.items()))

        def read(got):
            res = {}
            for n, x in answers(got, refl, "r").items():
                rows = x.get("rows")
                if (x.get("done") is not True or not rows_ok(rows) or len({y["e"] for y in rows}) != len(rows)
                        or any(y["e"] not in table or y.get("stance") not in (*STANCES, TOUCH, "none") for y in rows)):
                    continue
                said = {y["e"]: y for y in rows}
                for e, it in table.items():
                    y = said.get(e) or {"stance": "none"}
                    res[where[(refl[n]["id"], key(it))]] = {"stance": y["stance"], "why": str(y.get("why") or "")}
            return res
        return user, read

    def make(keys):
        by, groups, out = {}, {}, []
        for k in keys:
            by.setdefault(units[k][0]["id"], []).append(k)
        for rid, ks in by.items():
            groups.setdefault(tuple(sorted(key(units[k][1]) for k in ks)), []).append(rid)
        for rids in groups.values():
            items = sorted({key(units[k][1]): units[k][1] for k in by[rids[0]]}.values(), key=order)
            for part in chop(items):
                out += [job(rids[a:a + READ_GROUP], part, by) for a in range(0, len(rids), READ_GROUP)]
        return out
    got, _, why, limited = run_units(memory, ASK_STANCE, units, make)
    result = {}
    for r, items in jobs:
        ks = mine.get(r["id"], [])
        if any(k not in got for k in ks):
            result[r["id"]] = {"failure": f"Unfinished: {why or '済んでいない'}"}
            continue
        result[r["id"]] = [{f: units[k][1][f] for f in ("ev", "roots", "span", "origin")} | {"stance": got[k]["stance"], "note": got[k]["why"]}
                           for k in ks if got[k]["stance"] != "none"]
    return result, limited


def key(it):
    return (it["ev"], tuple(it["roots"]))


def take_in(r, rows, when, where):


    for row in rows:
        record(r, row, None, row["note"], row["origin"].get("at") or when, where, {"ev": row["ev"], "stance": row["stance"]})
        if row["stance"] in STANCES:
            record(r, row, row["stance"], row["note"], row["origin"].get("at") or when, where)


def grade_sig(row):

    return rr_key(json.dumps([row.get(k) for k in ("p", "c", "r", "grade", "clear")], ensure_ascii=False))


def gone_from(want, grades, rr):

    return {("j:" + e["sha"], (f"j@{e['sid']}@{e['at']}" if e.get("sid") and e.get("at") else "j:" + e["sha"],))
            for e in want if valid_grade(grades.get(e["sha"]), e, rr) and grades[e["sha"]]["grade"] not in GRADE_OK}


def read_new(about, items, sigs, gone, asker, *, visible):



    todo = []
    for r in load_store()["reflections"]:
        if r["about"] != about:
            continue
        have = tokens(r.get("read"))
        new = [it for it in items if token(it, sigs[key(it)]) not in have] if visible(r) else []
        drop = gone & ({key(x) for side in ("basis", "counter_at_birth", "evidence") for x in r.get(side, ())}
                       | {(x.get("via"), tuple(x.get("roots") or ())) for x in r.get("surfaced", ())})
        if new or drop:
            todo.append((r, new, drop))
    read, _ = read_batch([(r, new) for r, new, _ in todo if new], asker)
    todo = {r["id"]: (new, read[r["id"]] if new else [], drop) for r, new, drop in todo}
    now, report = now_jst(), {}

    def change(store):
        for r in store["reflections"]:
            if r["id"] not in todo:
                continue
            new, got, drop = todo[r["id"]]
            if not isinstance(got, list):
                report[r["id"]] = got
                continue
            again = {key(it) for it in new} | drop
            r["surfaced"] = [x for x in r["surfaced"] if (x.get("via"), tuple(x.get("roots") or ())) not in again]
            r["evidence"] = [x for x in r["evidence"] if key(x) not in again]
            for side in ("basis", "counter_at_birth"):
                out = [x for x in r.get(side, ()) if key(x) in again]
                if out:
                    r[side] = [x for x in r[side] if key(x) not in again]
                    r.setdefault("withdrawn", []).extend(x | {"from": side, "at": now} for x in out)
            for row in got:
                put(r, row, now, "morning")
            lost = {token({"ev": ev, "roots": list(roots)}, "")[:10] for ev, roots in drop}
            r["read"] = [t for t in seen_now(r.get("read"), new, sigs) if t[:10] not in lost]
            report[r["id"]] = {"read": len(new), "related": len(got),
                               "evidence": sum(x["stance"] in STANCES for x in got), "dropped": len(drop)}
    if any(isinstance(got, list) for _, got, _ in todo.values()):
        save_store(change)
    else:
        report = {rid: got for rid, (_, got, _) in todo.items()}
    return report


def read_day(day, asker=None, cat=None, raw=None, ranges=None):



    cat, raw, ranges = views(cat, raw, ranges)
    want = [e for e in cat["entries"] if e["kind"] == "judgment" and e["day"] == day]
    texts = _koyori.texts_for(want)
    with locked(RUN):
        memory = Memory(asker or ask, tag="read")
        graded = grade(cat, texts, day, day, memory)
        grades = load_grades()
        rr = rereads()
        items, skipped = pool("us", cat, texts, grades, day, day, rr=rr)
        report = read_new("us", items, signatures(items, grades), gone_from(want, grades, rr), memory,
                          visible=text_visible(raw, ranges))
        complete = (not graded.get("limited") and not graded.get("missing") and not graded.get("reread_unread")
                    and not skipped.get("ungraded") and not skipped.get("no_text") and not memory.limited
                    and not any(isinstance(v, dict) and "failure" in v for v in report.values()))
        if complete:
            memory.clear()
    return {"day": day, "items": len(items), "by": report, "grade": graded, "skipped": skipped, "complete": complete} | memory.summary()


def fill_ledgers(born, oracle):

    refl = json.loads(json.dumps(born))
    for r in refl:
        if isinstance(oracle.get(r["id"]), list):
            take_in(r, oracle[r["id"]], None, "replay")
    return refl


def replay(grow_window, check_window, asker=None, cat=None, reuse=False, raw=None, ranges=None):



    asker = asker or ask
    cat, raw, ranges = views(cat, raw, ranges)
    (g0, g1), (c0, c1) = grow_window, check_window
    if not g1 < c0:
        raise ValueError("育てる期間は、確かめる期間より前に終わること")
    if reuse:
        old = _read(REPLAY, None)
        if not old or old["grow"] != list(grow_window) or old["check"] != list(check_window):
            raise ValueError(f"{REPLAY}: grow/check windows do not match the requested replay")
        born, oracle, grow_explain, later_n, later_skipped = (old["born"], old["oracle"], old["grow_explain"],
                                                              old["check_pool"], old["check_skipped"])
    else:
        texts = _koyori.texts_for([e for e in cat["entries"] if e["kind"] == "judgment"])
        grades = load_grades()
        rr = rereads()
        items, skipped = pool("us", cat, texts, grades, g0, g1, reread=False, rr=rr)
        store = {"version": 1, "reflections": []}
        memory = Memory(asker, keep=False)
        grow_explain = sprout("us", items, signatures(items, grades), store, memory, g1,
                              visible=text_visible(raw, ranges)) | {"skipped": skipped}
        if grow_explain["incomplete"]:
            raise RuntimeError(f"replay grow: {grow_explain['incomplete']}")
        born = store["reflections"]
        names = {r["id"]: f"P-{k}" for k, r in enumerate(born, 1)}
        for r in born:
            r["id"] = names[r["id"]]
            r["related"] = [x | {"id": names[x["id"]]} for x in r.get("related", ())]
        later, later_skipped = pool("us", cat, texts, grades, c0, c1, rr=rr)
        later_n = len(later)
        oracle = read_batch([(r, later) for r in born], memory)[0] if later else {r["id"]: [] for r in born}
        if memory.limited:
            raise Limited(memory.limited)
    refl = fill_ledgers(born, oracle)
    result = {"made_at": now_jst(), "code": CODE_STAMP,
              "grow": list(grow_window), "check": list(check_window), "grow_explain": grow_explain,
              "check_pool": later_n, "check_skipped": later_skipped, "born": born, "oracle": oracle,
              "reflections": refl, "standing": {r["id"]: standing(r) for r in refl}}
    with locked(REPLAY):
        _write(REPLAY, result)
    return result


def describe(r):
    s = standing(r)
    lines = [f"{r['id']}（{r['about']}）{r['text']}",
             f"  生まれたときの根 {s['roots_at_birth']}、反例 {s['counter_at_birth']}。"
             f"浮かんだ {s['surfaced']}。あとの裏づけ {s['new_support']}、反例 {s['new_counter']}、直し {s['revise']}。"
             + f"裏づけのあった日 {s['support_days']}。{s['steady']}。"]
    for v in r.get("variants", ()):
        lines.append(f"    ほかの言い方：{v['text']}")
    for x in r.get("related", ()):
        lines.append(f"    つながり：{x['id']}（{x['how']}）")
    for b in r.get("basis", ()):
        o = b["origin"]
        lines.append(f"    裏づけ {o['day']} {o.get('sid') or ''} {o.get('line') or o.get('koma')}：{b['note']}")
    for c in r.get("counter_at_birth", ()):
        lines.append(f"    反例 {c['origin']['day']}：{c['note']}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="あやめ：振り返り")
    place = argparse.ArgumentParser(add_help=False)
    place.add_argument("--place", help="試しの置き場所（ひかるの外のフォルダ）。書くものは全部そこへ行く")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grade", parents=[place])
    g.add_argument("--since")
    g.add_argument("--until")
    w = sub.add_parser("grow", parents=[place], help="新しいよりどころから育てる")
    w.add_argument("--about", choices=("us", "me", "both"), required=True)
    w.add_argument("--since")
    w.add_argument("--until")
    w.add_argument("--dry", action="store_true", help="頼まず、書かず、どれだけあるかだけ見る")
    r = sub.add_parser("replay", parents=[place])
    r.add_argument("--grow", required=True)
    r.add_argument("--check", required=True)
    r.add_argument("--reuse", action="store_true", help="前のさかのぼりの振り返りと向きを使い、線だけ変えて見る")
    v = sub.add_parser("review", parents=[place], help="試しの置き場所に残った前の候補を、いまの門で確かめ直す（一度きり）")
    v.add_argument("--about", choices=("us", "me"), required=True)
    v.add_argument("--from", dest="source", required=True, help="前の候補のある置き場所（ayame.json.b64 のあるフォルダ。読むだけ）")
    v.add_argument("--since", help="確かめで反例とほかの裏づけを探す期間の始まり（前の候補が生まれた期間の始まり）")
    v.add_argument("--until")
    d = sub.add_parser("read", parents=[place], help="その日の新しい判を、振り返りに照らして読む")
    d.add_argument("--day", required=True)
    s = sub.add_parser("show", parents=[place])
    s.add_argument("--replay", action="store_true")
    a = ap.parse_args()
    if a.place:
        isolate(a.place)
    if a.cmd == "grade":
        with locked(RUN):
            memory = Memory(ask, tag="grade")
            got = grade(since=a.since, until=a.until, asker=memory)
            if not got["missing"] and not got["limited"]:
                memory.clear()
        print(json.dumps(got | memory.summary(), ensure_ascii=False, indent=1))
    elif a.cmd == "grow":
        left = []
        for about in ("us", "me") if a.about == "both" else (a.about,):
            got = grow(about, a.since, a.until, dry=a.dry)
            print(json.dumps(got, ensure_ascii=False))
            left += [f"{about}：{x}" for x in got.get("incomplete", ())]
            if got.get("limited"):
                left.append("上限にかかったので、ここで止めた（次に同じように動かせば、残りから）")
                break
        if left:
            sys.exit("済んでいないところがある（もう一度同じように動かせば、残りだけ頼む）：" + "／".join(left))
    elif a.cmd == "review":
        got = review(a.about, a.source, a.since, a.until)
        print(json.dumps(got, ensure_ascii=False))
        if got.get("incomplete"):
            sys.exit("済んでいないところがある（もう一度同じように動かせば、残りだけ頼む）：" + "／".join(got["incomplete"]))
    elif a.cmd == "replay":
        got = replay(tuple(a.grow.split(":")), tuple(a.check.split(":")), reuse=a.reuse)
        print(json.dumps({k: got[k] for k in ("grow_explain", "check_pool", "check_skipped")}, ensure_ascii=False))
        print_replay(got)
    elif a.cmd == "read":
        print(json.dumps(read_day(a.day), ensure_ascii=False, indent=1))
    elif a.cmd == "show":
        if a.replay:
            print_replay(_read(REPLAY, None) or {"reflections": [], "oracle": {}})
        else:
            for x in load_store()["reflections"]:
                print(describe(x))


def print_replay(got):
    print(f"あとの時期の判 {got.get('check_pool')}")
    for x in got["reflections"]:
        print(describe(x))
        if not isinstance(got["oracle"].get(x["id"]), list):
            print(f"  あとの時期の判を読めなかった（{got['oracle'][x['id']].get('failure')}）")


if __name__ == "__main__":
    run_cli(main)
