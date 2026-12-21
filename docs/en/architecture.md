# Data structures and detailed flow

[中文](../architecture.md) · **English** · [日本語](../ja/architecture.md) · [Home](../../README.en.md)

## Responsibilities

The host model interprets evidence, selects material, and generates responses. Tools store and retrieve records and enforce explicit structural constraints. There is no universal score for semantic correctness. Mechanical cues, CA judgments, retrieval relevance, reflection evidence, and compression protections are separate kinds of data.

## How a new experience is recorded

```mermaid
flowchart TD
    Log[Host JSONL logs] --> Parse[Parse user and assistant messages<br/>Separate direct input from tool quotations]
    Parse --> Merge[Merge and deduplicate by session source]
    Merge --> Exclusion[No-record phrase state machine<br/>Explicit exclusions]
    Exclusion -->|archivable| Archive[Archive by HouseDay<br/>05:00 boundary]
    Exclusion -->|excluded or still-open interval| Omit[Omit from this archive]
    Archive --> Signals[shirushi mechanical cues]
    Signals --> Judgment[Read adjacent turns<br/>Record judgments and uncertainty]
    Judgment --> Diary[Daily summary]
    Judgment --> Current[Entity entries and current understanding]
    Judgment --> Episodes[Experiences to retain]
    Diary --> Input[New paragraph or draft]
    Current --> Input
    Episodes --> Input
    Input --> Lang[append / diary language check]
    Lang -->|clear or reviewed for this call| Guards[Version, structure, and retention checks]
    Lang -->|suspicious form| Return[Return locations without writing]
    Return --> Input
    Guards --> Commit[Back up, Base64-encode, and write atomically]
    Commit --> Rebuild[Update catalog and indexes by source]
```

`HouseDay` divides days at 05:00 Japan time. This is an implementation convention, not a freely configurable JSON option. No-record phrases match whole qualifying user inputs; they do not delete messages from the client, provider, or other backups.

### Main record formats

These are synthetic structural examples. Field names are part of the record format; do not translate them when writing records.

**Current-understanding entry:** headings and aliases locate the entity; descriptions and quotations hold interpretation and evidence; revisions belong inside the entry.

```markdown
## もの
### Example entity
- 別名：青い箱、収納箱
- 説明：机の横に置く箱。
- 日付：2026-10-30
```

**Accumulated experiences:** `## むかし`, `## すこし前`, and `## このごろ` are the three layers, organized internally by date. `（ねゆき）` and `（いけび）` are retention markers with different origins. `Memory/Strobe.hs`, `FadePolicy.hs`, and `Store/EditPlan.hs` enforce retention, append, and compression constraints.

**Conversation review:** `## ひととき` marks a session block, `###` a position, and `判：`, `再読：`, `しるし：` hold initial judgments, rereadings, and cue validation. The model writes the judgments; tools consume them so that rejected cues no longer affect scoring.

**Rebuildable catalog:** stores source, day, session, speaker, passage position, and content fingerprint. Entity entries link to alias occurrences in transcripts. The catalog is neither a new factual source nor a knowledge graph treating every association as causation.

## How the three recall paths meet

```mermaid
flowchart TD
    Start["Session starts"] --> Wake["mezame<br/>Recent records and tasks"]
    Need["Explicit query"] --> Search["omoide<br/>Lexical or hybrid search"]
    Need --> Key["yuugao<br/>find / quote → show → turn"]
    Prompt["New message"] --> Hook["taguri_hook<br/>Check catalog and exclusions"]
    Hook --> Alias["Alias timeline"]
    Hook --> Entries["Entries and reflections"]
    Alias --> Gate["Apply each delivery policy"]
    Entries --> Gate
    Wake --> Context["Model context for this turn"]
    Search --> Context
    Key --> Context
    Gate --> Context
    Context --> Reply["Check the source and decide what to use"]
```

### Reading the original exchange

`yuugao find` uses a vector index to return up to four related entries. `yuugao quote` finds literal matches in visible utterances without a vector index. Restrict the speaker with `--side user` or `--side assistant`.

| Key returned | How `yuugao show` resolves it |
| --- | --- |
| `version:number` | Check the index version and inputs, then resolve usable citations by entry title. An entry can lack a verifiable source. |
| `snapshot:Unumber` | Check the source snapshot and locate the utterance within the allowed range. |

Pass several keys together to share a default budget of 1,600 characters. The result shows nearby turns with applicable revisions alongside the original words. Use the first or last key with `yuugao turn KEY mae` or `yuugao turn KEY ato` to read earlier or later turns. Search again if a key expires. `_dedokoro` resolves citations and `_kaiwa` assembles the conversation window.

### Automatic delivery and revisits

The timeline filters ambiguous and overly common aliases and recently discussed entities. It supplies at most one passage from a previous session. Under `.tools/index/`, `koyori/deliver.on` controls timeline delivery and `yuugao-geom/deliver.on` controls entry suggestions. Set reflection suggestions separately with `_ayame_recall mode` and `off`, `observe` or `deliver`.

Lexical or semantic similarity does not establish incremental usefulness. The previous occurrence of a word does not guarantee the same referent. The model can check the entity, time, and context before using a passage.

Clumping treats days as documents, relates string frequency to days covered, and calibrates against the corpus distribution. Low-frequency aliases and aliases with unknown general-language frequency are not excluded by this filter. The score only controls automatic triggers; thresholds explored in one deployment need not be optimal for another person's corpus.

