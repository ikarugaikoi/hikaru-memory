#!/usr/bin/env python3


import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _tool_data import read_protected_text
import _taguri_guard as guard
import _taguri_revision as revision
import _taguri_state as state

FILL_EVERY = 1200


def conversation_context(transcript, prompt):
    snapshot = guard.current(transcript, prompt)
    return (True, []) if snapshot is None else (False, snapshot[1])


def unrecorded(transcript, prompt):
    return conversation_context(transcript, prompt)[0]


def recent_talk(transcript, prompt, n):

    return conversation_context(transcript, prompt)[1][-n:] if n > 0 else []


def deliver_line(c, ranges=()):

    who = "わたし" if c.get("who") == "Claude" else "ユーザー" if c.get("who") == "ふ" else "記録"
    try:
        import _tomonari_koe

        mark = _tomonari_koe.layer0_mark_for(c["snippet"], _tomonari_koe.layer0(ranges))
    except Exception:
        mark = ""
    note = ("\n" + c["revision"] + "\n") if c.get("revision") else ""
    return (f"前に「{c['alias']}」が出てきたところ（{c['day']}・{who}）：「{c['snippet']}」{mark}{note}"
            "（手もとに置くだけ。使っても使わなくてもいい。どこから来たかは話に出さない）")


@dataclass(frozen=True)
class RecallPlan:
    rebuild: bool
    available: bool
    recent: list[str]
    cutoff: datetime | None


def plan_recall(cat, sig, talk, recent):
    import _koyori
    available = isinstance(cat, dict) and _koyori._fresh(cat, sig)
    selected = talk[-recent:]
    return RecallPlan(not available, available,
                      [m["text"] for m in selected], selected[0]["t"] if selected else None)


def fill_needed(cat, rows, kinds):
    return isinstance(cat, dict) and any(e["sha"] not in rows for e in cat["entries"] if e["kind"] in kinds)


