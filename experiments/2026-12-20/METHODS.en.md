# Reproducing the eight studies

[中文](METHODS.md) · **English** · [日本語](METHODS.ja.md)　｜　[Eight studies](README.en.md)

## Two ways to check the results

From this directory

```sh
python3 replay.py
python3 synthetic.py
```

The first command uses only the standard library to recompute rates, paired changes, frequency totals and ceilings. The second also requires NumPy. Pass `scalar` or `language` to run one study. Tested with Python 3.12.12 and NumPy 2.3.5. Both scripts read relative to their own location and run offline without a model or a live installation.

**What can be reproduced?** Sections 1–6 and 8 use aggregate reports from December 12–20. There are no real messages, replies, turn histories, source keys, daily groups or real-text vectors. The tables support arithmetic checks. Retrieval, semantic judgments and daily resampling require unavailable inputs. Section 7 regenerates numerical draws and refits the language experiment from the inner products of synthetic sentences.

## 1　Three evidence conditions

We sampled 40 of 263 screened turns in one long conversation. We separately selected 20 challenges with identifiable evidence, prioritizing retrospective cues and similarity to earlier records. Claude Opus 5.5 high saw the incoming message, up to five previous messages, timing and simulated automatic cues. We kept the first valid reply per condition and allowed up to four calls across five read-only tools with up to 700 characters per result.

A could search. B additionally received the key passage. C could search other records after removing the decisive source, its segment, neighbors and near duplicates. B and C shared a local clue on 19 questions. B versus A also changes context length. B versus C changes the searchable archive.

[random_sample.csv](data/random_sample.csv) · [answers.csv](data/answers.csv) · [preferences.csv](data/preferences.csv) · [claims.csv](data/claims.csv)

Counts are turns with a search, sufficient evidence, explicit detail, compatible behavior with uncertain attribution, and the immediate need met. They overlap. BA counts B wins first. GPT-6.3 Astra high judged blind in both orders. Only consistent preferences count as wins. All other votes including ties are unresolved. J0 saw the short exchange, J1 added common cues, J2 replaced those cues with nine separately retrieved earlier passages. Overall preference was primary, with intent, rapport, naturalness and tact as additional axes.

`sufficient_and_explicit` counts the intersection. `any_gap` counts replies with at least one historical claim lacking support at reply time. This affected 8, 8 and 10 replies in A, B and C, and 17 of 40 random replies. Of 100 replies, 71 made checkable historical claims. The claims table counts 188 claims by independent reference (rows) and evidence visible to the writer (columns). The reference excluded the same segment and the preceding half hour. Insufficient evidence leaves truth open.

## 2　Random draws from a small bank

The initial bank contained four lessons. Only links from earlier logical days were eligible. With BGE-M3 we averaged the incoming message’s cosine similarities to each earlier prompt and its immediate reply. Select four distinct events and merge their lessons without refilling duplicates. Retrospective support links supply 44 targets on 36 turns, seven with multiple targets. The frequency control matches the number of lessons returned on each turn and ranks by prior link counts. Searching four messages across the archive and returning all four lessons are extra controls.

[small_bank.csv](data/small_bank.csv) · [frequency.csv](data/frequency.csv)

Given N eligible events of which K link to at least one target, the hit probability for four draws without replacement is `1 − C(N−K,4)/C(N,4)`. Count each event once. Sum probabilities for the expectation and convolve independent Bernoulli distributions for the central range. The random row is a reported expectation. Per-turn N and K are withheld. The script’s `chance(10,4)` illustrates the formula. Rows in the frequency table represent lessons without original identifiers.

## 3–4　Hold the catalog fixed and change the query

These comparisons use the same frozen bank of 197 Yuugao subjects and 27 Ayame interaction lessons and the same first-pass labels. The main sample (`old`) contains 594 turns. Adding 180 with 21 overlaps yields 753 distinct turns (`all`). These samples overlap. At least one channel had a target on 550 main turns and 705 combined turns. Each channel is scored on its own eligible turns. Multiple targets can put a turn in several naming subgroups.

[windows.csv](data/windows.csv) · [coverage.csv](data/coverage.csv) · [queries.csv](data/queries.csv)

- `y` means Yuugao, `a` Ayame. `any` requires at least one channel to hit. `both` requires a hit in each among turns with targets in both. `y_now / y_before / y_unmentioned` refer to targets named now, named only earlier, or named in neither. Each channel gets k slots. See [soft ranking](../../.tools/_yuugao_rank.py) and [two text matches followed by historical matches](../../.tools/_ayame_rank.py) for orientation. The current implementation can differ from the frozen one.
- `kept / gained / lost / neither` count hits in both arms, trial only, control only and neither. The difference is `100 × (gained − lost) / n` percentage points. Intervals are the 2.5th and 97.5th percentiles of 5,000 paired bootstrap draws clustered by logical day. Windows and subgroups are exploratory.
- Use at most 0–6 contiguous previous messages from either speaker within the same session and 24 hours. Stop at a gap. Join available text chronologically with spaces, current message last, without role or time. Normalize one BGE-M3 embedding per input. Compare each window with zero. `h0…h7` count turns hit by exactly that many of the seven lengths. `endpoints` allows a hindsight choice between 0 and 6, `oracle` among all seven. Joint scoring uses the same length on each channel.
- Claude Opus 5.5 high received each question separately without tools, catalog, labels or actual continuation. The task was to write one natural search query about what to check now, retaining concrete clues, avoiding invented history and returning null if no rewrite was useful. First valid output in up to three tries. Across 753 turns there were 704 rewrites, 48 nulls and one technical failure.
- `index_rewrite` uses indexed messages with headers as baseline and fallback. `clean_rewrite` uses re-encoded redacted text for both. `index_only_y/a` changes one channel. `clean_concat6` joins text and `index_mean6` renormalizes the sum of existing unit vectors. Indexed and clean inputs also differ in how long messages are split. These contrasts do not isolate every cause.