`_note_read --summary` counts timeline deliveries, similarity candidates and `omoide` results separately. Some candidates are only observed. Within a channel, `revisited` counts distinct positions seen at least twice. Each channel keeps up to 20 recent events per position. Counting is off by default. See [local storage and switches](update.md).

## Time and devices on each turn

```mermaid
flowchart TD
    Turn["UserPromptSubmit"] --> Clock["doko --hook<br/>Now and verified prior turn"]
    Phone["Phone Wi-Fi and optional geofence"] --> Place["doko_recv"]
    Bed["Bedside data by minute"] --> Estimate["toko --update"]
    Place -.-> Optional["Enabled, usable hints"]
    Estimate -.-> Optional
    Optional -.-> Clock
    Clock --> Context["Current conversation"]
    Memo["Daily note from alarm service"] -.-> Kesa["kesa"]
    Kesa -.-> Context
```

Dotted lines mark optional inputs. `doko --hook` uses Tokyo time. A missing or inconsistent prior timestamp leaves only the current time in the clock hint. When enabled, devices can add location and bed occupancy hints. `toko` estimates expire after five minutes. `kesa` deduplicates the daily note per session and changes days at 05:00 in Tokyo.

Device commands have a separate path. `mezamashi`, `akari` and `nemonogatari` call configured programs. `--dry-run` only prints the plan. The external alarm decides when to call again. See [device interfaces](update.md) and [seven examples](devices.md).

## Revision and memory compression

Session start and save operations call the Haskell revision modules directly. Search and source indexing call `hikaru-misekechi` through `_misekechi.py` for the same revision chains, passage matching and annotations. `_taguri_revision.py` checks sources and excluded periods for automatic delivery. See [examples and date boundaries](corrections.md).

```mermaid
flowchart TD
    Evidence[New conversation / material / counterexample] --> Interpret[Model judges the kind of change]
    Interpret --> Revision[Misreading / change / conflict / conditions]
    Revision --> Fields[Revision ID, predecessor, evidence<br/>Scope and earlier statement locations]
    Fields --> Check[Syntax and reference checks]
    Check --> Notes[Write current understanding]
    Notes --> Readback[Load earlier statements linked to revisions]
    Readback --> Annotate[Attach revision notes to original text]
    Episodes[Accumulated experiences] --> Plan[Capacity, age, and protection calculation]
    Notes --> Protect[Protection scope of applicable revisions]
    Protect --> Plan
    Plan --> Summarize[Model compresses eligible content]
    Summarize --> Commit[Recheck protections on write]
    Raw[Original transcript] --> Evidence
```

Write protection does not make every file permanently immutable. Appending experiences, normal revision, targeted language repairs, and compression have distinct entry points. `--force` is not a general bypass for routine language warnings. `--lang-ok` acknowledges only that call's language check; it cannot bypass core version or content protection.

If another process edits the record first, `fuutou close yuugao` refuses to overwrite it. `fuutou reopen yuugao` preserves your draft and retrieves the current version. Compare and merge the two manually before closing again.

## Autonomous activity and reflection

```mermaid
flowchart TD
    Trigger[Optional schedule and presence signals] --> State[OwnTime state machine]
    State --> Value[Interest / familiarity / satiation / effort<br/>Calculate candidate value]
    Value --> Select[Softmax proposal<br/>Source balance and activity budget]
    Select --> Agent[Separate tool-using agent loop]
    Agent --> Report[Report interest / effort / willingness]
    Report --> Continue[Value comparison and leaky accumulation<br/>Continue / reselect / exit]
    Continue --> State
    Agent --> Read[Read / search]
    Agent --> Make[Write / small program experiments]
    Read --> Landing[landing.json and footprint.md]
    Make --> Landing
    Landing --> Validate[Record actual actions and progress<br/>Verify activity outcome]
    Validate --> Footsteps[Daily activity records]
    Footsteps --> Me[Reflection on own activities]
    CA[Conversation judgments with subsequent-response evidence] --> Us[Reflection on interaction]
    Me --> Roots[Deduplicate evidence by original source<br/>Derived content is not new support]
    Us --> Roots
    Roots --> Candidate[Candidates open to revision from counterexamples]
    Candidate --> Search[Read back as needed]
    Validate --> Stored
    Validate -.-> Pending["Record pending work IDs"]
    Pending --> Retry["Recheck run results and retry saving"]
    Retry --> Stored["Saved work"]
    Stored -.-> Adapter["Optional story adapter"]
```

This combines a deterministic activity state machine with model judgments. Source classification and candidate generation in `_ayame.py` call an external model. Blank templates do not reproduce the original deployment's persona, reading plan, or schedule. Field definitions are in `OwnTime/Reflection.hs`, `Michikusa.hs`, `Records.hs`, `Types.hs`, and `Tokimori.hs`.

**Saving and handing off work**　`Omoigusa.hs` tracks pending IDs in `pieces.pending`. Retries check `landing.json` again and defer results that still need review. `Tokimori.hs` schedules retries. With `story_root` configured, eligible stories can go to an external service via `bin/ukeire`. Saving and playback are separate steps.

See [models and parameters](mechanisms.md) for candidate values, sampling, continuation/exit accumulation, retrieval, clumping, and evidence counts.
