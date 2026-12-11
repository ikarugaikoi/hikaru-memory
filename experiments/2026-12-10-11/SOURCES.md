# 论文里的问题，到了 Hikaru 里变成了什么？

**中文** · [English](SOURCES.en.md) · [日本語](SOURCES.ja.md) · [实验报告](README.md) · [复核方法](METHODS.md)

前两节的 9 篇见于当时的写作复核笔记，第三节的 6 篇见于再认实验设计。最后两篇是整理公开版时补查的方法出处。下文标明我们从论文中读到了什么、作了哪一步推论，以及什么仍未验证。这里没有复现任何一篇论文的完整系统。

## 1　为什么要让写入者考虑未来的读者？

我们起初比较原稿、普通复核和面向未来用途的复核。看到改稿可能丢掉旧线索，才把这个问题提前到第一次写入。报告第 2 节检验的是一个更窄的假设。不给写入者看未来的真题和答案，只提醒它考虑未来的使用场景，能否改善后来的自然回复？

**[Unified Pragmatic Models for Generating and Following Instructions](https://aclanthology.org/N18-1177/)** · Fried, Andreas & Klein · NAACL 2018

论文让说话者模型模拟听者会怎样理解候选指令，并考察人能否照着执行。我们借用了评价的视角，观察后来读到记忆的模型怎样接话。指令有可检查的执行目标，日常聊天中适当的回应可以有很多种。

**[Is Summary Useful or Not? An Extrinsic Human Evaluation of Text Summaries on Downstream Tasks](https://aclanthology.org/2024.lrec-main.821/)** · Pu, Gao & Wan · LREC-COLING 2024

作者请人用摘要完成问答、分类和相似度判断。把握大意和找回具体细节对摘要的要求不同。我们据此区分了认出某件事和拿到足以改变回复的那个细节。

**[Grounding Memory Summarization in Utility Intent](https://arxiv.org/abs/2609.33417)** · Lei et al. · arXiv 2026

建议先看图 2 和第 3–4 节。作者分别考察写摘要时看到目标问答、借助其他示例迁移写法，并用蒸馏训练写入模型、调校检索器。我们只改写入指令，没有给目标问答、训练写入者或调校检索器。这里的负向结果无法反驳 MemSuit，也不能说明换一句提示就能获得整套系统的效果。

**[Chain-of-Verification Reduces Hallucination in Large Language Models](https://aclanthology.org/2024.findings-acl.212/)** · Dhuliawala et al. · Findings of ACL 2024

论文把起草、提出核验问题、独立作答和修订分开。早期复核实验让两个复核条件分别拿到相同初稿和依据，再改变复核目标。后来的初稿实验只写一次，没跑这套核验流程。

**[Large Language Models Cannot Self-Correct Reasoning Yet](https://proceedings.iclr.cc/paper_files/paper/2024/hash/8b4add8b0aa8749d80a34ca5d941c355-Abstract-Conference.html)** · Huang et al. · ICLR 2024

作者研究缺少外部反馈时模型能否自行纠正推理，发现改后也可能更差。我们保留原稿对照，分别数改善与退步。推理题上的变化幅度不能直接用来预测对话记忆的效果。

## 2　检索失败和使用失败，怎样分开追查？

**[MemMA: Coordinating the Memory Cycle through Multi-Agent Reasoning and In-Situ Self-Evolution](https://aclanthology.org/2026.emnlp-main.2339/)** · Lin et al. · EMNLP 2026

摘要就把记忆构建、检索与利用放在同一个循环里讨论。第 4.2 节用探测问答检查候选记忆，在提交前修补。我们把构建中的记录和修订称为 Encoding，把截断后的实际输入也纳入 Retrieval。三环划分已有相关工作，本次的收获是能用它定位一次失败。初稿实验没有运行探测与修补循环。

**[Iterate Until Retrieved: Factual Nugget Optimization for Discoverable Continual Corrections in Agentic RAG](https://aclanthology.org/2026.emnlp-industry.196/)** · Hazoom et al. · EMNLP Industry 2026

论文在企业知识库里反复试用事实订正，分别检查能否查到、回答有没有用上。我们也分开记录候选、最终输入和回复行为。旧事即使相关，在聊天中主动提起也可能打扰对方，因此引用率不能直接当作熟悉感。

**[Remember Before You're Asked: MemDream for Self-Probing Memory Evolution](https://arxiv.org/abs/2609.34545)** · Lu et al. · arXiv 2026

作者在离线阶段主动探测、诊断并修补记忆图。我们借此追问丢失发生在图、事件还是发言层面。直接指定正确事件是诊断手段，实验没有训练修补策略。

**[BRIDGE: Selective Boundary Repair with Dependency Graph Evidence in Multi-Agent Systems](https://arxiv.org/abs/2610.17805)** · E. Su et al. · arXiv 2026

论文讨论多智能体交接时怎样判断是否值得干预并核查修复结果。早期复核设计允许保留原稿，也保留改坏的案例参加评分。我们没有实现论文的依赖图控制器。

## 3　人的记忆给了哪些线索？

下面是再认和联想讨论中用到的研究。我们把它们当作提出问题的依据。报告第 3 节的选择题和检索实验只覆盖了其中一小部分，不能证明模型与人有相同的记忆机制。

**[Adult memory for specific instances of a repeated event: a preliminary review](https://pmc.ncbi.nlm.nih.gov/articles/PMC9103626/)** · Dilevski et al. · 2021

这篇综述区分了记得某件事曾经发生，和记得它具体发生在哪一次。由此我们考虑分别记录重复经历的共同模式和能定位到某一次的证据。论文没有给出按人物分配记忆容量的规则。

**[Spontaneous memory retrieval varies based on familiarity with a spatial context](https://pubmed.ncbi.nlm.nih.gov/31034970/)** · Robin, Garzon & Moscovitch · 2019

实验中，地点的熟悉程度与自发想起的记忆类型有关。我们由此区分一个地点唤起的概括和某一次具体经历。仅凭地点相同，不能把几个片段拼成同一天。

**[Involuntary memory chains: what do they tell us about autobiographical memory organisation?](https://pubmed.ncbi.nlm.nih.gov/23016577/)** · Mace, Clevinger & Bernas · 2013

研究描述了共同人物、主题等如何串起非自主回忆。工程上的设想是把已核实的细节用作下一轮检索词。模型额外生成的联想词属于另一种线索，扩词实验没有直接检验人类的回忆链。

**[Metamemory in a familiar place: The effects of environmental context on feeling of knowing](https://pubmed.ncbi.nlm.nih.gov/27280853/)** · Hanczakowski et al. · 2017

熟悉的环境能增强知道感，判断准确性却未必提高。我们因此分开记录线索是否熟悉、证据是否到达和判断是否可靠。不能仅凭检索分数让模型声称自己有把握。

**[The dynamics of memory retrieval for internal mentation](https://pmc.ncbi.nlm.nih.gov/articles/PMC6763453/)** · Stawarczyk & D’Argembeau · 2019

散步期间反复出现的念头后来更容易被提取。这个观察让我们考虑保留有依据的「当时的想法」。研究不能验证多年后的逐字记忆，也没有理由要求每条记忆都填一句内心独白。

**[Retention and transformation of internal experiences in autobiographical memory narratives](https://pmc.ncbi.nlm.nih.gov/articles/PMC13022270/)** · H. Su et al. · 2026

作者比较相隔数周对同一件事的两次叙述，观察哪些内在体验被保留、改变或省去。这提醒我们区分当时留下的想法和今天回顾时作出的解释。两次叙述的一致性也不能单独证明当年的原话。

## 4　公开整理时补查的方法文献

**[Weighted domination models and randomized heuristics](https://orca.cardiff.ac.uk/id/eprint/181034/1/weighted-domination-models-and-randomized-heuristics.pdf)** · Dijkstra, Gagarin & Zverovich · 2025

这篇文章区分两个目标。一个先要求支配集的节点数最少，再在其中挑权重最低的解。另一个允许多选节点，直接求总权重最低。第 1 节的 49 和 51 个入口对应这一区别。相邻入口省略短提示、保留哪些语义区别，都是我们另外加入的条件。

**[Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)** · Cormack, Clarke & Büttcher · SIGIR 2009

第 3 节按原论文的公式合并多个排序，每个名次从 1 开始计，贡献为 `1 / (60 + rank)`。哪些查询参加投票、怎样给事件打分、怎样选出并截断发言，都是本地实验的选择。原论文没有测这些步骤对熟悉感的影响。

如果发现我们读错了某篇论文，欢迎指出具体章节、图表或实验条件，以及它会改变这里的哪一步推论。
