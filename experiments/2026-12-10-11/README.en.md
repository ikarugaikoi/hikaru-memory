# When a reply seems to forget, where did the failure happen?

[中文](README.md) · **English** · [日本語](README.ja.md) · [Archive](../README.md) · [Reproduction](METHODS.md)

December 10–11, 2026. These offline studies used one personal memory system. The approaches below had insufficient evidence for adoption as defaults. They describe experiments, not the configuration of the public release.

## Three separate questions

We started by asking how to keep more history in a smaller context. The most useful outcome was a way to diagnose an apparent failure of memory.

| Stage | Question | Evidence to inspect |
|---|---|---|
| **Encoding and revision** | What survived writing and later editing? Were the speaker, conditions, corrections and uncertainty preserved? | Compare the source, first draft and subsequent revisions. |
| **Retrieval and delivery** | What did the model actually receive on this turn? | Check the opening context, candidate pool, selected events, selected utterances and final text after truncation. |
| **Utilization** | Did available evidence appropriately affect a decision or response? | Hold the scene fixed, vary the evidence and check for mistakes and unwelcome references. |

Suppose a user says “Please avoid outdoor plans when it rains” and later gets an outdoor itinerary for a rainy day. The system might have recorded only a love of the outdoors. It might have retained the condition but displayed only an entry title. Or the full request might have been visible and ignored. **The same behavior is consistent with all three failures.** Choosing an indoor plan without mentioning the past could be good use of memory. One suitable answer could also be a coincidence.

Wording affects both findability and interpretation. What the opening already contains changes the value of additional retrieval. Rewarding explicit mentions encourages gratuitous reminders. These studies cannot estimate the prevalence of each cause in everyday conversation.

For diagnosis, specify in advance which behavior the memory should change and when silence is appropriate. Work backwards from the delivered text to the original evidence. For a utilization test, compare intact evidence, its removal, removal of unrelated text of similar length, and restoration of the original sentence. Judge behavior blind. Check for duplicate cues elsewhere and qualifiers lost during restoration.

## 1. One-hop coverage did not preserve important distinctions

The description view displays every full description. The entry-point view shows selected entries and neighboring names. In the hybrid view each selected entry gets a full description, ordinary neighbors get short hints when available, and adjacent selected entries refer to one another by name. Isolates appear separately. One snapshot had 194 entries, 186 of them linked. A dominating set selects each linked node or at least one of its neighbors.

| Selection rule | Entries selected | Measured opening-section tokens |
|---|---:|---:|
| Greedy | 50 | 17,790 |
| Minimum cardinality, ties by source order | 49 | 16,719 |
| Lowest / highest fixed cost among 49-entry sets | 49 | 14,778 / 19,182 |
| Minimum weight, each entry priced independently | 51 | 14,904 |
| Adjust line costs for adjacent selected entries | 50 | 14,693 |
| Require every essential distinction with a display source | 146 | 38,011 |
| Full descriptions | — | 36,267 |

The same number of entries spanned a 4,404-token range. Independent costs overcharge hints when adjacent entries are selected together. The minimum-weight set exposed only 84 of 272 essential distinctions with display sources. Requiring them all exceeded the full-description cost. Labels came from a single pass. Solver optimality applies to the specified objective, with no guarantee of minimizing the final token count.

A separate annotation pass decoupled navigation from description length. Near half budget, allocating space by content with fixed entry points kept 130 more required distinctions but lost 20 association cues against the hybrid with extra hints. Flattening the same text put the navigation overhead near 1,107 tokens. Annotation units differ between studies.

**Even full descriptions had gaps.** Of 47 active correction-chain endpoints, 26 were fully visible in the description section, four lacked a qualifier, 16 were absent and one was unresolved. Other sections could contain copies.

In a separate budget study, 400 of 1,956 annotated units remained missing. For 398 there was no verified rendering anywhere. Two were incompatible with other choices under one version per entry. A larger budget alone could not fill those gaps. When preserving previously visible content, layout changes accounted for 1,099 of the 1,279 tokens saved.

## 2. Asking the writer to anticipate future cues had no consistent behavioral benefit

At historical writing points we crossed original or relaxed detail limits with and without a prompt to anticipate future recall. Another control hid the target description. Other opening sections, recent context and the current turn were retained.

- Fourteen of 32 planned drafts exceeded the 310-character limit. Only two of three main cases had all four valid conditions, both from one conversation. Under relaxed detail limits, adding the prompt reduced strict success by 25 percentage points in each case. There were only two to four continuations per cell.
- In a revision case, all four valid revisions lost an old cue. The historical revision kept it but exceeded the limit. Length and rewriting effects could not be separated.
- In a sentence ablation, appropriate use in one case fell from 2/4 to 0/4. Removing unrelated text left it at 2/4. Restoring the sentence in a different rewrite left it at 1/4. A second case showed no corresponding drop. Other sections could carry the cue, and restoring one sentence need not restore its qualifiers.

