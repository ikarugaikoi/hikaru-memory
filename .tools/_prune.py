#!/usr/bin/env python3


PRUNE_MAX = 200


def main():
    import sys
    import _embed
    options = [a for a in sys.argv[1:] if a not in ("prune", "--force")]
    if options == ["--add-only"]:
        return _embed.add_only()
    if options:
        sys.exit(f"fuutou prune につけられるのは --add-only だけです: {' '.join(options)}（何もしていません）")
    idx = _embed.Index(_embed.DEFAULT_MODEL)
    try:


        n = idx.prune(_embed.live_shas, cap=lambda total: max(PRUNE_MAX, total // 10))
        print(f"意味の索引から、もう記録にない断片 {n} 件の分を落としました（索引は {len(idx)} 行）。")
    except _embed.TooMany as e:
        gone, total = e.args
        print(f"意味の索引の {gone}/{total} 件が「記録にない」と出ました。一度に落とすにしては多すぎます。"
              "記録の一部が読めていないのかもしれないので、落としません（本当に落とすなら python3 .tools/_embed.py --prune）。")


if __name__ == "__main__":
    from _tool_data import run_cli
    run_cli(main)
