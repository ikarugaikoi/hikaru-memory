# Does a retrieved memory help the next reply? Eight studies

[中文](README.md) · **English** · [日本語](README.ja.md)　｜　2026-12-20 · [Experiment index](../README.md) · [Methods, data and reproduction](METHODS.en.md)

[Last time](../2026-12-19/README.en.md) we held the replies fixed and changed what the judge could see. This time we first changed what the writer could see and compared three replies to the same message.

Imagine you were debating whether a poster needed a title. The next day you say, “I made another version.” Hikaru could ask, “What did you change?” or “Did you keep the title after all?” The second sounds more familiar. What if you wanted to talk about the colors?

That example is invented. The counts below come from offline studies. **Having evidence, sounding familiar and knowing when to leave something unsaid can yield different verdicts.**

1. [Does remembering more make a better reply?](#reply)
2. [How far above chance is 94%?](#bank)
3. [When do six more messages hurt retrieval?](#context)
4. [Why can the same rewrite help one search and hurt the other?](#rewrite)
5. [Found, delivered, used. How far apart are they?](#delivery)
6. [Why did a connected memory miss the top four?](#graph)
7. [When does yesterday’s experience lead us astray?](#state)
8. [What if the answer key is questionable?](#labels)

<a id="reply"></a>

## 1　Does remembering more make a better reply?

On 40 random turns from one long conversation, Hikaru searched on eight. We separately selected 20 challenges with relevant past evidence. Each got one reply per condition. All three could search, including C, which could still consult other records.

| Condition | Sufficient evidence | Explicit detail | Immediate need met |
| --- | ---: | ---: | ---: |
| A　Search on demand | 4/20 | 4/20 | 19/20 |
| B　Key source supplied | 20/20 | 10/20 | 19/20 |
| C　Key sources withheld | 0/20 | 2/20 | 19/20 |

The two fours in A overlap on only two questions. On two others the evidence was there but the detail went unmentioned. On another two the detail appeared without enough visible support.

With separately selected history, a blind judge gave B **10 wins, 7 losses and 3 unresolved** against A overall. For rapport that became **12/3/5**. For tact it became **3/7/10**, in the same order.

We would keep two questions separate. Does she have grounds for saying this? Is it worth bringing up now? The judge was a model, its references partly overlapped B’s sources, and 20 selected cases cannot establish a person’s preferences.

Data　[answers.csv](data/answers.csv) · [preferences.csv](data/preferences.csv) · [random_sample.csv](data/random_sample.csv)

<a id="bank"></a>

## 2　How far above chance is 94%?

Ayame stores lessons from earlier exchanges. In the first bank there were only four. We picked four past interactions per message and took the union of their linked lessons. At least one target came back on 34 of 36 messages.

<details>
<summary>How many hits would four random interactions give?</summary>

**32.98 on average.** Common lessons recur across many interactions. With independent draws across questions the central 95% range for the total is 30–35. That includes 34.

</details>

| Selection | Any / 36 | All / 36 | Individual targets / 44 |
| --- | ---: | ---: | ---: |
| Match both speakers | 34 | 30 | 38 |
| Match incoming text only | 35 | 30 | 37 |
| Expected, four random draws | 32.98 | 29.47 | 37.05 |
| Most frequent, matched output size | 35 | 31 | 39 |

Matching both speakers recovered **37/38** frequent targets and **1/6** rare ones. One common match can earn full credit on a multi-target turn. We now also count complete sets and rare misses. The labels here came from retrospective source links.

Several studies below reuse the same turns. Of 594 main turns, 550 had first-pass targets. Yuugao had 263 and Ayame 528, with 241 in common.

Data　[small_bank.csv](data/small_bank.csv) · [frequency.csv](data/frequency.csv)

<a id="context"></a>

## 3　When do six more messages hurt retrieval?

“What about that one?” needs a little context. We gave the search engine up to six earlier messages. Yuugao retrieves the subject under discussion and Ayame retrieves potentially relevant lessons. Each gets four places. A turn scores once if at least one labeled target is found.

| Earlier messages | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Yuugao / 263 | 82 | 82 | 90 | 85 | 84 | 80 | 75 |
| Named only earlier / 44 | 9 | 18 | 20 | 23 | 25 | 24 | 25 |
| Ayame / 528 | 311 | 292 | 285 | 291 | 278 | 277 | 281 |
| Either / 550 | 356 | 339 | 340 | 339 | 332 | 323 | 327 |

Six messages lifted hits from 9 to 25 when the name occurred only earlier. Across 263 turns they recovered 37 and displaced 44. **The group that needed context most was a poor guide to a universal default.**

Two messages led on this set, up eight turns. The 95% day-bootstrap interval was −2.2 to +8.6 percentage points. Picking the length after seeing the labels could reach 141 hits. All lengths worked for 33 turns and none worked for 122. The 141 is a hindsight ceiling.

Data　[windows.csv](data/windows.csv) · [coverage.csv](data/coverage.csv)

<a id="rewrite"></a>

## 4　Why can the same rewrite help one search and hurt the other?

We asked Claude to read the context and write one search query. In the invented poster example, “What about that one?” might become “Did we settle on a title for the poster?” The subject is clearer, while the conversational tone may have changed. The experiment measures ranking and cannot establish the mechanism.

| Input and fallback | Yuugao / 263 | Ayame / 528 | Either / 550 | Both / 241 |
| --- | ---: | ---: | ---: | ---: |
| Indexed message | 84 | 324 | 368 | 40 |
| Rewrite, indexed fallback | 107 | 303 | 364 | 46 |
| Redacted message | 82 | 311 | 356 | 37 |
| Rewrite, redacted fallback | 107 | 298 | 359 | 46 |

Against the indexed input, Yuugao gained 45 turns and lost 22. Ayame gained 75 and lost 96. Rewriting only for Yuugao gave **377/550** on either channel, up nine, with an interval spanning zero.

Indexed messages had headers and the rewrite used redacted text. Under matched encoding without headers, the combined result moved from 356 to 359, even reversing the sign of the net change. Both comparisons favored the rewrite for Yuugao and gave a lower point estimate for Ayame. We kept the option of separate queries.

Data　[queries.csv](data/queries.csv)

<a id="delivery"></a>

## 5　Found, delivered, used. How far apart are they?

We replayed 679 labeled turns in order, assuming the interaction bank already existed. We added the everyday delivery rules one step at a time.

| Ayame delivery stage | Turns hit | Rate |
| --- | ---: | ---: |
| Top four with archived vectors | 421 | 62.0% |
| Re-encode current message | 409 | 60.2% |
| Also skip short messages and closings | 387 | 57.0% |
| New this turn after deduplication | 234 | 34.5% |
| This turn or recently | 548 | 80.7% |

In **314 of those 548 turns** the match occurred only earlier. Deduplication can save repetition or make a memory arrive too early. We do not know whether it still mattered at reply time. The 80.7% cannot measure how often agreements were honored.

Raising the similarity threshold from 0 to 0.50 reduced new items per turn from 2.21 to 1.93 over all 753 turns. Current hits fell from 234 to 218 and recent-inclusive hits from 548 to 522. That is 213 fewer items. The cost of any distraction they caused remains unknown.

Data　[thresholds.csv](data/thresholds.csv)

<a id="graph"></a>

## 6　Why did a connected memory miss the top four?

On 229 turns with a target named neither now nor earlier in the window, a candidate had a direct edge to a target on 130 turns. Including recent topics raised this to 193. With so many paths available, we boosted neighbors and then reserved places for them.

| Ranking | Hits / 263 | Recovered / lost vs recency |
| --- | ---: | ---: |
| Recency | 91 | 0 / 0 |
| Plus one hop, weight 0.5 | 92 | 3 / 2 |
| Double weight to 1.0 | 92 | 12 / 11 |
| Reserve one place | 88 | 10 / 13 |
| Reserve two places | 86 | 17 / 22 |

Across 263 turns, recency alone took us from 84 to 91. One more hop **changed 70 shortlists, recovering three turns and losing two**. Doubling the weight changed 195 lists for the same net gain of one. Once a path exists, the problem is picking the right neighbor. We set fixed quotas aside.

Data　[edges.csv](data/edges.csv) · [graph.csv](data/graph.csv)

<a id="state"></a>

## 7　When does yesterday’s experience lead us astray?

You can rerun the numerical simulation from scratch. Keep just the sign of one noisy observation and later receive a new cue. With a stable relationship that bit reduced mean squared error by **15.9%** relative to carrying nothing. When the new coefficient was independent, blindly reusing the bit increased error by **15.9%**. The break-even correlation was 0.5.

We also built two synthetic histories of 198 sentences each. Both use the same sentences, swapping eight continuations for one topic. For each of 72 fresh prompts in both histories we chose between two endings.

| Continuation rule | Correct / 144 | Both right / 72 | Both wrong / 72 |
| --- | ---: | ---: | ---: |
| Current prompt | 72 | 0 | 0 |
| Learn adjacent transitions | 118 | 46 | 0 |
| Successor of nearest old sentence | 123 | 55 | 4 |

Looking only at the prompt yields the same answer in both histories. Learning transitions got both worlds right on 46 prompts. Nearest-neighbor lookup got both right on 55 and both wrong on four. It led on all nine orders. These are predictions of an author’s arranged continuations. Personal conversational quality remains an open question.

Data　[scalar.csv](data/scalar.csv) · [language.csv](data/language.csv)

<a id="labels"></a>

## 8　What if the answer key is questionable?

We once used a convenient proxy. An old subject mentioned in the next reply counted as something worth recalling beforehand. By that rule, 292 turns missed the top eight. Two could not be reviewed. For the other 290 we hid the continuation, rankings and old answer key. A judge selected targets from prior records. We reversed the catalog and repeated all first-pass positives and a random fifth of negatives.

| Shared selections across both passes | Turns |
| --- | ---: |
| Includes an original subject | 23 |
| Other subjects only, possibly with lessons | 97 |
| Lessons only | 135 |
| No shared target, including empty first passes | 35 |

On a separately filtered set of 155 turns scorable under both keys, **the same rankings** scored 23 hits under the old labels and 50 with the intersection of the two reviews. These 155 and the 290 above use different filters. The two counts of 23 measure different things.

Both passes used the same model. A catalog can prime the judge and agreement can favor obvious targets. The 35 turns without a shared target remain open. Before changing a retriever after a miss, we want to ask what the missing memory would have helped with at the time.

Data　[misses.csv](data/misses.csv) · [relabel.csv](data/relabel.csv) · [double_review.csv](data/double_review.csv)

## Offline checks

Run `python3 replay.py` here to check all eight sections with the standard library. With NumPy, `python3 synthetic.py` reruns the simulation and synthetic language experiment in section 7. Real-context results are aggregates. Individual replies and semantic judgments cannot be reconstructed.

[Methods, data and reproduction](METHODS.en.md) · [replay.py](replay.py) · [synthetic.py](synthetic.py) · [Data directory](data/)
