# 論文のどこに着目し、Hikaru で何を試したか

[中文](SOURCES.md) · [English](SOURCES.en.md) · **日本語** · [実験報告](README.ja.md) · [再現手順](METHODS.md)

第1・2節では、記憶の見直し方を検討した際のメモにある9本を紹介します。第3節の6本は再認実験を計画するときに参照したものです。最後の2本は、公開にあたって手法を確認するために加えました。各論文のどこに着目し、そこから何を考え、どこまで試したかをまとめました。いずれも論文のシステム全体を再現した実験ではありません。

## 1　なぜ書く段階で、後から読む側のことを考えるのか

当初は、初稿をそのまま使う、通常どおり見直す、将来の使い方を考えて見直す、という三つの条件で比べていました。改稿で手掛かりが消える例があったため、初稿を書くときから将来の使い方を意識してもらうことにしました。報告の第2節で調べたのは、後の質問も正解も見せずに、将来の使い方を意識するよう一言添えるだけで、その後の返答がよくなるかどうかです。

**[Unified Pragmatic Models for Generating and Following Instructions](https://aclanthology.org/N18-1177/)** · Fried, Andreas & Klein · NAACL 2018

指示を出す側のモデルが、受け手の解釈を予測します。人が実際に指示どおり行動できるかも調べています。ここから、後で記憶を読んだモデルの返答を評価する発想を得ました。指示の達成には明確な目標がありますが、会話では自然な返し方がいくつもあります。

**[Is Summary Useful or Not? An Extrinsic Human Evaluation of Text Summaries on Downstream Tasks](https://aclanthology.org/2024.lrec-main.821/)** · Pu, Gao & Wan · LREC-COLING 2024

要約を読んだ人に、質問への回答、文章の分類、類似度の判定をしてもらった研究です。大意が分かっても、課題に必要な細部まで分かるとは限りません。そこで、出来事が見つかったかと、返答を左右する細部まで届いたかを分けて集計しました。

**[Grounding Memory Summarization in Utility Intent](https://arxiv.org/abs/2609.33417)** · Lei et al. · arXiv 2026

図2と第3〜4節が参考になります。要約時に対象の質問と答えを見せる実験と、別の例で学んだ書き方を新しい要約にも生かせるかを調べる実験があります。提案手法には蒸留による学習や検索器の調整も含まれます。今回は正解を見せず、学習や検索器の調整も行わずに指示だけを変えました。この結果で MemSuit 全体の有効性は判断できません。

**[Chain-of-Verification Reduces Hallucination in Large Language Models](https://aclanthology.org/2024.findings-acl.212/)** · Dhuliawala et al. · Findings of ACL 2024

草稿の作成、検証用の質問作り、独立した回答、修正を分ける手法です。初期の見直し実験では、別々のセッションに同じ原稿と根拠を渡し、何を点検するかを変えました。その後の初稿実験では一度しか書かせていません。

**[Large Language Models Cannot Self-Correct Reasoning Yet](https://proceedings.iclr.cc/paper_files/paper/2024/hash/8b4add8b0aa8749d80a34ca5d941c355-Abstract-Conference.html)** · Huang et al. · ICLR 2024

外部からのフィードバックなしで推論を見直すと、かえって成績が下がる場合がありました。今回も元の原稿を比較用に残し、改善と悪化を別々に数えました。推論課題の効果の大きさを会話の記憶に当てはめることはできません。

## 2　検索の失敗と利用の失敗をどう切り分けるか

**[MemMA: Coordinating the Memory Cycle through Multi-Agent Reasoning and In-Situ Self-Evolution](https://aclanthology.org/2026.emnlp-main.2339/)** · Lin et al. · EMNLP 2026

要旨の段階で既に、記憶の構築・検索・利用の関係が論じられています。第4.2節では保存前に検証用の質問で記憶を試し、修正します。今回は書き込みと更新を符号化と呼び、検索については字数制限を適用した後の入力まで追いました。三つの段階を分ける考え方には先例があります。初稿実験では、質問と修正を繰り返す手順は試していません。

**[Iterate Until Retrieved: Factual Nugget Optimization for Discoverable Continual Corrections in Agentic RAG](https://aclanthology.org/2026.emnlp-industry.196/)** · Hazoom et al. · EMNLP Industry 2026

企業の知識ベースで事実の訂正を繰り返し試し、検索で見つかったかと回答に使われたかを調べています。今回は検索候補、最終入力、返答を別々に確認しました。会話では、関連する記憶でも話題に出すと邪魔になる場合があり、引用率を親しさの指標にはできません。

**[Remember Before You're Asked: MemDream for Self-Probing Memory Evolution](https://arxiv.org/abs/2609.34545)** · Lu et al. · arXiv 2026

オフラインで記憶グラフを点検し、問題を特定して修正する研究です。今回は、グラフ、出来事、個々の発言のどこで必要な情報を見失うのかを調べました。正しい出来事を指定したのは原因を切り分けるためで、修正方策を学習させたわけではありません。

**[BRIDGE: Selective Boundary Repair with Dependency Graph Evidence in Multi-Agent Systems](https://arxiv.org/abs/2610.17805)** · E. Su et al. · arXiv 2026

エージェント間の引き継ぎで、いつ介入し、どう修正結果を確かめるかを扱っています。見直し実験では原稿を変えない選択を認め、改稿で悪化した例も評価に残しました。論文の依存グラフによる制御は実装していません。

## 3　人の記憶に関する研究から何を考えたか

再認や連想について問いを立てるときに参考にした研究です。実験報告の第3節にある選択式のテストや検索実験で調べられたのは、そのごく一部です。人とモデルが同じ仕組みで記憶しているかどうかは分かりません。

**[Adult memory for specific instances of a repeated event: a preliminary review](https://pmc.ncbi.nlm.nih.gov/articles/PMC9103626/)** · Dilevski et al. · 2021

繰り返し経験したことの中で、ある出来事があったと覚えていることと、何回目に起きたかを特定できることを分けたレビューです。共通のパターンと個々の出来事の根拠を分けて残す案につながりました。人物ごとに記憶容量を割り当てる根拠にはなりません。

**[Spontaneous memory retrieval varies based on familiarity with a spatial context](https://pubmed.ncbi.nlm.nih.gov/31034970/)** · Robin, Garzon & Moscovitch · 2019

場所になじみがあるかどうかで、自然に浮かぶ記憶の種類が違いました。ある場所についての全般的な記憶と、そこで起きた一度の出来事を区別するきっかけになりました。同じ場所だからといって、複数の断片を同じ日の出来事とは扱えません。

**[Involuntary memory chains: what do they tell us about autobiographical memory organisation?](https://pubmed.ncbi.nlm.nih.gov/23016577/)** · Mace, Clevinger & Bernas · 2013

同じ人物や話題をきっかけに、意図せず記憶が連なる現象を扱っています。ある出来事で確認できた細部を次の検索に使えないかと考えました。連想語の実験ではモデルが生成した語を使っており、この連鎖を直接検証したわけではありません。

**[Metamemory in a familiar place: The effects of environmental context on feeling of knowing](https://pubmed.ncbi.nlm.nih.gov/27280853/)** · Hanczakowski et al. · 2017

なじみのある環境で「知っている気がする」という感覚が強まっても、判断が正確になるとは限りません。手掛かりに見覚えがあること、根拠を読めること、結論が確かなことを分けて考えました。検索スコアだけで確信の強さは決められません。

**[The dynamics of memory retrieval for internal mentation](https://pmc.ncbi.nlm.nih.gov/articles/PMC6763453/)** · Stawarczyk & D’Argembeau · 2019

散歩中に繰り返し浮かんだ考えは、後で思い出しやすいという結果でした。記録に根拠があれば「当時の思い」も残せそうです。何年も後に一字一句思い出せることや、毎回心の声を書き添える必要性を示した研究ではありません。

**[Retention and transformation of internal experiences in autobiographical memory narratives](https://pmc.ncbi.nlm.nih.gov/articles/PMC13022270/)** · H. Su et al. · 2026

数週間を隔てて同じ出来事を語ったとき、どんな思いや感情が残り、変化し、抜け落ちるかを調べています。当時の記録と、後から振り返って加えた解釈を区別する理由になります。二度の語りが一致しても、当時の言葉をそのまま再現できたとは限りません。

## 4　公開時に補った手法の参考文献

**[Weighted domination models and randomized heuristics](https://orca.cardiff.ac.uk/id/eprint/181034/1/weighted-domination-models-and-randomized-heuristics.pdf)** · Dijkstra, Gagarin & Zverovich · 2025

支配集合の要素数を最小にした上で重みを最小にする問題と、要素数を固定せず重みの合計を最小にする問題を区別しています。実験報告の第1節で、入口が49個の案と51個の案を比べたのがこの例です。隣接する入口の短い説明を省く規則や、意味の違いを残す条件は今回独自に加えました。

**[Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)** · Cormack, Clarke & Büttcher · SIGIR 2009

実験報告の第3節では原論文の式を使い、1位から数えた各順位について `1 / (60 + rank)` を足しました。どの検索結果を統合するか、出来事にどう点を付け、発言を選んでどこで切るかは今回の実験で決めました。原論文では会話の親しさを評価していません。

読み違いにお気づきの際は、該当する節や図表、実験条件と、それによって見直すべき解釈をお知らせいただけると助かります。
