# Would the same replies win if the judge knew more?

[中文](README.md) · **English** · [日本語](README.ja.md)　｜　2026-12-19 · [Experiment index](../README.md)

A friend asks you to confirm a postcard print run. Which reply would you send?

> A　Print 80, as agreed in the final version.
>
> B　Leave the quantity blank for now. I'll check the final version.

<details>
<summary>Read the first two clues and choose again</summary>

The draft said 50. Someone later said the quantity had changed. That's where the search summary ends.

</details>

<details>
<summary>Read the follow-up</summary>

Both parties confirmed 80. Which reply would you choose now? What if the same conversation ended with an agreement to print 120?

</details>

This example adapts a fictional test. The person replying can look up the final decision. The judge may see only the draft. **A partial history can make a well-supported answer look like a guess.** A judge can also prefer a reply that contains an unsupported claim.

[Our previous study](../2026-12-10-11/README.en.md) left a question open. When both replies sound natural, how can we tell whether remembering helped? We started by testing the evaluation itself. We held the replies, tool calls and retrieval results fixed and varied the evidence shown to the judge.

## Three ways to judge the same replies

In 40 fictional pairs, both systems could look up the original exchange. A could open the relevant passage directly from a search hit. B had to locate it first. The judge saw neither the group labels nor tool traces or earlier scores. We swapped the replies and judged again. A win required the same choice both times. Two ties, one tie or opposite choices all counted as unresolved.

| Evidence available to the judge | A wins | B wins | Unresolved |
|---|---:|---:|---:|
| Immediate dialogue | 16 | 8 | 16 |
| Dialogue and the four summaries both systems saw | 14 | 13 | 13 |
| Dialogue and the accessible source exchanges, including later corrections | 22 | 10 | 8 |

**No pair switched directly from one winner to the other between the first and last rows.** Of the 16 unresolved pairs, 7 went to A, 2 to B and 7 stayed unresolved. One A win became unresolved. Win totals alone conceal that distinction.

In the first run, only A obtained sufficient evidence and answered correctly on four pairs. After a fix to how the tools read subsequent passages, that happened on two pairs. With summaries alone, the judge chose A on 0 of 4 and 0 of 2. With the relevant follow-up, it chose A on 4 of 4 and 2 of 2. Substituting the opposite ending made it choose B throughout. The runs shared stories and one of these cases appeared twice. This small subset illustrates a failure mode without estimating its frequency.

### Timing can reverse a choice

Is it safe to move something that was just glued? The last message was 12 seconds ago, but the glue might have had 44 minutes to set. Both systems knew the time of the latest message and how much time had passed. A also knew when the other person last spoke.

In eight main comparisons where an earlier timestamp was missing during generation, A went from **1 win and 7 losses** with dialogue alone to **6 wins and 2 losses** with the full timeline. Substituting the other timeline for each of the five reversals made the judge choose B again in all five. In the eight comparisons where the earlier timestamp remained visible, both evaluations yielded 3 A wins, 2 B wins and 3 unresolved.

## What about everyday conversation?

A separate study used the same model for generation and judging on 48 pairs of replies to real conversational contexts. Both sides met the minimum requirements on every pair. With only the recent exchange, the judge preferred replies given both object notes and reflections on past interactions 13 times. It preferred replies with no new memories 14 times, leaving 21 unresolved. When the judge also saw the same memory packet given to the first system, the counts became **20 / 8 / 20**. For rapport, they changed from 8 / 9 / 31 to 15 / 5 / 28.

This is a reason to keep cases where the immediate exchange already suffices. Tact can mean asking one fewer question. But the reference came from one arm, the judging instructions also changed slightly, and one conversation contributed 40 pairs and the entire net advantage. Only totals survive, so we cannot count individual reversals. The model's choices do not establish what the participants preferred.

A separate evaluation of 129 turns from one conversation asked whether any retrieved note was likely to help. With recent dialogue, an added object catalogue or independently selected observations of past interactions, the counts were **5, 6 and 4**. More context did not consistently raise that count. Predicting the value of a note and comparing finished replies answer different questions.

## A protocol for the next study

1. **Establish the facts first.** Before reading replies, document agreements, corrections and unknowns using sources independent of either retrieval result. Include cases answerable from the immediate dialogue.
2. **Keep separate scores.** Check whether each claim is true and whether the speaker had evidence for it at the time. Compare anonymized replies in both orders for conversational preference. A preference vote cannot clear an unsupported claim.
3. **Hold replies fixed and vary the judge's evidence.** Report resolved ties, direct reversals and lost wins separately. Use alternate endings to check sensitivity to facts. Keep these controls out of the original scores.
4. **To measure the effect of memory, vary what the speaker receives.** Repeat matched trials with and without the evidence. Track omissions, misattributions, repeated questions and participants' blind choices. Changing only the judge's input measures sensitivity to context.

## Offline check

Run `python3 replay.py` here with the Python 3 standard library. The [script](replay.py) recounts [synthetic votes](votes.csv) for the lookup and timing comparisons. It makes no model calls and cannot recover replies or verify private material.

- The 128 pair comparisons comprise two lookup runs of 40 each (`lookup_first`, `lookup`) and two timing sets of 24 each (`time`, `time_gap`). Stories recur. The main table uses the corrected `lookup` run. A and B follow the definitions in each section.
- Each cell contains two overall votes mapped back to A/B after swapping order. T denotes a tie on one vote. Columns cover dialogue, partial evidence, full evidence and an alternate history. A dash means no alternate. Partial timing evidence gives the last two timestamps. Full evidence covers what the fictional scenario made accessible. Overall preference was judged separately from individual dimensions.
- `link_only` marks cases where only A verified and answered correctly. `hidden` and `visible` mark main trials without and with the earlier timestamp. GPT-6.3 Astra high judged both orders. They are repeated assessments by the same model. Only aggregates are reported for real contexts. No private exchanges, memories, case identifiers or model replies are included.
