# From a memory back to the conversation

[中文](../update.md) · **English** · [日本語](../ja/update.md) · [Seven device examples](devices.md) · [Home](../../README.en.md)

For an example of how a note gets attached to an earlier statement, see [Which day is the bookshop closed?](corrections.md)

Follow [setup](setup.md) in a separate installation. Run these commands at its root. Install NumPy for retrieval. Literal lookup works without downloading an embedding model.

```sh
python3 scripts/hikaru fuutou ami
python3 scripts/hikaru _koyori --rebuild
python3 scripts/hikaru _dedokoro build
python3 scripts/hikaru yuugao quote "mint" --side user
python3 scripts/hikaru _ayame_recall status
python3 scripts/hikaru _note_read --summary
```

An empty installation has no mint story. Source lookup needs an archived conversation marked with `fuutou mark YYYY-MM-DD` as involving the user, plus a valid populated Yuugao record. Incomplete corrections, stale indexes or exclusions can withhold a result. Retrieve fresh keys after rebuilding.

| Task | Instructions |
| --- | --- |
| Inspect current understanding | `fuutou ami` surveys connections. Use `fuutou komoku TITLE` for a title or alias. Ambiguous names can return several candidates. |
| Reopen a source | Pass the bracketed key to `yuugao show KEY`. Read earlier or later context with `yuugao turn KEY mae` or `ato`. Literal search accepts `user`, `assistant` and `both`. |
| Semantic search | Configure a model, run `yuugao build`, then `yuugao find QUERY`. Supply your own pairs for geometric calibration. Check matches against the source. |
| Automatic recall | Taguri uses the timeline, similarity candidates, corrections and exclusions. Delivery flags are `.tools/index/koyori/deliver.on` and, separately, `.tools/index/yuugao-geom/deliver.on`. Ayame supports `_ayame_recall mode off` (default), `observe` and `deliver`. Inspect status, build the index and calibrate the threshold on your own data. |
| Pagination | Follow the page numbers from `mezame` in the same session, for example `mezame 2`. For a standalone UTF-8 file use `tsugigami FILE 2`. |
| Concurrent changes | When `fuutou close yuugao` refuses a stale draft, `fuutou reopen yuugao` keeps the edited copy and retrieves the latest version. Merge manually before closing or cleaning up. |
| Time | Pass the host's UserPromptSubmit JSON to `doko --hook`. It gives Tokyo time and verifiable earlier turns. Only the current time appears when history is unavailable. Works with devices disabled. |
| Expression feedback | [Voice feedback](voice-feedback.md) skips follow-up pages. Feedback and source lookup recheck exclusions. |

### Revisit counts

Create `.tools/index/koyori/note-read.on` locally to start observation. Removing it stops new entries. The private database remains at `.local/state/taguri/reads-v2.sqlite3`. It stores position identifiers, categories and time metadata, retaining the latest 20 events for each position and route. Run `python3 scripts/hikaru _note_read --summary`.

`timeline_emitted` counts entries sent into context. `similar_candidate` counts similarity candidates, including ones never delivered. `omoide_result` counts active search results. For one synthetic entry seen twice on each route, each route reports 2 events, 1 position and 1 revisited position. These counts leave open whether the model used a memory. `_taguri_state` reports route activity separately.

### OwnTime

`owntime status` shows state. Staged work, retries and recovery notices use this installation’s directories. Autonomous runs need instructions, reading material, Claude CLI and credentials. Set an absolute `claude_executable` if needed. Keep the token in `.local/config/oauth-token`. Review model inputs and costs before enabling tasks. Installation schedules nothing.

## Optional devices

See [seven examples](devices.md). After setup and build, the first two commands just print plans. The third generates synthetic input.

```sh
python3 scripts/hikaru mezamashi --dry-run 8:30
python3 scripts/hikaru nemonogatari --dry-run
python3 templates/device_demo.py bed
```

Devices default to off. In a fresh test instance, use [this object](../../templates/devices.example.json) as `devices` in `settings.local.json`. Set all three interpreter paths to your absolute Python path, then enable `devices.enabled`. The demo adapters only echo arguments. Switch off afterwards. Only configure trusted programs. They run with your account’s permissions from the project root with the action appended to their argv array.

```sh
python3 templates/device_demo.py bed | python3 scripts/hikaru toko --update
python3 scripts/hikaru toko
python3 scripts/hikaru mezamashi watch --by 8:30
```

- **Sleep**. Supply JSON on stdin to `toko --update`. In `minutes`, sort one summary per minute by Unix minute start `t` in seconds. Include frame count `n`, target fraction `ft`, range bin `rb` and motion measures `om`, `p90`. Optional `bedtime` is in Unix seconds. Calibrate for the sensor. Consistent readings yield bed or away, sustained stillness can suggest sleep. Incomplete or stale evidence suppresses the cue. Only the estimate and timing go to `.local/state/toko.json`.
- **Lights**. `akari` forwards `on/off/up/down/8/eco`. `sleep` waits 7–12 seconds before switching off. Use `cancel` from another process during the wait to cancel.
- **Story**. `nemonogatari` shares one delay between light off and story `play`. Use `--no-akari` for playback alone, `now` for status and `stop` to stop only the story. Provide synthesis, playback and stock management. OwnTime optionally calls `story_root/bin/ukeire` under an absolute directory with `zaiko` or `uketoru DIR FILE ID TITLE`. A returned work is marked by `story_root/検査/ID.txt`.
- **Wake-up**. `mezamashi` passes `H:MM`, `watch --by H:MM`, `watch`, `status` or `cancel` to an external scheduler. It handles speech and rechecks the bed for repeat calls. An optional short note in `.local/state/kesa/YYYY-MM-DD.txt` is deduplicated per conversation by `kesa`. Days start at 05:00 Tokyo time.
- **Phone and environment**. Configure and explicitly start `doko_recv` with a token. Use the [example places](../../templates/doko_places.example.json) for `.local/config/doko_places.json` and set `home_wifi` for OwnTime. Geofencing is optional. `omron_read` needs compatible hardware. Media information in `kehai` uses `.local/lib/mediaremote-adapter`. Sound level alone cannot identify a source.

Provide your own device services. See [validation](validation.md) for the scope of the synthetic tests.

## Device data and retention

Optional polygon checks read `.local/config/region.json`. Its `rings` array contains polygons made of `[latitude, longitude]` pairs. Area names start with `devices.region_prefix`, which defaults to `region`. To migrate, copy your existing polygon file to the new local path and set the prefix to your previous value.

- `.local/state/doko.json` retains current and previous network and area information, timestamps and up to five recent event summaries. It may include a BSSID, battery level and charging status. The receiver uses reported coordinates in memory and omits them from this file.
- `.local/state/toko.json` retains an estimate and timing information. Estimates expire after five minutes. The file remains on disk. When devices are enabled, `doko --hook` can include place descriptions and bed occupancy estimates in the model context. Use generic place names.
- `kesa` can include the text of the current day's note in the model context. The day changes at 05:00 Tokyo time. The next standard invocation or `kesa --keshi` removes older dated notes.

With `scripts/hikaru`, turning off `devices.enabled` disables new device actions and these device prompts. Time cues remain available. Stop running receivers separately. Local state and existing host chat records remain until cleared separately.
