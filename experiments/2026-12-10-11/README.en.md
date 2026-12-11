# When Hikaru seems to forget, what should we check?

[中文](README.md) · **English** · [日本語](README.ja.md) · [Experiment archive](../README.md) · [Research notes](SOURCES.en.md) · [Reproduction guide](METHODS.md)

On December 10–11, 2026, we ran a series of offline experiments using records from a single personal installation of Hikaru. We found too little evidence to recommend any of the approaches below as the default. The experimental settings below differ from the defaults in the public release.

## Three questions to ask about a single reply

We started with a question about compression. How much of the past could we fit into a smaller context? The most useful lesson turned out to be how to trace an apparent memory failure back to its source.

Suppose you tell Hikaru, “Please don't plan outdoor activities for rainy days.” The forecast calls for rain, and Hikaru suggests a picnic. Perhaps the memory entry says only that you like the outdoors. Perhaps the entry includes the condition, but the model saw only the title. Or perhaps the model saw the whole request and suggested a picnic anyway. **All three failures look the same from the reply alone.**

| Stage | What to ask | What to check |
|---|---|---|
| **Encoding and revision** | What did the system record? Did later edits preserve who said what, under what conditions, and with what degree of certainty? | Compare the original evidence with the first draft and each revision. Pay particular attention to corrections. |
| **Retrieval and delivery** | Which parts of the record actually reached the model on this turn? | Inspect the initial context, candidate events, selected events and utterances, then the text that survived truncation. |
| **Utilization** | Did the available evidence shape the reply or action in a way that made sense here? | Keep the conversation fixed and vary the evidence. Check for factual errors and awkward references to the past. |

Hikaru might make good use of the request by suggesting an indoor activity without mentioning the earlier conversation. A single good suggestion could also be a coincidence. Rewarding only explicit references to the past would encourage Hikaru to bring it up too often.

The stages interact. How a memory is worded affects both how easily the system can find it and how the model interprets it. The value of an extra search depends on what the model already saw at the start of the conversation. These experiments can't tell us how often each kind of failure occurs in everyday use. [MemMA](https://aclanthology.org/2026.emnlp-main.2339/) also treats memory construction, retrieval and utilization as interdependent parts of a cycle.

**How to investigate a case.** First specify what the memory should change and when it would be better to leave it unspoken. Inspect the model's actual input, then trace it back through the revisions to the original record. To test utilization, compare replies with the evidence intact, with the relevant sentence removed, with an unrelated sentence of similar length removed, and with the original sentence restored. Keep the judges blind to the condition. If another section repeats the cue, or if restoring the sentence leaves out a qualification, it's hard to isolate that sentence's effect.

## 1. The graph covered every linked entry but left out key details

We compared three ways of presenting the memory entries at the start of a conversation.

- **Full descriptions** show the complete description of each entry.
- **Entry points** show a selection of entries and the names of their neighbors in the graph.
- **Hybrid** gives each entry point a full description and adds a short hint for each neighbor when available. If two entry points are neighbors, each lists the other by name alone.

