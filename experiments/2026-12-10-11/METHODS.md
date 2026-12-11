# How to reproduce the results offline

[中文研究记录](README.md) · [Report](README.en.md) · [日本語の実験報告](README.ja.md) · [论文](SOURCES.md) · [Research notes](SOURCES.en.md) · [参考文献](SOURCES.ja.md)

**复现范围**　`report.py` 从真实实验的匿名频数重算统计。其余示例均为合成数据。原对话、图谱、向量、模型输出和逐题标识不公开，外部读者无法重新生成私人实验。可以用自己的数据运行相同的选择规则。

**再現できる範囲**　`report.py` で、匿名の集計データから実験の各段階の件数を再計算できます。他の例はすべて合成データを使っています。元の会話、グラフ、ベクトル、モデルの出力、設問 ID は非公開のため、元の実験を一から再現することはできません。手元のデータで同じ選択方法を試すことはできます。

**What you can reproduce.** Run `report.py` to recalculate the published counts from anonymized frequencies. The other examples use synthetic data. You can test the selection rules on your own data, but the private conversations and model outputs needed to rerun the original experiments are unavailable.

Start in the repository root. We tested these commands with Python 3.12. They run offline without an account, an embedding model or a running instance of Hikaru.

```bash
cd experiments/2026-12-10-11
python3 -B report.py
python3 -B replay.py scores.example.json
python3 -B features.py text.example.json
python3 -B gates.py graph.example.json
python3 -B -m unittest -v
```

The four scripts above require only the Python standard library. The test suite skips two tests if SciPy is unavailable. We tested the optional integer programming examples below with NumPy 2.3.5 and SciPy 1.17.1.

```bash
python3 -B gates.py graph.example.json --milp
python3 -B variants.py variants.example.json
```

Keep personal input files outside the repository. The scripts read only the files you specify or the bundled counts. Hikaru runs independently of this directory.

## What each example checks

| Input | What the script checks | What stays private |
|---|---|---|
| [observations.json](observations.json) | Paired gains and losses, stage counts, navigation costs and response judgments in [report.py](report.py) | All source material, dates of turns, case keys, prompts and generated text |
| [scores.example.json](scores.example.json) | Event ranking, pools, controlled comparisons, truncation and delivery in [replay.py](replay.py) | Real score matrices, timestamps and evidence positions |
| [text.example.json](text.example.json) | Character BM25, supplied semantic scores, novelty and speaker weighting in [features.py](features.py) | Real utterances, vectors and term lists |
| [graph.example.json](graph.example.json) | Exact small graph enumeration or optional integer programming in [gates.py](gates.py) | Real topology, names and line costs |
| [variants.example.json](variants.example.json) | Missing sources vs incompatible alternatives in [variants.py](variants.py) | Real drafts and evidence annotations |

We ran the public code and the original selector side by side using the same first-stage scores. We checked seven retrieval windows for each of the 77 earlier and 39 later questions. One window came from the baseline. The other six used three or four events from each of the `local`, `given` and `expanded` pools. **All 812 windows matched** on event IDs, utterance positions and the number of characters allocated to each utterance.

For the later 39 questions we also checked the relevance calculation using the same context scores. The aggregate outcome counts matched exactly. These checks don't establish that the public BM25 implementation is bit-for-bit identical to the original or that we'd get the same results with fresh model outputs, a different tokenizer or another corpus.

## Reading the anonymized counts

Each key represents a pattern of outcomes across methods. Its value tells you how many questions followed that pattern. This preserves the paired comparisons without revealing question IDs or chronology. The earlier and later groups use different labels and denominators. Analyze them separately.

- **earlier** contains two batches of usable queries, 17 in the first and 60 in the second. Each digit indicates whether a complete target utterance reached the model. The first two digits record RRF results for the original query plus explicit terms, first without and then with expansion terms. The last two cover the corresponding methods after reranking with up to four events. For instance, `1011` means only the second method missed. The four-event variant was designed after seeing failures in this sample.
- **new** uses four columns in the order local, given, expanded, deeper. Each digit records the furthest stage reached. A 0 means the target event never entered the pool. A 1 means it entered but wasn't selected. A 2 means the event was selected but no target text was visible. A 3 indicates partial text, and a 4 means at least one target utterance was visible in full. For instance, with `2211` all four methods found a relevant event, but only the first two selected it. None showed the target text. Counts at threshold 2 include all 2, 3 and 4 results. The main paired comparison includes only questions with valid, nonempty term lists (the `_ok` groups). For the fallback comparison we also include empty and invalid lists, substituting local retrieval on both sides of each pair.
- **navigation** contains input token counts and pairs of ratings from the two judges. Each five-bit vote records naturalness, use, fit, serious error and intrusive insertion, in that order. Strict success needs two `11100` votes. We exclude missing ratings caused by technical failures. Several replies come from the same point in a conversation, so the counts describe the sample and should not be treated as independent trials.

To check your output, look for 13 → 7 and 57 → 58 in the two earlier comparisons. In the 13 later semantic cases with valid lists, adding expansions increased pool hits from 6 to 8 but reduced final event hits from 4 to 3. Neither method delivered a complete target utterance. In the navigation study, none of the 12 replies assessed without links or the 11 assessed with links met the strict criteria.

## Supplying your own replay cases

