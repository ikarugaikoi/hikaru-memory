#!/usr/bin/env python3


import os
import pwd
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
IE = HERE.parents[2]
TESTS = {"stress.py": sys.executable}


def policy(muro):
    quote = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    hidden = [IE] + [HOME / d for d in (".claude", ".local/state", ".config", ".cache")]
    return ("(version 1)\n(allow default)\n(deny network*)\n(deny file-write*)\n"
            "(allow file-write* (subpath " + quote(muro) + ') (literal "/dev/null"))\n'
            + "".join("(deny file-read* (subpath " + quote(p) + "))\n" for p in hidden)
            + '(deny process-exec (regex #"(^|/)claude$"))\n')


def main():
    name, rest = sys.argv[1], sys.argv[2:]
    runner = TESTS[name]
    binary = Path(os.environ.get("HIKARU_OWNTIME_BIN") or HERE.parents[1] / "bin" / "hikaru-owntime")
    keep = os.environ.get("HIKARU_MURO_NOKOSU") == "1"
    muro = Path(os.path.realpath(tempfile.mkdtemp(prefix="hikaru-muro-", dir="/private/tmp")))
    try:
        shutil.copy2(HERE / name, muro / name)
        shutil.copy2(binary, muro / "hikaru-owntime")
        (muro / ".local").mkdir()
        (muro / ".local/privacy.json").write_text(
            '{"privacy_phrases":[["SYNTHETIC PRIVATE START","SYNTHETIC PRIVATE END"]],'
            '"weather":{"enabled":false,"latitude":null,"longitude":null}}\n')
        (muro / "home").mkdir()
        (muro / "tmp").mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("HIKARU_")}
        env.update(HOME=str(muro / "home"), TMPDIR=str(muro / "tmp"), PYTHONDONTWRITEBYTECODE="1",
                   PATH=str(Path(sys.executable).parent) + ":" + env["PATH"],
                   HIKARU_CODE_ROOT=str(muro), HIKARU_HOME_WIFI="SYNTHETIC-HOME",
                   HIKARU_OWNTIME_BIN=str(muro / "hikaru-owntime"), HIKARU_MURO="1")
        subprocess.run(["/usr/bin/sandbox-exec", "-p", policy(muro), "/usr/bin/true"], check=True, cwd=muro, env=env)
        subprocess.run(["/usr/bin/sandbox-exec", "-p", policy(muro), str(muro / "hikaru-owntime"), "status"],
                       env=env, cwd=muro, stdout=subprocess.DEVNULL, check=True)
        done = subprocess.run(["/usr/bin/sandbox-exec", "-p", policy(muro), runner, str(muro / name), *rest],
                              env=env, cwd=muro)
        return done.returncode
    finally:
        if keep:
            print("むろを残した: " + str(muro))
        else:
            shutil.rmtree(muro)


if __name__ == "__main__":
    sys.exit(main())
