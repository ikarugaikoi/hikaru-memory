"""Synthetic scenarios. Run only inside tests/smoke.py's relocated sandbox."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import sys
from unittest.mock import patch

if os.environ.get("HIKARU_SYNTHETIC_CHECK") != "1":
    sys.exit("Use tests/smoke.py")
sys.path.insert(0, str(Path.cwd()/".tools"))
import _hk, _note_read as visits, _taguri_guard as guard, _turn_clock as clock
import _yuugao_rank, _ayame_recall, _ayame_rank, _dedokoro, _kaiwa, _jidou, _kotoba_watch
import devices, doko, doko_recv, toko, kesa

assert _yuugao_rank.selftest() == "ok"
assert _ayame_recall.mode_now() == "off"
t = datetime(2024, 2, 2, 0, 2, tzinfo=_hk.JST)
assert clock.line({}, t) == "いま 2024-02-02 00:02:00"
with patch.object(clock, "history", return_value=({"role":"Claude","t":t-timedelta(minutes=5)},None)):
    assert "23:57:00（5分前）" in clock.line({}, t)
entry = dict(kind="utterance", i=3, file="example", day="2024-01-31",
             at="2024-01-31T12:00:13+09:00")
policy = guard.ranges_now()
assert not visits.enabled() and not visits.DB.exists()
visits.FLAG.parent.mkdir(exist_ok=True, parents=True)
visits.FLAG.touch()
for i in range(2):
    n = visits.note_read([(route, entry) for route in visits.ROUTES], prompt_at=t, recent=[],
                         ranges=policy, valid=lambda:True, observed=t+timedelta(minutes=i))
    assert n == 3
report = visits.summary()
assert all(report[k]["events"] == 2 and report[k]["revisited"] == 1 for k in visits.ROUTES)
assert report["positions_both_emitted_and_searched"] == 1
visits.FLAG.unlink()
assert not visits.enabled()
assert not guard.eligible(entry, [(datetime.fromisoformat(entry["at"]), None)])

now = 1800000000
minutes = [dict(t=now-i*60, n=300, ft=.6, rb=4, om=1, p90=1) for i in range(36,1,-1)]
assert toko.estimate(minutes[-3:],now)["state"] == "bed"
assert toko.estimate(minutes,now)["state"] == "asleep"
assert toko.estimate(minutes[-10:],now,minutes[-10]["t"])["onset"] == minutes[-10]["t"]
assert toko.estimate(minutes[:-6],now)["state"] is None
assert toko.estimate(minutes[:-2]+minutes[-1:],now)["state"] is None
assert toko.estimate([dict(m, ft=0) for m in minutes],now)["state"] == "away"
assert not devices.settings()
home = doko_recv.apply({"event":"join", "wifi":"EXAMPLE-HOME"}, {})
devices.store(doko.STATE_FILE, home)
places = json.loads(Path("templates/doko_places.example.json").read_text())
devices.store(doko.PLACES_FILE, places)
assert "家に着いた" in doko.sentence()
assert "家に着いた" not in doko.hook_line({},t)
with patch.object(doko_recv, "REGION_PREFIX", "EXAMPLE-AREA"):
    devices.store(doko_recv.REGION_FILE, {"rings":[[[0,0],[0,1],[1,1],[1,0]]]})
    fix = {"_type":"location","lat":0.5,"lon":0.5}
    reports = doko_recv.from_owntracks(fix, {})
    region = doko_recv.apply(reports[0], {})
    assert "EXAMPLE-AREA" in region["areas"]
    assert doko_recv.region_where(0, 0.5) is None
    region = doko_recv.apply(dict(reports[0], lat=2), region)
    assert not region.get("areas")
    for n in range(7):
        region = doko_recv.apply({"event":"join","wifi":f"EXAMPLE-{n}"}, region)
    assert len(region["recent"]) == 5
    assert not any(f'"{k}"' in json.dumps(region) for k in ("lat","lon"))
assert "EXAMPLE-UNKNOWN" not in str(doko.entry("EXAMPLE-UNKNOWN",places))
assert _kotoba_watch.watched()
assert _kotoba_watch.added_lines("one","one\ntwo") == ["two"]
assert not _jidou.watch({})
with patch.object(devices, "settings", return_value={"enabled":True, "adapters":{
        "akari":[sys.executable,"adapter.py"], "nemonogatari":[sys.executable,"adapter.py"],
        "mezamashi":[sys.executable,"adapter.py"]}}):
    Path("adapter.py").write_text("import sys\nfrom pathlib import Path\nPath('called-'+sys.argv[1]).touch()\n")
    with patch.object(devices.time, "sleep") as wait:
        devices.dispatch("nemonogatari", [])
        assert wait.call_count == 1 and 7 <= wait.call_args.args[0] <= 12
    assert Path("called-play").exists() and Path("called-off").exists()
    Path("called-off").unlink()
    with patch.object(devices.time, "sleep", side_effect=lambda _:devices.dispatch("akari",["cancel"])):
        devices.dispatch("akari",["sleep"])
    assert not Path("called-off").exists()
    Path("called-play").unlink()
    with patch.object(devices.time, "sleep", side_effect=lambda _:devices.dispatch("nemonogatari",["stop"])):
        devices.dispatch("nemonogatari", [])
    assert Path("called-off").exists() and Path("called-stop").exists()
    assert not Path("called-play").exists()
    devices.dispatch("mezamashi", ["8:30"])
    assert Path("called-8:30").exists()
    with patch.object(toko.time,"time",return_value=now):
        devices.store(toko.STATE,dict(state="away",updated=now))
        assert "ベッドにはいない" in doko.hook_line({},t) and "推定" in doko.hook_line({},t)
        devices.store(toko.STATE,dict(state="bed",updated=now-301))
        assert not toko.phrase()
assert "ベッド" not in doko.hook_line({},t)
kesa.DIR.mkdir(parents=True, exist_ok=True)
(kesa.DIR/"2000-01-01.txt").write_text("old fixture")
kesa.keshi(t.date())
assert not (kesa.DIR/"2000-01-01.txt").exists()
print("SYNTHETIC_SCENARIOS_PASSED")