Supply a JSON list of cases, each with at least one known target utterance. Decide on evidence and exclusions before computing scores. Split the chronological record at the current utterance. Reserve the preceding 12 utterances for context. Build the candidate pool using only earlier material. Apply the same cutoff when selecting neighboring utterances, counting document frequencies, normalizing vectors and summarizing events. In the study, a new local day, session change or gap over 20 minutes started a new event. An undated early section used coarse pre-existing divisions. Use explicit event boundaries for your own input.

### Score interface

For each case, keep a separate zero-based `targets` list of acceptable historical utterance positions. The selector only receives `input`.

- `events` and `lengths` are parallel arrays in chronological order. Use nondecreasing integer event IDs, at least three events and positive character counts. Character budgets exclude headers and formatting.
- `local`, `given` and `expanded` are lists of score rows, each over the same historical turns. Larger scores rank first. The first local row is the whole query. Use `given` and `expanded` only for additional queries. Explicit terms came from the current utterance or recent context. Expansions were alternative names, categories, details or translations proposed without seeing the target, future messages or retrieval results.
- `relevance` is one fixed per-turn score vector calculated independently of all expansions and candidate-set sizes. It also controls sentence selection. An event takes the highest score among its utterances. Ties go to the earlier event.
- In the synthetic example, the selector picks the right event but ranks the target utterance fourth within it. Its expanded four-event result is `[1, 1, 0, 0]` in the order pool, selected event, visible utterance, complete utterance.
- The `within_true_event` diagnostic ranks each labeled target against every utterance in its own event with the frozen relevance scores, even when the event never made the pool. It counts targets and questions separately. Zero targets in the top three rules out delivery by this selector even with perfect event selection. A high rank alone cannot guarantee delivery because of the fourth-slot rule and truncation. Labels enter only after retrieval. In this example the best rank is 4.
- For direct RRF and the baseline, no separate nomination pool exists. The first count repeats the selected-event count. RRF uses the sum of `1 / (60 + rank)` over one-based ranks. Raw-query order breaks ties. In the earlier comparison only the raw query and explicit or expanded terms vote. The baseline keeps the top two events from the original query and uses local RRF to choose a third.
- For reranking, combine the baseline events with the top three events from each local query. Add the top three for each eligible term. The `deeper` control matches the number of distinct events in the expanded pool for each question. It cycles through the original queries, taking the fourth-ranked event from each, then the fifth, and so on. All four pools use the same relevance scores.
- Allocate up to 400 characters to each of the top three events, divided among its three highest-scoring utterances. Redistribute unused shares within the event. In the four-event variant, if the total is below 1,200 characters and a fourth event exists, take its highest-ranked utterance. If all nine slots are full, first drop the lowest-scoring of the three third-ranked utterances. Apply the remaining budget and the 400-character cap. Do not use target labels to determine whether to add the fourth event.

### Text and similarity interface

The text adapter uses structured `history`, twelve recent strings in `prefix`, one `current` turn, optional `pieces`, `given`, `expanded`, and a separate `targets` list. Choose the terms before looking at the answers and keep them fixed. The local query list is the whole utterance, up to four literal fragments and four punctuation-delimited clauses, deduplicated after normalization. See `local_queries` for their exact order. The example uses synthetic similarity scores.

In `hybrid` mode, each row of `cosines` corresponds to a query in local, given, expanded order. Columns align with history. The private study used the maximum BGE-M3 cosine over chunks of a historical utterance. BM25 uses character bigrams, k1 = 1.2 and b = 0.75. Scale positive lexical scores and all cosine scores separately to [0, 1] within the historical prefix. The per-query nomination score is their maximum.

For the raw query, average the two channels. Blend this score with `context_cosines` at 80/20 after scaling. The context profile was a weighted mean of normalized utterance vectors from the same event among the previous twelve, with weights halving every three positions. The supplied values are dot products with that profile. Set the field to null when there is no such context. The explicit `lexical` mode skips embeddings and semantic context and is a separate ablation.

Match contiguous alphanumeric sequences of length 2–16 after NFKC, case folding and whitespace removal. Skip spans seen in the prefix. Score a match by length times `log((events + 1) / (matching_events + 0.5))`. For each utterance take the maximum and normalize by the best in history. Combine 75% novelty and 25% contextual score, falling back to contextual score when nothing matched. Halve the final score for other speakers. This design is deliberately preserved with its known bias against paraphrases and other speakers.

## Opening and writing controls

Each row in `nodes` lists three integer costs that can be added across lines. They correspond to a full entry, a name alone and a name with a hint. Undirected links are deduplicated. Isolates are counted separately. Each linked node must be selected or adjacent to a selected node. The fixed-cost calculation includes a hint for every neighbor. The layout calculation omits both hints whenever two entry points share an edge. The example gives layout costs 102, 88 and 78 for minimum cardinality, fixed cost and layout cost. Exhaustive search handles up to 16 linked nodes. The optional solver uses binary variables to record which entries are selected and which edges have both endpoints selected. If several sets tie, the two solvers may return different optimal sets. The example omits recency headings and provider token accounting.

The variant solver selects one verified alternative per entry. It minimizes the number of missing requirements first, then the estimated display cost. A penalty larger than all possible display costs makes that ordering explicit. This is a portable diagnostic version. The historical fallback used a fixed penalty of 1,000 per omission and an independent check of the rendered result. In the example one unit is absent everywhere and another is incompatible with the other required choices. Neither script assesses the truth of a description or the quality of a reply.

The release omits the original model calls, manual exclusions, semantic annotations, private data adapters and live integrations. These experiments made no changes to the running system.
