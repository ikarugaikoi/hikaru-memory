# Offline reproduction

[中文研究记录](README.md) · [Study](README.en.md) · [日本語の記録](README.ja.md)

**复现范围**　第一条命令从真实实验的匿名频数重算统计。其余示例均为合成数据。原对话、图谱、向量、模型输出和逐题标识不公开，外部读者无法重新生成私人实验。可以用自己的数据运行相同的选择规则。

**再現範囲**　最初のコマンドで、実験の匿名集計から各段階の件数を再計算できる。他の例はすべて合成データ。個別の対話、グラフ、ベクトル、モデル出力、設問 ID は非公開のため、元の実験を最初からやり直すことはできない。選択規則は手元のデータでも試せる。

Run from the repository root. Python 3.12 was used for the checks. These commands read local files, print aggregate results or synthetic graph indices and make no network calls. No account, embedding model or running Hikaru instance is needed.

```bash
cd experiments/2026-12-10-11
python3 -B report.py
python3 -B replay.py scores.example.json
python3 -B features.py text.example.json
python3 -B gates.py graph.example.json
python3 -B -m unittest -v
```

The first four commands only need the standard library. Two tests skip when SciPy is absent. For the optional integer programs, the tested versions were NumPy 2.3.5 and SciPy 1.17.1.

```bash
python3 -B gates.py graph.example.json --milp
python3 -B variants.py variants.example.json
```

Keep any personal input files outside the repository. These examples do not read production paths. No files under this directory are needed by the running memory system.

## What can be reconstructed

| Input | What runs | What stays private |
|---|---|---|
| [observations.json](observations.json) | Paired gains and losses, stage counts, navigation costs and response judgments in [report.py](report.py) | All source material, dates of turns, case keys, prompts and generated text |
| [scores.example.json](scores.example.json) | Event ranking, pools, controlled comparisons, truncation and delivery in [replay.py](replay.py) | Real score matrices, timestamps and evidence positions |
| [text.example.json](text.example.json) | Character BM25, supplied semantic scores, novelty and speaker weighting in [features.py](features.py) | Real utterances, vectors and term lists |
| [graph.example.json](graph.example.json) | Exact small graph enumeration or optional integer programming in [gates.py](gates.py) | Real topology, names and line costs |
| [variants.example.json](variants.example.json) | Missing sources vs incompatible alternatives in [variants.py](variants.py) | Real drafts and evidence annotations |

The public port was cross-checked locally against the frozen selector using its original first-stage score rows. Across the earlier 77 and later 39 questions, all 812 comparisons of event IDs, utterance positions and assigned character counts matched. Seven windows per question were checked, covering the two-seed baseline and three- and four-event readings for local, given and expanded pools. The relevance calculation was also checked on the later 39 with the same contextual scores. The exported outcome histograms matched exactly. This does not validate a fresh model run, alternative tokenizers, the public BM25 implementation bit for bit, or a new corpus.

## Anonymous frequencies

A key is an outcome pattern, never a case ID. The integer value is the number of questions with that pattern. Patterns preserve pairing across methods without chronology. The earlier and later groups have different labels and denominators. Never add them as independent replications.

- **earlier** contains two time blocks of 17 and 60 usable queries. The four digits are binary full-delivery results for RRF with explicit terms, RRF with explicit and expanded terms, and the corresponding two four-event reranked variants. For instance, `1011` means only the second method missed. The four-event variant was designed after seeing failures in this sample.
- **new** uses four columns in the order local, given, expanded, deeper. Each digit is the last stage reached. 0 means no target event in the pool, 1 in the pool only, 2 selected event only, 3 some target characters visible, 4 at least one complete target utterance. For instance, `2211` means that the last two methods still nominated a relevant event but did not display it. Counts at threshold 2 include all 2, 3 and 4 results. The primary paired comparison uses the ok stratum. The fallback calculation also includes abstentions and validation failures, with local results used on both sides.
- **navigation** holds aggregate input-cost measurements and unordered pairs of judge votes. Each five-bit vote records naturalness, use, fit, serious error and intrusive insertion, in that order. Strict success needs two `11100` votes. A technical failure is missing, never a negative vote. Multiple replies share a scene. These are descriptive counts, not independent trials.

Expected checks include 13 → 7 and 57 → 58 for the two earlier comparisons. In the later eligible semantic group, given → expanded moves pool hits from 6 to 8, selected events from 4 to 3 and whole utterances from 0 to 0. Both graph arms have zero strict successes, with 12 and 11 scorable replies.

## Supplying your own replay cases

The JSON input is a list of independent positive cases. Decide on evidence and exclusions before computing scores. Split the chronological record at the current utterance. Reserve the preceding 12 utterances for context and exclude them and all later material from every candidate row, including neighboring sentences, IDF counts, vector normalization and event summaries. In the study, a new local day, session change or gap over 20 minutes started a new event. An undated early section used coarse pre-existing divisions. Use explicit event boundaries for your own input.