One snapshot contained 194 entries. We listed isolated entries separately and considered the 186 that had links. We wanted each of these entries either to be an entry point or to have a direct link to one. A set of entry points that satisfies this condition is a *dominating set*. [Minimizing the number of entries and minimizing their total weight](https://orca.cardiff.ac.uk/id/eprint/181034/1/weighted-domination-models-and-randomized-heuristics.pdf) can yield different sets.

| Selection rule | Entry points | Tokens in this part of the initial context |
|---|---:|---:|
| Greedy selection | 50 | 17,790 |
| Minimum number of entry points, ties broken by source order | 49 | 16,719 |
| Lowest / highest total fixed weight among sets of 49 | 49 | 14,778 / 19,182 |
| Minimum total weight, with a fixed cost per entry point | 51 | 14,904 |
| Adjust line costs when adjacent entries are both selected | 50 | 14,693 |
| Preserve every essential distinction the available text can express | 146 | 38,011 |
| Full descriptions for comparison | — | 36,267 |

**Two selections of 49 entry points differed by 4,404 tokens.** A fixed weight overestimates the cost of hints when both ends of a link are entry points. We marked distinctions as essential if losing them would change the meaning, as with “always” and “only when it rains.” The available text could express 272 such distinctions. The minimum-weight dominating set preserved just 84. Requiring all of them took more tokens than printing every description in full. We annotated these distinctions only once. The solver optimized the cost function we gave it, which need not minimize the measured token count.

In a separate experiment, we chose the entry points independently of how much space each description received. At roughly half the original token budget, we held the entry points fixed and allocated space according to content. Compared with the hybrid version with extra hints, this preserved 130 more essential distinctions but lost 20 cues that might prompt an association. Displaying the same text as a flat list showed that the tree structure alone cost about 1,107 tokens. The two experiments used different units of annotation, so their counts can't be combined.

**Even the full descriptions had gaps.** We checked the latest correction in each of 47 active chains of revisions. The description section showed 26 in full, left out a qualification in four cases and omitted 16 entirely. One case remained unresolved. Other sections may have contained copies.

A separate test under a fixed budget showed why more space alone wouldn't always help. Of 1,956 pieces of information we had marked for inclusion, 400 were still missing. For 398, none of the candidate descriptions had been verified to contain the information. The other two conflicted with the requirement to choose a single version of each entry. When we required all previously visible information to stay visible, changes to the layout alone accounted for 1,099 of the 1,279 tokens saved.

## 2. Writing with future recall in mind didn't consistently improve replies

We first asked a reviewer to consider how someone might use the entry later. Some revisions lost cues that were present in the original, so we tried asking the writer to consider future use while drafting the entry.

[Fried and colleagues](https://aclanthology.org/N18-1177/) studied how a speaker could anticipate a listener's interpretation of an instruction. [MemSuit](https://arxiv.org/abs/2609.33417) examined how to preserve evidence for future questions in a summary. We borrowed the idea of writing with the reader's task in mind. We changed only the instructions and kept the actual future questions and answers hidden from the writer. The [research notes](SOURCES.en.md) explain where the designs differ.

We reconstructed the context in which each entry was first written. We varied the limit on detail (original or relaxed) and whether the writer was asked to consider what might bring the event to mind later. In a separate control, we hid the target description. We kept the rest of the initial context, the recent conversation and the current message unchanged.

- **First drafts.** Of 32 drafts, 14 exceeded the 310-character limit. Only two of the three main cases yielded valid drafts in all four conditions. Both came from the same long conversation. With the detail limit relaxed, adding the instruction lowered the success rate under our strict criteria by 25 percentage points in each case. We generated only two to four replies per condition per case.
- **Revisions.** In one case, all four valid rewrites lost a cue from the earlier draft. The revision actually made at the time kept the cue but exceeded the experimental length limit. We couldn't separate the effect of length from the effect of rewriting.
- **Removing a sentence.** In one case, appropriate use of the memory fell from 2/4 replies to 0/4 when we removed the relevant sentence. Removing an unrelated sentence left the result at 2/4. In a different rewrite, restoring the relevant sentence left the result at 1/4. A second case showed no such drop. Another section could still contain the cue, and restoring one sentence could leave out qualifications in the surrounding text.

## 3. Finding the event, showing the right words and using them naturally

In an early recognition test, we included the correct event among the choices. The judges confidently identified it in two of five cases and remained uncertain in the other three. A multiple-choice test tells us little about spontaneous use in conversation. We drew on [six studies of human memory](SOURCES.en.md) to ask whether it would help to keep separate records of fragments, thoughts at the time and connections made later. That idea is still untested. We treated inferred feelings as conjecture throughout.

### The early promise of multiple queries didn't hold up

For each query we normalized the scores separately, then took the highest score across queries. The earliest long events took 212 of the 309 available slots across 103 development cues. Breaking first-place ties at random would have reduced the expected count to about 76. The order used to break ties mattered.

We then combined event rankings using [reciprocal rank fusion (RRF)](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf) and selected utterances in a separate step. This looked promising on five development cases. We next tested whether the system could retrieve an earlier utterance when its wording recurred on another day. We counted a hit only when the model's input contained at least one complete target utterance.

| Retrieval method | First batch | Second batch |
|---|---:|---:|
| Original retrieval window using the current message | 7/22 | 30/69 |
| RRF with phrases and clauses extracted locally | 3/22 | 25/69 |

Both the source of the cues and the task changed, so we couldn't isolate the effect of the ranking formula.

### Extra search terms displaced earlier hits

We asked a model to extract terms that appeared in the conversation and suggest related terms for query expansion. Across 91 questions, it returned 77 valid, nonempty lists, deliberately left five blank and produced nine that failed validation.

On the 77 usable questions, RRF using the original message and explicitly mentioned terms delivered a complete target utterance in 13 cases. Letting expansion terms influence both event ranking and utterance selection reduced that to seven. **We gained no hits and lost six.** Varying the two steps separately traced three losses to event ranking and three others to utterance selection.

We next restricted expansions to adding candidates and reranked the pool using the current message and recent context. With up to four events allowed, we compared the same 77 questions with and without expansion. Adding expansion terms raised the number of complete hits from 57 to 58. That small net change hid three gains and two losses. We had added the fourth slot after seeing a target finish fourth, so this comparison was exploratory.

### Testing the fixed rule on new questions

We kept the rule fixed and selected 39 new queries. We scored two tasks separately.

- **Semantic association, 15 questions.** We identified related utterances using different names that clearly referred to the same entry or an existing link between two entries. The current message and each target utterance had no two-character sequence of letters or digits in common.
- **Repeated wording, 24 questions.** We looked for wording that recurred on a different day.

For each question, a single independent model call supplied both explicit terms and expansions. Expansions could add events to the candidate pool. The reranker had no access to the expansion scores or to which query had added an event.

| Method, 13 semantic questions with valid terms | Target event in pool | Target event selected | Any part of a target utterance visible | At least one target utterance visible in full |
|---|---:|---:|---:|---:|
| Local queries alone | 4 | 4 | 0 | 0 |
| Add explicit terms | 6 | 4 | 0 | 0 |
| Add expansion terms as well | 8 | 3 | 0 | 0 |
| Search deeper with the existing queries to match pool size (post hoc) | 7 | 3 | 0 | 0 |

Expansion added 55 query–event pairs to the pool. It found a target event for two more questions, but those events ranked ninth and nineteenth after reranking. One previously selected target also dropped out. Both new hits were among the earliest long records. Even when we ranked utterances using the very terms that had found those events, the best target utterances placed only 54th and 55th within their respective events.

**What if we gave the selector the correct event?** Across all 15 semantic questions, none of the 40 target utterances ranked in the top three within its own event. The highest any target placed was fourth. The median of the best ranks across questions was 18. The selector took at most three utterances per event and only the top one from the fourth event. Under these rules, expanding the pool alone couldn't get a target utterance to the model. This test tells us nothing about what the model would have done with one.

For two semantic questions the model deliberately returned no terms. For repeated wording, 19 lists were valid, two were deliberately empty and three failed validation. We fell back to local retrieval for empty and invalid lists. With or without expansions, complete utterances reached the model in 0/15 semantic cases and 19/24 repeated-wording cases. In the latter group, every individual outcome stayed the same.

### Limits of the comparison

- The reranker favored rare wording that appeared in the current message but was absent from recent context. It halved the scores of past utterances by the other speaker. In 12 of the 15 semantic cases, every target came from that speaker. This makes it hard to attribute the gap between tasks to wording alone.
- We chose the semantic targets independently of the retrieval system. A link between entries suggests a possible connection but can't tell us whether the reply should draw on it. Applying the same two-character exclusion to the preceding 12 utterances left just one semantic case.
- None of the current or target utterances had previously served as a registered test question or answer. Some had still appeared in earlier retrieval windows. Excluding any case where either side had been shown before left one semantic case and two repeated-wording cases. We had no fully independent test on conversations held out in their entirety.

## 4. Adding links to full descriptions didn't reliably improve memory use

[Iterate Until Retrieved](https://aclanthology.org/2026.emnlp-industry.196/) distinguishes finding a factual correction in a business knowledge base from using it in an answer. Conversation adds another question. Would bringing up the past be welcome here?

In another snapshot, we kept every description and listed neighboring names under selected entry points. A minimum-weight dominating set of 57 entry points covered all 186 linked entries but showed only 179 of the 327 links. Adding navigation cost 2,101 tokens compared with the full descriptions and a neutral introduction, or 2,118 compared with the original introduction. The wording of the introductions accounted for the 17-token difference.

We could reliably reconstruct the graph for three points in a past conversation. At each point we generated four independent replies per condition. Two judges first rated how natural the replies sounded without knowing the condition. They then checked whether each reply used the memory correctly, fit the conversation, contained a serious error or brought up the past awkwardly. A reply had to satisfy both judges on all criteria to count as a strict success.

| Initial context | Strict successes / replies assessed | Natural replies with no observed use of the target event |
|---|---:|---:|
| Full descriptions | 0/12 | 10 |
| Full descriptions with links | 0/11 | 10 |

One assessment was missing for technical reasons. All three cases came from the same conversation, two also appeared in the first-draft experiment, and we had too few controls with genuinely unrelated material.

This small study leaves the broader value of graph navigation open. **Did Hikaru mention the past? Did the memory influence the reply appropriately? Did usable evidence reach the model?** Record those answers separately. To study whether Hikaru seems to know someone well, decide in advance which choices, tone or judgments should reflect their shared history and when it would be more natural to leave that history unspoken.

## What did our scoring assume?

Looking back at these two days of experiments, we noticed an assumption behind every attempt to judge memory use from a single reply. **If the model used a memory successfully, a judge should be able to spot some trace of it in the reply.**

That assumption makes it easy to miss what never happened. Remembering an earlier explanation might spare someone a repeated question. Knowing they would rather leave a subject alone might keep Hikaru from asking a follow-up. A judge sees only the reply, never the question Hikaru might otherwise have asked. Even identical replies with and without the memory leave two possibilities open. Hikaru may have taken the memory into account and left it unspoken, or it may have played no part. Conversely, even an accurate recollection can be an unwelcome interruption.

### Revisiting the 20 natural replies in the graph experiment

The strict success rates were **0/12** with full descriptions alone and **0/11** with links added. In each group, 10 replies sounded natural but showed no sign of drawing on the target event. **We have no basis for rescoring those 20 replies as successful instances of implicit memory use. Nor do we have enough evidence to classify all 20 as failures to use memory.**

Several explanations fit what the judges observed, and some could overlap.

- The model overlooked the memory.
- It noticed the memory and judged that the moment did not call for mentioning it.
- The memory changed how it understood the user’s current message.
- The memory helped it avoid an inappropriate response.
- Other memories in the initial context were already enough to produce the same behavior.

The experiment varied whether links accompanied the full descriptions. Both groups retained the target memory and other cues that might have served the same purpose. We did not separately remove the target memory and those alternative cues in the same scene to see how behavior changed. The available controls cannot distinguish these explanations or tell us how often each applied across the 20 replies. The original scores stand.

In a follow-up, we could specify in advance what the memory should change, what it should help Hikaru avoid and when the subject is best left alone. We could then repeat the same scene with and without the evidence and check, for example, whether Hikaru asks fewer redundant questions. For an individual reply, a valid judgment would be **“The response was appropriate. We can’t tell whether the memory contributed.”** The comparison can estimate how providing the memory affects behavior while leaving the reason for any single omission unresolved.

[Aggregate counts](observations.json) · [Scripts, input formats and reproduction limits](METHODS.md) · [Known limitations](../../docs/en/limitations.md)