## 5　Sequential delivery

[thresholds.csv](data/thresholds.csv)

Replay 3,311 turns in order, resetting history for each threshold and scoring the same 753 labeled turns. Select four and threshold the larger of text and historical cosine scores. Skip short turns and closings. Drop recent repeats without refilling slots. Look back to the earliest of the last six messages in the session, or 30 minutes with no context. Records expire after 24 hours. Message time approximates write time.

`benchmark_hits → pre_filter_hits → pre_dedup_hits → hits` track archive encoding, current encoding, skipping and deduplication. `recent_hits` counts the union with recent deliveries. All use 679 turns with targets. `turns_gained/lost` compare against 0.00. `target_items` counts individual matches against 1,965 targets. `sent` counts items, while `zero,n1…n4` sum to 753 turns. This retrospective replay assumes the bank already existed, sources were available and writes succeeded. It cannot estimate live performance.

## 6　One graph step

[edges.csv](data/edges.csv) · [graph.csv](data/graph.csv)

197 subjects and 335 undirected edges. Assign rank r among the first eight `D = (9−r)/36` and zero elsewhere. O uses D. A processes up to six previous messages in order. For named subjects split evidence E equally between D and a uniform distribution over the names. Otherwise E = D. Start H at zero, set b = 1/√2, update `H ← bH + (1−b)E` and score `S = D + 0.5H`. The current name flag never enters H.

G propagates D once and AG propagates S once. Split mass across neighbors in proportion to inverse square root of recipient degree, normalized per sender. Isolates send nothing. Add half the propagated score to the input, or all of it for x2. For `3_1 / 2_2`, keep the first three or two by original score, then take positive propagated scores, skipping duplicates and filling shortages by original rank. `changed` counts changed sets. `from_outside8` counts recovered turns where no target was in the baseline eight. Reachability requires a direct edge from a positive source to a target, excluding self-loops.

## 7　Synthetic reruns

[scalar.csv](data/scalar.csv) · [synthetic_gram.txt](data/synthetic_gram.txt) · [language.csv](data/language.csv)

Draw independent standard normals A, e, z, X and u. Observe H = A + e, then X. Predict `Y = (ρA + √(1−ρ²)z)X + u`. The zero predictor has mean squared error 2. Coefficients are zero, sign(H)/√π or H/2. Multiply by X and a weight w equal to 1 for unchanged use or ρ when known. Expected loss reduction is `(2ρw−w²)V` for V equal to 0, 1/π or 1/2 respectively. Divide by two for relative gain. PCG64 seeds 121919–121922 each supply 262,144 paired trials in blocks of 16,384. Check individual and pooled statistics and a six-standard-error tolerance for the analytical gain.

The language fixture stores the lower triangle of inner products of 294 original synthetic sentences, scaled by 10¹² and rounded to integers. The encoder was multilingual-e5-small. Cholesky decomposition recovers equivalent coordinates without model weights. Rows 0–191 cover 12 topics with two cue types and two continuation types of four sentences each. Six shared closing sentences follow. The final 96 rows provide six held-out prompts and two options per topic.

For each order and topic, construct two histories by swapping eight continuations in that topic. Center the inputs and outputs of 197 adjacent pairs separately. Fit ridge regression with penalty 1. The batch solution checks the original online learner. Score by cosine between the predicted residual and centered options. `direct / average / absolute / neighbor / skip` use the current prompt, output mean, full prediction, successor of the nearest past prompt and a lag of two. Ties within 10⁻¹⁰ earn half. Seed 121901 is primary. Eight more orders reuse the same material. The same author designed histories and tests.

## 8　Revisiting the labels

[double_review.csv](data/double_review.csv) · [misses.csv](data/misses.csv) · [relabel.csv](data/relabel.csv)

Original targets came from evidence for lessons, subjects subsequently mentioned by the assistant or subjects later mentioned by the user. Hide targets, rankings and continuations. Give GPT-6.3 Astra high the message, up to six earlier messages, previous records and a shuffled catalog. Select memories with concrete value or a need for verification. Repeat all positive cases and a random fifth of first-pass negatives. Reverse and renumber the catalog and hide earlier choices. Intersect target identities.

`matched` restricts comparisons to scorable turns on the same channel. `shared_old` counts turns retaining an original target. `misses` applies a different filter. In the main sample, 534 turns have agreed targets, 207 on both channels. `first5to8` counts turns whose first match occurs at ranks five to eight. Later catalog snapshots can supply hindsight and agreement can favor obvious targets. Relabeling needs independent follow-up.
