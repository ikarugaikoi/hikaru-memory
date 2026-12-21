# Which day is the bookshop closed?

[中文](../corrections.md) · **English** · [日本語](../ja/corrections.md) · [Home](../../README.en.md)

2026-12-21 · Memory revisions and dates

In an old conversation, Hikaru said the bookshop was open on Wednesdays. You later found out that it was closed that day. A few months later, the shop moved its day off to Thursday.

When you look up that conversation, the original sentence is still there. A note can explain both events. **Hikaru had the hours wrong at first. Later the shop changed them.** Saving only “closed Thursdays” would leave you wondering why you made a wasted trip on a Wednesday.

The example comes from a [synthetic test](../../.tools/haskell-src/checks/misekechi/run.py). The model decides what changed and records a revision in Yuugao, the record of current understanding. The four kinds remain the same — misinterpretation, later change, conflicting evidence and differences that depend on context.

## How a revision follows the original

Session start and Yuugao validation already used the Haskell parser. Manual search, automatic timelines and source indexing now use the same rules through `hikaru-misekechi` to follow revision IDs, locate the original passage and prepare annotations. Python still selects visible passages and checks excluded intervals. Automatic delivery has stricter requirements than manual search.

The helper starts on demand and exchanges one request and reply at a time over pipes. If it is missing, uses an incompatible protocol or loses a request, operations that need a revision check stop. They can be retried after recovery. Digit recognition and character normalization use the system ICU library. A few recently added characters may behave differently from earlier Python versions.

## What happens to February 30?

- **A quotation with a bad date** cannot use that date to establish its source. Other quotes in the entry can still be indexed. When an automatic timeline must check an exclusion interval, it withholds a passage whose revision dates it cannot verify. With no exclusions, the previous scope of date checks still applies.
- **A malformed Strobe day** such as `## 2026年2月30日` makes the catalog, source index, search and cross-session reminders skip affected material until the next valid day heading. Chunk-based search omits the entire chunk if it contains affected lines. Repeated sentences are located by their line positions.
- Full-width digits still work in headings. Years 0001 and 9999 are treated as unavailable because adjacent-day calculations can overflow. The source files stay intact. Manual search can still fail on an extreme revision month such as `9999-12`.

## Upgrading an existing installation

Back up local records and configuration. Keep your existing `settings.local.json`. After updating the source, run the following commands at the project root with the package database path from [setup](setup.md). For a new installation, follow setup first and build indexes once records exist.

~~~bash
python3 scripts/build.py --package-db /path/to/ghc-9.10.3-xxxx/package.db
python3 scripts/hikaru _koyori --rebuild
python3 scripts/hikaru _dedokoro build
python3 scripts/hikaru _dedokoro status
~~~

The helper binary is part of the source index fingerprint. The last command should report `"fresh": true`. Search again for new source keys after rebuilding. Run `python3 scripts/hikaru fuutou misekechi` to list revisions and structural issues.

[Trace a memory to its source](update.md) · [Validation and reproduction](validation.md)