## 3. Finding an event, delivering an utterance and using it naturally

In a recognition check with the correct event among the options, judges were confident on two of five positives and uncertain on three. This did not test spontaneous use. Keeping fragments, contemporaneous thoughts and later identifications separate remains an encoding hypothesis. Inferred feelings were not treated as historical facts.

**An early multi-query result failed to generalize.** Taking the maximum of independently normalized query scores allocated 212 of 309 slots on 103 development cues to the earliest long events. Randomizing just the first-place ties gave an expectation near 76. Event-level reciprocal rank fusion (RRF) with separate sentence selection looked promising on five development positives. On cross-day repeated wording, the original query window vs local phrase-and-clause RRF gave 7/22 vs 3/22 and 30/69 vs 25/69 complete hits. Both the cues and task changed, confounding the comparison.

**Expansion terms displaced prior hits when given votes and control of sentence selection.** Of 91 questions, 77 yielded valid nonempty terms, five abstained and nine were invalid. Adding expansions to raw-query and explicit-term RRF changed complete delivery from 13 to 7, with zero gains and six losses. Swapping the ranking and sentence-selection stages attributed three distinct losses to each. Using expansion for nomination only, a four-event rule gave 57 → 58 on the same questions, with three gains and two losses. The fourth slot was introduced after observing a rank-four miss. This was exploratory.

### Freeze the rule and change the questions

Of 39 new queries, 15 used alternate unambiguous names for one entry or an explicit link between entries as proxy labels. No current utterance shared an alphanumeric bigram with any target utterance. The other 24 tested repeated wording across days. Each query yielded explicit and expanded terms in one independent generation. Expansions could only nominate candidates. Reranking never saw the source or score of those nominations.

| 13 valid semantic cases | Target event in pool | Event in final selection | Any target text | At least one whole target |
|---|---:|---:|---:|---:|
| Local only | 4 | 4 | 0 | 0 |
| Add explicit terms | 6 | 4 | 0 | 0 |
| Also add expansions | 8 | 3 | 0 | 0 |
| Go deeper on existing queries to match pool size, post hoc | 7 | 3 | 0 | 0 |

Expansion added 55 query–event pairs. The two newly found target events ranked ninth and nineteenth after reranking. One previously selected hit was displaced. Both additions were in early long records. Even for the expansion term that nominated each event, the best target utterance ranked only 54th and 55th within it.

**Even supplying the right event could not fix sentence selection.** Across 40 annotated utterances in all 15 cases, none ranked in the top three within its event under the frozen selector. The best rank was four and the median per-question best rank was 18. The fourth event contributed at most one utterance. Expanding the event pool alone could not get the evidence through. These retrieval results do not diagnose utilization.

Two semantic questions abstained. The repeat group had 19 valid, two abstaining and three invalid outputs. With local fallback for both types of missing terms, complete delivery before and after expansion was 0/15 for semantic cases and 19/24 for repeats. No repeat question changed status.

### Limits of this comparison

- The reranker favored rare wording absent from recent context and halved scores for the other speaker. In 12 of 15 semantic cases all targets came from the other speaker. Wording alone cannot explain the gap.
- Entry links are independent proxy labels. They do not establish that a reply should use an utterance. Excluding bigram overlap with the preceding 12 turns as well left only one semantic case.
- No query or target position had served as a registered earlier question or answer. Some had appeared inside earlier windows. Requiring neither endpoint to have been shown left one semantic case and two repeats. This was not a fully independent conversation-level test.

## 4. Adding navigation to full descriptions showed no reliable utilization benefit

In another snapshot, 57 minimum-weight entry points covered all 186 linked nodes but displayed just 179 of 327 edges. Neighbor names added 2,101 tokens against the neutral preface or 2,118 against the original. The prefaces account for the 17-token difference.

Three historically reconstructable scenes each received four independent continuations per condition. Judges first rated naturalness blind, then assessed correct use, fit, serious errors and intrusive references. Both judges had to pass a reply. Strict success was 0/12 for full descriptions and 0/11 with navigation, with one judgment missing for technical reasons. Each condition had ten natural replies with no observed use of the target episode. All scenes came from one conversation, two overlapped the draft experiment, and real distractor controls were scarce.

These data leave the general value of navigation open. **Record lack of explicit mention, lack of appropriate use and lack of usable evidence separately.** To study familiarity, first specify how the past should influence a choice, tone or judgment and when it should stay unspoken.

[Aggregate counts](observations.json) · [Scripts, input formats and reproduction limits](METHODS.md) · [Known limitations](../../docs/en/limitations.md)