### Score interface

For each case, keep a separate zero-based `targets` list of acceptable historical utterance positions. The selector only receives `input`.

- `events` and `lengths` are parallel arrays in chronological order. Use nondecreasing integer event IDs, at least three events and positive character counts. Character budgets exclude headers and formatting.
- `local`, `given` and `expanded` are lists of score rows, each over the same historical turns. Larger scores rank first. The first local row is the whole query. The other two lanes contain only additional rows. Explicit terms came from the current utterance or recent context. Expansions were alternative names, categories, details or translations proposed without seeing the target, future messages or retrieval results.
- `relevance` is one fixed per-turn score vector calculated independently of all expansions and candidate-set sizes. It also controls sentence selection. The code keeps the event maximum and resolves ties by chronological order.
- The synthetic score example deliberately admits a target event but ranks its target utterance fourth inside it. Its expanded four-event result is `[1, 1, 0, 0]` in the order pool, selected event, visible utterance, complete utterance.
- The `within_true_event` diagnostic ranks each labeled target against every utterance in its own event with the frozen relevance scores, even when the event never made the pool. It counts targets and questions separately. Zero targets in the top three rules out delivery by this selector even with perfect event selection. A high rank alone cannot guarantee delivery because of the fourth-slot rule and truncation. Labels enter only after retrieval. The example gives best rank 4.
- For direct RRF and the baseline, no separate nomination pool exists. The first count repeats the selected-event count. RRF uses the sum of `1 / (60 + rank)` over one-based ranks. Raw-query order breaks ties. In the earlier comparison only the raw query and explicit or expanded terms vote. The baseline reserves two raw-query seats and fills the third by local RRF.
- For reranking, union the top three events per local query and the baseline seats, then add the top three per eligible term. The deeper control uses the same number of distinct events as expansion on each question, taking rank four onwards in round-robin order over the original queries. All four pools use the same relevance scores.
- Each of the best three events receives up to 400 characters across its three highest scoring utterances. Redistribute unused shares within the event. When the total is below 1,200 and a fourth event exists, take its best utterance. If necessary remove the weakest third sentence first to stay within nine utterances. Apply the remaining budget and the 400-character cap. Do not use target labels to determine whether to add the fourth event.

### Text and similarity interface

The text adapter uses structured `history`, twelve recent strings in `prefix`, one `current` turn, optional `pieces`, `given`, `expanded`, and a separate `targets` list. Supply frozen terms without answer leakage. The local query list is the whole utterance, up to four literal fragments and four punctuation-delimited clauses, deduplicated after normalization. See `local_queries` for their exact order. The synthetic example uses invented similarities.

In `hybrid` mode, each row of `cosines` corresponds to a query in local, given, expanded order. Columns align with history. The private study used the maximum BGE-M3 cosine over chunks of a historical utterance. BM25 uses character bigrams, k1 = 1.2 and b = 0.75. Scale positive lexical scores and all cosine scores separately to [0, 1] within the historical prefix. The per-query nomination score is their maximum.

For the raw query, average the two channels. Blend this score with `context_cosines` at 80/20 after scaling. The context profile was a weighted mean of normalized utterance vectors from the same event among the previous twelve, with weights halving every three positions. The supplied values are dot products with that profile. Set the field to null when there is no such context. The explicit `lexical` mode skips embeddings and semantic context and is a separate ablation.

Match contiguous alphanumeric sequences of length 2–16 after NFKC, case folding and whitespace removal. Skip spans seen in the prefix. Score a match by length times `log((events + 1) / (matching_events + 0.5))`. For each utterance take the maximum and normalize by the best in history. Combine 75% novelty and 25% contextual score, falling back to contextual score when nothing matched. Halve the final score for other speakers. This design is deliberately preserved with its known bias against paraphrases and other speakers.

## Opening and writing controls

Graph node rows contain additive integer costs for a full entry, name-only reference and reference with a hint. Undirected links are deduplicated. Isolates are counted separately. Each linked node must be selected or adjacent to a selected node. The fixed objective charges all neighbors at the hint rate. The layout objective removes both unnecessary hints on every edge between gates. The example gives layout costs 102, 88 and 78 for minimum cardinality, fixed cost and layout cost. Exhaustive search handles up to 16 linked nodes. The optional solver uses binary variables for gates and for both endpoints being selected. Ties may choose different optimal sets. The example omits recency headings and provider token accounting.

The variant solver selects exactly one pre-checked alternative per entry. It first minimizes missing required units, then proxy cost. A penalty larger than all possible display costs makes that ordering explicit. This is a portable diagnostic version. The historical fallback used a fixed penalty of 1,000 per omission and an independent check of the rendered result. In the example one unit is absent everywhere and another is incompatible with the other required choices. Neither script assesses the truth of a description or the quality of a reply.

Historical model calls, manual exclusions, semantic annotations, private source adapters and live integrations are intentionally outside this distribution. No experimental result here constitutes a deployed change.