def launch_later(stamp, interval, needed):
    try:
        modified = stamp.stat().st_mtime
    except FileNotFoundError:
        pass
    else:
        if time.time() - modified < interval:
            return
    if not needed():
        return
    stamp.touch()
    subprocess.Popen([sys.executable, "-B", str(HERE / "_koyori.py")], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def rebuild_later():

    import _koyori
    launch_later(_koyori.DIR / ".rebuild.stamp", 60, lambda: True)


def fill_later(cat):

    import _embed
    import _koyori
    launch_later(_koyori.DIR / ".fill.stamp", FILL_EVERY,
                 lambda: fill_needed(cat, _embed.Index().rows, _koyori.OWN_INDEX_KINDS))


def delivery(candidate, ranges=()):
    return {"suppressOutput": True, "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "additionalContext": deliver_line(candidate, ranges)}}


def failed(events, notes, route, reason):

    events.append((route, reason))
    if notes.get("trace") is not None:
        cls, _, tb = sys.exc_info()
        kind = cls.__name__ if cls and cls.__module__ == "builtins" else "Exception"
        frames = []
        while tb:
            code = tb.tb_frame.f_code
            file = Path(code.co_filename)
            if file.parent == HERE and file.name.endswith(".py"):
                frames.append(f"{file.name}:{tb.tb_lineno} {code.co_name}")
            tb = tb.tb_next
        notes["trace"].append(f"[{route}.{reason}] {kind} " + " -> ".join(frames[-12:]))


def yuugao_prepare(prompt, session, plan, cat, ytext, ranges, events, notes, *, preview=False):

    import _yuugao_find as yf
    import _taguri
    if preview:
        events.append(("yuugao", "lexical_preview"))
        return []
    if not yf.DELIVER.is_file():
        events.append(("yuugao", "disabled"))
        return []
    why = yf.quiet(prompt)
    if why:
        events.append(("yuugao", why))
        return []
    if not session and not preview:
        events.append(("yuugao", "no_session"))
        return []
    st, run = yf.ready(cat, ytext, ranges)
    if st != "ok":
        events.append(("yuugao", st))
    if (st != "ok" or run.meta.get("skipped_seed_unembedded")) and not preview:

        try:
            yf.build_later()
        except Exception:
            events.append(("yuugao", "rebuild_failed"))
    if st != "ok":
        return []
    qvec = _taguri.query_vector(prompt)
    notes["qvec"] = qvec
    if qvec is None:
        events.append(("yuugao", "cold"))
        return []
    mode = yf.mode_now()
    top = [run.entries[int(n)]["title"] for n in run.order(qvec, mode)[:yf.K]]
    since = (plan.cutoff.timestamp() if plan.cutoff else time.time() - 1800)
    sent = state.yuugao_recent(session, top, since) if session and not preview else set()
    items = yf.offer(run, qvec, mode, drop=sent)
    events.append(("yuugao", "ranked" if items else "all_filtered"))
    return items


class Changed(Exception):
    pass


def yuugao_block(items, thing=None):
    import _yuugao_find as yf
    rest = [it for it in items if it["title"] != thing]
    return rest, (yf.offer_block(rest) if rest else "")


def timeline(prompt, session, plan, cat, texts, files, ix, valid, ranges, events, *, preview=False, notes=None,
             addon=(), extra="", extra_check=None):
    import _taguri
    import _koyori
    result = _taguri.timeline(prompt, plan.recent, cutoff=plan.cutoff, catalog=cat, texts=texts)
    if result["kind"] != "offer":
        events.append(("timeline", result.get("checked", {}).get("why", "failed")))
        return ""
    events.append(("timeline", "candidate"))
    if not (_koyori.DIR / "deliver.on").is_file() and not preview:
        events.append(("timeline", "disabled"))
        return ""
    candidate = result["candidates"][0]
    entry = revision.source_of(candidate, cat)
    note, revisions = revision.correction(ix, entry, files, candidate["thing"], ranges)
    if note:
        events.append(("timeline", "annotated"))
    line = delivery({**candidate, "revision": note}, ranges)
    base = line["hookSpecificOutput"]["additionalContext"]
    shown_geo, block = yuugao_block(addon, candidate["thing"]) if addon else ([], "")
    if preview:
        if block:
            line["hookSpecificOutput"]["additionalContext"] += "\n\n" + block
        if notes is not None:
            notes["yuugao_previewed"] = True
        return base
    flushed = False

    def emit():
        nonlocal flushed
        with_extra = bool(extra) and (extra_check is None or extra_check())
        if extra and not with_extra:
            events.append(("ayame", "changed"))
        import _yuugao_find as yf
        with_geo = bool(block) and yf.DELIVER.is_file()
        if not (valid() and (_koyori.DIR / "deliver.on").is_file()):
            raise Changed()
        payload = json.dumps({**line, "hookSpecificOutput": {**line["hookSpecificOutput"], "additionalContext":
                              line["hookSpecificOutput"]["additionalContext"] + ("\n\n" + block if with_geo else "")
                              + ("\n\n" + extra if with_extra else "")}}, ensure_ascii=False)
        print(payload, flush=True)
        flushed = True
        if notes is not None:
            notes["printed"] = True
            notes["yuugao_shown"] = shown_geo if with_geo else []
            notes["ayame_shown"] = with_extra

    try:
        emitted = state.once(session, state.location(entry, revisions), emit,
                             lambda: valid() and (_koyori.DIR / "deliver.on").is_file())
    except Changed:
        events.append(("timeline", "changed"))
        return ""
    except Exception:
        if flushed:
            # The database cannot roll back stdout. Do not retry, or count a
            # shadow candidate as an addition to a turn with no output.
            events.append(("timeline", "commit_uncertain"))
            return base
        events.append(("timeline", "output_failed"))
        return ""
    if emitted and notes is not None:
        # Only the post-commit branch. Preview, duplicate and ambiguous commit are not emissions here.
        notes["emitted_source"] = entry
    return base if emitted else ""


def yuugao_deliver(geo, sent, session, valid, events, notes, *, preview=False, extra="", extra_check=None):

    shown = notes.get("yuugao_shown")
    if notes.get("printed"):
        if shown:
            events.append(("yuugao", "with_timeline"))
    elif preview:
        return sent if notes.get("yuugao_previewed") else (sent + "\n\n" if sent else "") + yuugao_block(geo)[1]
    elif valid():
        if extra and extra_check is not None and not extra_check():
            events.append(("ayame", "changed"))
            extra = ""
        import _yuugao_find as yf
        if not (valid() and yf.DELIVER.is_file()):
            events.append(("yuugao", "changed"))
            return sent
        text = yuugao_block(geo)[1] + ("\n\n" + extra if extra else "")
        payload = json.dumps({"suppressOutput": True, "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": text}}, ensure_ascii=False)
        try:
            print(payload, flush=True)
        except Exception:
            events.append(("yuugao", "output_failed"))
            return sent
        notes["printed"] = True
        notes["ayame_shown"] = bool(extra)
        shown = geo
        events.append(("yuugao", "emitted"))
        sent = yuugao_block(geo)[1]
    if shown and not preview:
        try:
            state.yuugao_mark(session, [it["title"] for it in shown])
        except Exception:
            events.append(("yuugao", "mark_failed"))
    return sent


def ayame_prepare(prompt, session, plan, view, ranges, data, events, notes, *, raw, preview=False):


    import _ayame_recall as ar
    mode = ar.mode_now()
    if mode == "off":
        events.append(("ayame", "disabled"))
        return None
    if preview:
        events.append(("ayame", "lexical_preview"))
        return None
    if not session:
        events.append(("ayame", "no_session"))
        return None
    import _jidou
    if _jidou.automated(prompt):
        events.append(("ayame", "automated"))
        return None


    at = data.get("source_at")
    if at is None:
        events.append(("ayame", "unverified"))
        at = data["clock"]
    import _hk
    import _taguri
    import _yuugao_find as yf
    store = ar.read_store()
    cur = ar.current()
    st, found = ar.ready("us", view, list(ranges), store, as_of=at, raw=raw)
    if ar.current() != cur:
        events.append(("ayame", "changed"))
        return None
    if st in ("no_index", "damaged", "partial", "stale"):
        try:
            ar.build_later()
        except Exception:
            events.append(("ayame", "rebuild_failed"))
    events.append(("ayame", st if st != "ok" else "observed"))
    if st not in ("ok", "partial"):
        return None
    if "qvec" in notes:
        qvec = notes["qvec"]
    else:
        qvec = _taguri.query_vector(prompt)
        notes["qvec"] = qvec
    if qvec is None:
        events.append(("ayame", "cold"))
        return None
    q = {"day": _hk.hikaru_day(at).isoformat(), "key": None, "seg": None}
    picks, tops = found.rank(qvec, q)
    quiet = yf.quiet(prompt)
    events.extend(ar.observe_events(picks, tops, bool(quiet)))
    if quiet:
        events.append(("ayame", "quiet"))
    if mode != "deliver" or quiet:
        return None
    threshold = ar.threshold_now()
    if threshold is None:
        events.append(("ayame", "no_threshold"))
        return None
    since = plan.cutoff.timestamp() if plan.cutoff else time.time() - 1800
    items = ar.gate(picks, threshold, state.ayame_recent(session, [p["r"]["id"] for p in picks], since))
    if not items:
        events.append(("ayame", "below_threshold"))
        return None
    digests = ar.store_digests(store)

    def check():


        try:
            now = ar.read_store()
            ayame_store_shape(now)
            return (ar.current() == cur and ar.store_digests(now) == digests
                    and ar.mode_now() == "deliver" and ar.threshold_now() == threshold)
        except (OSError, ValueError, KeyError, TypeError):
            events.append(("ayame", "check_failed"))
            return False
    return {"items": items, "block": ar.block(items), "check": check}


AYAME_ROWS = ("basis", "withdrawn", "counter_at_birth", "evidence")


def ayame_store_shape(store):


    rows = store.get("reflections", []) if isinstance(store, dict) else None
    if not isinstance(rows, list):
        raise ValueError("ayame store shape")
    for r in rows:
        if not (isinstance(r, dict) and all(isinstance(r.get(k, []), list) and all(isinstance(x, dict) for x in r.get(k, []))
                                            for k in AYAME_ROWS)):
            raise ValueError("ayame store shape")


def ayame_deliver(extra, valid, events, notes, check):

    if notes.get("printed") or not extra or not valid():
        return
    if not check():
        events.append(("ayame", "changed"))
        return
    if not valid():
        events.append(("ayame", "changed"))
        return
    payload = json.dumps({"suppressOutput": True, "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "additionalContext": extra}}, ensure_ascii=False)
    try:
        print(payload, flush=True)
    except Exception:
        events.append(("ayame", "output_failed"))
        return
    notes["printed"] = True
    notes["ayame_shown"] = True


def ayame_after(ay, session, valid, events, notes):

    if not ay or not notes.get("ayame_shown"):
        return
    events.append(("ayame", "with_others" if notes.get("ayame_with_others") else "emitted"))
    if not (valid() and ay["check"]()):
        events.append(("ayame", "mark_skipped"))
        return
    ids = [p["r"]["id"] for p in ay["items"]]
    try:
        import _ayame_recall as ar
        state.ayame_mark(session, ids)
        ar.note_surfaced(ids)
        events.append(("ayame", "marked"))
    except Exception:
        events.append(("ayame", "mark_failed"))


def shadow(prompt, session, plan, cat, texts, ix, valid, ranges, events, sent, notes, *, preview=False):

    import _koyori
    import _taguri
    import _hk
    km = None
    try:
        t0 = time.perf_counter()
        km = _taguri.komoku(prompt, plan.recent, catalog=cat)
        notes["komoku"] = {**km, "seconds": round(time.perf_counter() - t0, 3)}
        groups = km.get("groups", ())
        if any(g["kind"] == "choose" for g in groups):
            outcome = "ambiguous"
        elif any(g["would_deliver"] for g in groups):
            outcome = "eligible"
        else:
            outcome = "blocked" if groups else "none"
        events.append(("item", outcome))
    except Exception:
        failed(events, notes, "item", "failed")
    try:
        if not (_koyori.DIR / "words-shadow.on").is_file() and not preview:
            events.append(("words", "disabled"))
        elif (HERE / "yuugao-yomikata").read_text().strip() != "setsumei":
            events.append(("words", "not_description_mode"))
        elif km is None:
            events.append(("words", "failed"))
        else:
            from _taguri_words import Index
            ix_words = Index(ix, ranges, plan.cutoff or datetime.now(_hk.JST))
            reason, key = ix_words.consider(prompt, plan.recent, km, sent)
            if key is None:
                events.append(("words", reason))
            elif preview:
                events.append(("words", reason))
                notes["words_coordinate"] = key
            elif not session:
                events.append(("words", "blocked"))
            else:
                if state.once(session, key, lambda: None, valid, route="words", reason=reason):
                    events.append(("words", "alongside_timeline" if sent else "without_timeline"))
    except Exception:
        failed(events, notes, "words", "failed")
    if not valid():
        return
    try:
        if "qvec" in notes:
            r = _taguri.taguri(prompt, catalog=cat, texts=texts, core=False, qvec=notes["qvec"],
                               use_sem=notes["qvec"] is not None and not preview)
        else:
            r = _taguri.taguri(prompt, catalog=cat, texts=texts, core=False, use_sem=not preview)
        _taguri.check(r)
        events.append(("similar", r["kind"]))
        if not preview and r["kind"] == "offer":
            notes["shadow_offer"] = r["candidates"][0]
        if r.get("checked", {}).get("scope"):
            events.append(("similar", r["checked"]["scope"]))
    except Exception:
        failed(events, notes, "similar", "failed")


def process(data, prompt, ranges, talk, events, notes, *, preview=False):

    import _taguri
    import _koyori
    session = data.get("session_id")
    cat = _koyori.read_rebuildable_json(_koyori.CATALOG)
    sig = _koyori.signature() if isinstance(cat, dict) else None
    plan = plan_recall(cat, sig, talk, _taguri.RECENT)
    if plan.rebuild:
        events.append(("catalog", "stale" if isinstance(cat, dict) else "unavailable"))
        if guard.unchanged(ranges) and not preview:
            try:
                rebuild_later()
            except Exception:
                events.append(("catalog", "rebuild_failed"))
        return ""

    def valid():
        return guard.unchanged(ranges) and _koyori.signature() == sig

    notes["valid"] = valid
    view = guard.catalog_view(cat, ranges)
    try:
        ytext = read_protected_text(_koyori.YUUGAO)
        ix = revision.index(ytext)
        texts, files = guard.documents(view)
    except revision.Withhold as exc:
        events.append(("timeline", exc.args[0]))
        return ""
    except Exception:
        failed(events, notes, "timeline", "invalid_source")
        return ""
    if not valid():
        events.append(("catalog", "changed"))
        return ""
    sent = ""
    geo = []
    try:
        geo = yuugao_prepare(prompt, session, plan, cat, ytext, ranges, events, notes, preview=preview)
    except Exception:
        failed(events, notes, "yuugao", "failed")
    ay = None
    try:
        ay = ayame_prepare(prompt, session, plan, view, ranges, data, events, notes, raw=cat, preview=preview)
    except Exception:
        failed(events, notes, "ayame", "failed")
    extra = ""
    if ay:
        try:
            extra = ay["block"] if valid() and ay["check"]() else ""
        except Exception:
            extra = ""
        if not extra:
            events.append(("ayame", "changed"))
            ay = None
    try:
        sent = timeline(prompt, session, plan, view, texts, files, ix, valid, ranges, events, preview=preview, notes=notes,
                        addon=geo, extra=extra, extra_check=ay["check"] if ay else None)
    except revision.Withhold as exc:
        events.append(("timeline", exc.args[0]))
    except Exception:
        failed(events, notes, "timeline", "failed")
    if notes.get("ayame_shown"):
        notes["ayame_with_others"] = True
    if not valid():
        events.append(("catalog", "changed"))
        return sent
    shown = yuugao_deliver(geo, sent, session, valid, events, notes, preview=preview, extra=extra,
                           extra_check=ay["check"] if ay else None) if geo else sent
    if geo and notes.get("ayame_shown"):
        notes["ayame_with_others"] = True
    if extra and not notes.get("printed"):
        ayame_deliver(extra, valid, events, notes, ay["check"])
    ayame_after(ay, session, valid, events, notes)

    shadow(prompt, session, plan, view, texts, ix, valid, ranges, events, sent, notes, preview=preview)
    if not preview and notes.get("komoku") is not None and valid():
        try:
            import _taguri_detail as detail
            if data.get("source_at") is None:
                events.append(("item", "missing_at"))
            else:
                vocab = detail.vocabulary(cat)
                row = detail.project(notes["komoku"], cat, data["source_at"], talk[-_taguri.RECENT:], vocab=vocab)
                saved = detail.append(row, ranges, valid, vocab)
                events.append(("item", "detail_written" if saved else "detail_skipped"))
        except Exception:
            events.append(("item", "detail_failed"))
    if not preview and (notes.get("emitted_source") or notes.get("shadow_offer")):
        try:
            import _note_read
            status = _note_read.hook_observations(notes, view, data.get("source_at"),
                                                  talk[-_taguri.RECENT:], ranges, valid)
            if status:
                events.append(("read_history", status))
        except Exception:
            events.append(("read_history", "failed"))
    if valid() and not preview:
        try:
            fill_later(view)
        except Exception:
            events.append(("catalog", "fill_failed"))
    return shown


def main():
    data = json.load(sys.stdin)
    prompt = str(data.get("prompt") or "")
    events, notes = [], {}
    clock = datetime.now(guard._hk.JST)
    snapshot = guard.current(data.get("transcript_path") or "", prompt, with_source=True, prompt_id=data.get("prompt_id"),
                             session=data.get("session_id"), observations=events)
    if snapshot is None:
        return
    ranges, talk, at = snapshot
    try:
        import _jidou
        _jidou.watch(data)
    except (OSError, ValueError, subprocess.SubprocessError):
        events.append(("jidou", "failed"))
    if prompt.strip():
        data["source_at"] = at
        data["clock"] = clock
        try:
            process(data, prompt, ranges, talk, events, notes)
        except Exception:
            events.append(("catalog", "failed"))
    if events and guard.unchanged(ranges):
        state.count(events)


def explain(argv):

    import argparse
    import _hk

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            # argparse normally includes the offending string before any privacy check.
            raise ValueError("invalid arguments")

    ap = Parser(prog="taguri_hook.py --explain", allow_abbrev=False)
    ap.add_argument("prompt")
    ap.add_argument("--recent", action="append", default=[], help="直前の発話（古い順に、いくつでも）")
    ap.add_argument("--trace", action="store_true", help="例外の種類とコード上の位置を表示する")
    try:
        a = ap.parse_args(argv)
    except ValueError:
        print("preview.invalid_arguments", file=sys.stderr)
        return 2
    now = datetime.now(_hk.JST)
    events, notes = [], {"trace": [] if a.trace else None}
    ranges = None
    try:
        ranges = guard.ranges_now()
        if guard.voice.excluded(now, ranges):
            print("privacy.excluded", file=sys.stderr)
            return 1
        talk = [{"text": t, "t": now, "role": "ふ", "hidden": False} for t in a.recent]
        sent = process({}, a.prompt, ranges, talk, events, notes, preview=True)
        # Compute the preview in memory. Do not stream details or exception
        # strings before the last permission and catalog recheck.
        lines = ["preview.lexical_only", *(f"{r}.{why}" for r, why in events)]
        if notes.get("words_coordinate"):
            lines.append("words の座標: " + str(notes["words_coordinate"]))
        for group in (notes.get("komoku") or {}).get("groups", ()):
            lines.append("item: " + json.dumps(group, ensure_ascii=False))
        lines.extend(["---", sent or "（送るものはない）"])
        valid = notes.get("valid")
        if not guard.unchanged(ranges) or (valid is not None and not valid()):
            print("preview.invalidated", file=sys.stderr)
            return 1
    except (Exception, SystemExit):
        # This covers inability to read/validate the catalog itself. No trace
        # can be released if either half of the final check was unavailable.
        print("preview.failed", file=sys.stderr)
        return 1
    for route, reason in events:
        if reason.endswith("failed") or reason.startswith("invalid_"):
            print(f"{route}.{reason}", file=sys.stderr)
    for trace in notes["trace"] or ():
        print(trace, file=sys.stderr, end="" if trace.endswith("\n") else "\n")
    print("\n".join(lines))
    return 0


def run_hook():
    try:
        main()
    except Exception:
        # No transcript, exception strings, or memory fragments on either stream.
        # In particular, never create a log if the privacy check itself failed.
        pass


if __name__ == "__main__":
    if sys.argv[1:2] == ["--explain"]:
        sys.exit(explain(sys.argv[2:]))
    run_hook()
