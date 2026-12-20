"""Optional command adapters. Config contains argv arrays, never shell fragments."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".local/state"
LIGHT = STATE / "pending-light"
STORY = STATE / "pending-story"


def settings():
    cfg = json.loads((ROOT / "settings.local.json").read_text()).get("devices", {})
    return cfg if cfg.get("enabled") is True else {}


def store(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        try:
            json.dump(value, f)
            f.flush()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def plan(tool, args):
    a = " ".join(args)
    if any(not x or " " in x for x in args):
        raise ValueError("Invalid arguments")
    if tool == "akari" and a in ("on", "off", "up", "down", "8", "eco", "sleep", "cancel"):
        return [(tool, ["off"] if a == "sleep" else args, LIGHT if a == "sleep" else None)]
    if tool == "mezamashi" and (a in ("status", "watch", "cancel") or
            re.fullmatch(r"(watch --by )?([01]?[0-9]|2[0-3]):[0-5][0-9]", a)):
        return [(tool, args, None)]
    if tool == "nemonogatari":
        if a in ("now", "stop"):
            return [(tool, args, None)]
        if a in ("", "--no-akari"):
            return ([] if a else [("akari", ["off"], LIGHT)]) + [(tool, ["play"], STORY)]
    raise ValueError("Unknown device command or arguments")


def dispatch(tool, args, dry=False):
    steps = plan(tool, args)
    if dry:
        print(json.dumps([{"adapter": k, "args": a, "delayed": bool(d)} for k,a,d in steps]))
        return
    cfg = settings()
    if not cfg:
        raise ValueError("Devices disabled")
    if tool == "akari" and args == ["cancel"]:
        LIGHT.unlink(missing_ok=True)
        return
    if tool == "nemonogatari" and args == ["stop"]:
        STORY.unlink(missing_ok=True)
    commands = cfg.get("adapters", {})
    for name, _, _ in steps:
        cmd = commands.get(name)
        if not (isinstance(cmd, list) and cmd and all(isinstance(x, str) and x for x in cmd)
                and Path(cmd[0]).is_absolute() and os.access(cmd[0], os.X_OK)):
            raise ValueError("Configure executable for " + name)
    ticket = secrets.token_hex(16)
    for name, action, pending in steps:
        if pending:
            store(pending, ticket)
        elif name == "akari":
            LIGHT.unlink(missing_ok=True)
    if any(d for _,_,d in steps):
        time.sleep(7 + secrets.randbelow(6))
    pending_processes = []
    for name, action, pending in steps:
        if pending:
            try:
                if json.loads(pending.read_text()) != ticket:
                    continue
            except FileNotFoundError:
                continue
        pending_processes.append(subprocess.Popen(commands[name] + action, cwd=ROOT))
    if any([p.wait() for p in pending_processes]):
        raise SystemExit("Device adapter failed")


if __name__ == "__main__":
    try:
        tool, *args = sys.argv[1:]
        dry = args[:1] == ["--dry-run"]
        dispatch(tool, args[1:] if dry else args, dry)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
