# How the papers shaped our experiments

[中文](SOURCES.md) · **English** · [日本語](SOURCES.ja.md) · [Report](README.en.md) · [Reproduction guide](METHODS.md)

The first nine papers appear in our notes on reviewing drafts. Six more informed the recognition study. We added the last two as references for the methods when preparing the public report. For each paper we explain which idea we took from it and how far we tested that idea. We didn't reproduce any of the systems in full.

## 1. Why ask the writer to think about the future reader?

We first compared three versions of each entry. We left the first untouched, gave the second a general review and reviewed the third with future use in mind. When we saw some rewrites lose useful cues, we moved the question back to the first draft. Section 2 of the report tests a narrower hypothesis. Could a reminder to consider future use improve later replies if the writer never saw the actual question or answer?

**[Unified Pragmatic Models for Generating and Following Instructions](https://aclanthology.org/N18-1177/)** · Fried, Andreas & Klein · NAACL 2018

The speaker model simulates how a listener might interpret candidate instructions. The authors also test whether people can follow them. We applied that principle by evaluating how the model replied after reading the entry. A conversation allows many more appropriate responses than an instruction with a specified goal.

**[Is Summary Useful or Not? An Extrinsic Human Evaluation of Text Summaries on Downstream Tasks](https://aclanthology.org/2024.lrec-main.821/)** · Pu, Gao & Wan · LREC-COLING 2024

People used summaries to answer questions, classify texts and judge similarity. A summary that conveys the gist can still omit a detail a task depends on. We therefore checked separately whether the system found the event and whether the detail that could change the reply reached the model.

**[Grounding Memory Summarization in Utility Intent](https://arxiv.org/abs/2609.33417)** · Lei et al. · arXiv 2026

Start with Figure 2 and Sections 3–4. The authors study access to target question–answer pairs and transfer from other examples. Their full system uses distillation and adapts the retriever. We changed the writing instruction without supplying target answers, training the writer or tuning the retriever. Our negative result leaves the full MemSuit approach untested.

**[Chain-of-Verification Reduces Hallucination in Large Language Models](https://aclanthology.org/2024.findings-acl.212/)** · Dhuliawala et al. · Findings of ACL 2024

The authors separate drafting, planning verification questions, answering them independently and revising. In our earlier review experiment, reviewers in separate sessions saw the same draft and evidence but received different review instructions. The later first-draft study used a single writing pass.

**[Large Language Models Cannot Self-Correct Reasoning Yet](https://proceedings.iclr.cc/paper_files/paper/2024/hash/8b4add8b0aa8749d80a34ca5d941c355-Abstract-Conference.html)** · Huang et al. · ICLR 2024

The authors found that revising reasoning without external feedback can make answers worse. We kept the original draft as a control and counted gains and losses separately. The size of an effect on reasoning tasks gives us no estimate for conversational memory.

## 2. How can we distinguish a retrieval failure from a failure to use evidence?

**[MemMA: Coordinating the Memory Cycle through Multi-Agent Reasoning and In-Situ Self-Evolution](https://aclanthology.org/2026.emnlp-main.2339/)** · Lin et al. · EMNLP 2026

The abstract explicitly connects memory construction, retrieval and utilization. Section 4.2 tests candidate memories with probe questions and repairs them before storage. We use *encoding* to cover both writing and revision. We follow *retrieval* all the way to the text left in the model's input after truncation. The distinction has precedent. Our contribution here is a practical way to investigate a particular reply. We ran no probe-and-repair loop in the first-draft study.

**[Iterate Until Retrieved: Factual Nugget Optimization for Discoverable Continual Corrections in Agentic RAG](https://aclanthology.org/2026.emnlp-industry.196/)** · Hazoom et al. · EMNLP Industry 2026

The authors repeatedly test factual corrections in a business knowledge base, checking whether the system finds them and whether answers use them. We tracked candidates, final input and reply behavior separately. A citation can be useful in support work, while mentioning a relevant memory in conversation can be intrusive.

**[Remember Before You're Asked: MemDream for Self-Probing Memory Evolution](https://arxiv.org/abs/2609.34545)** · Lu et al. · arXiv 2026

MemDream probes, diagnoses and repairs a memory graph offline. It prompted us to ask where evidence disappeared as we moved from the graph to events to individual utterances. Giving the selector the correct event was a diagnostic check. We trained no repair policy.

**[BRIDGE: Selective Boundary Repair with Dependency Graph Evidence in Multi-Agent Systems](https://arxiv.org/abs/2610.17805)** · E. Su et al. · arXiv 2026

BRIDGE uses dependencies between agents to decide when to intervene in a handoff and how to check a repair. Our review design allowed a reviewer to leave the draft alone and kept harmful edits in the evaluation. We didn't implement the dependency graph controller.

## 3. What did the human memory studies suggest?

These studies helped us frame questions about recognition and association. The recognition and retrieval tests in Section 3 of the report address only a few of those questions. They provide no evidence that people and models remember in the same way.

**[Adult memory for specific instances of a repeated event: a preliminary review](https://pmc.ncbi.nlm.nih.gov/articles/PMC9103626/)** · Dilevski et al. · 2021

The review distinguishes remembering that something happened from identifying the particular occasion. That suggested keeping recurring patterns separate from evidence tied to a single episode. The review offers no rule for allocating memory by person.

**[Spontaneous memory retrieval varies based on familiarity with a spatial context](https://pubmed.ncbi.nlm.nih.gov/31034970/)** · Robin, Garzon & Moscovitch · 2019

The kinds of memories that came to mind spontaneously varied with how familiar a place was. That led us to distinguish general memories of a place from individual episodes. Sharing a location is insufficient evidence that fragments belong to the same day.

**[Involuntary memory chains: what do they tell us about autobiographical memory organisation?](https://pubmed.ncbi.nlm.nih.gov/23016577/)** · Mace, Clevinger & Bernas · 2013

Shared people and themes can connect involuntary memories. We wondered whether a verified detail from one event could cue the next search. The expansion experiment used model-generated terms, so it didn't directly test this kind of chain.

**[Metamemory in a familiar place: The effects of environmental context on feeling of knowing](https://pubmed.ncbi.nlm.nih.gov/27280853/)** · Hanczakowski et al. · 2017

A familiar context can increase the feeling of knowing without making the judgment more accurate. We separated cue familiarity, access to evidence and confidence in a conclusion. A retrieval score alone can't justify a claim of certainty.

**[The dynamics of memory retrieval for internal mentation](https://pmc.ncbi.nlm.nih.gov/articles/PMC6763453/)** · Stawarczyk & D’Argembeau · 2019

Participants more readily recalled thoughts that recurred during a walk. This suggested preserving a thought when the record supports it. The study can't establish verbatim recall years later or justify requiring an inner monologue for every entry.

**[Retention and transformation of internal experiences in autobiographical memory narratives](https://pmc.ncbi.nlm.nih.gov/articles/PMC13022270/)** · H. Su et al. · 2026

The authors compared two accounts of the same experience weeks apart, tracking which thoughts and feelings survived, changed or disappeared. We distinguish a thought recorded at the time from a later interpretation. Agreement between two retellings alone can't verify the original wording.

## 4. Method references added for this report

**[Weighted domination models and randomized heuristics](https://orca.cardiff.ac.uk/id/eprint/181034/1/weighted-domination-models-and-randomized-heuristics.pdf)** · Dijkstra, Gagarin & Zverovich · 2025

The paper distinguishes minimizing weight among the smallest dominating sets from minimizing weight without fixing the number of vertices. That distinction explains the comparison between 49 and 51 entry points in Section 1 of the report. We added our own rules for hints between adjacent entry points and for preserving meaning.

**[Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)** · Cormack, Clarke & Büttcher · SIGIR 2009

In Section 3 of the report, we used the paper's rank fusion formula. Ranks start at one and contribute `1 / (60 + rank)` each. We chose which queries to include and how to score events, select utterances and truncate them. The original study didn't measure whether a conversation felt more familiar.

If you spot a misreading, please point us to the relevant passage, figure or experimental condition and tell us which inference it changes.
