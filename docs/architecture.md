# 数据结构与详细流程

**中文** · [English](en/architecture.md) · [日本語](ja/architecture.md) · [首页](../README.md)

## 谁负责什么

宿主模型负责理解、取舍与表达；工具负责保存、定位、检查已明确的结构边界。系统没有一个能判断所有语义正确性的总评分。机械线索、CA 判断、检索相关性、反思证据和压缩保护是不同的数据。

## 一次新经历怎样留下来

```mermaid
flowchart TD
    Log[宿主 JSONL 日志] --> Parse[解析用户与助手发言<br/>分清直接输入和工具转述]
    Parse --> Merge[按会话来源合并与去重]
    Merge --> Exclusion[不记录口令状态机<br/>显式排除范围]
    Exclusion -->|可归档| Archive[按 HouseDay 存原文<br/>05:00 为日界]
    Exclusion -->|排除或未结束区间| Omit[不进入本次归档]
    Archive --> Signals[shirushi 机械线索]
    Signals --> Judgment[模型读相邻话轮<br/>记录判、再读与不确定]
    Judgment --> Diary[按日摘要]
    Judgment --> Current[对象条目与当前理解]
    Judgment --> Episodes[值得留下的经历]
    Diary --> Input[新段落或编辑草稿]
    Current --> Input
    Episodes --> Input
    Input --> Lang[append / diary 的语言检查]
    Lang -->|无提示或本次已复核| Guards[版本、结构与保留项检查]
    Lang -->|可疑写法| Return[返回位置，暂不写入]
    Return --> Input
    Guards --> Commit[备份、封装与原子写入]
    Commit --> Rebuild[目录与索引按来源更新]
```

`HouseDay` 是按日本时间早上 5 点切分的日子。现在这是实现约定，不是 JSON 中可随意调整的选项。不记录口令匹配整条符合条件的用户输入；并不等于从客户端、供应商或其他备份中删除消息。

### 主要记录格式

以下都是合成的结构示意，字段名称有语法意义，不能仅为美观翻译后写回。

**当前理解条目**：标题与别名让检索找到对象，说明和原话保存模型理解及其依据，修订属于条目内部。

```markdown
## もの
### 例子的对象
- 別名：青い箱、収納箱
- 説明：机の横に置く箱。
- 日付：2026-10-30
```

**累积经历**：`## むかし`、`## すこし前`、`## このごろ` 是三个层次，内部按日期组织。`（ねゆき）` 与 `（いけび）` 是不同来源的保留标记。具体保留、追加与压缩约束由 `Memory/Strobe.hs`、`FadePolicy.hs`、`Store/EditPlan.hs` 处理。

**会话复盘**：`## ひととき` 标出会话块，`###` 标出位置，`判：`、`再読：`、`しるし：` 保存初判、再读和机械线索的复核。实际的判断是模型写的；工具负责读取这些已存在的结论，避免判错的线索仍在评分中生效。

**可重建目录**：记录来源、日、会话、说话者、片段位置和内容指纹；对象条目关联其别名出现过的原文位置。目录不是新的事实来源，也不是把所有关联当作因果关系的知识图谱。

## 三种召回怎样汇合

```mermaid
flowchart TD
    Start["会话开始"] --> Wake["mezame<br/>近期记录与待办"]
    Need["模型主动查询"] --> Search["omoide<br/>字面或混合检索"]
    Need --> Key["yuugao<br/>find / quote → show → turn"]
    Prompt["收到新发言"] --> Hook["taguri_hook<br/>检查目录与排除范围"]
    Hook --> Alias["别名时间线"]
    Hook --> Entries["当前理解与反思候选"]
    Alias --> Gate["按各自开关与条件递送"]
    Entries --> Gate
    Wake --> Context["本轮模型上下文"]
    Search --> Context
    Key --> Context
    Gate --> Context
    Context --> Reply["核对来源，决定是否引用"]
```

### 从条目读回原话

`yuugao find` 按语义查找当前理解条目，最多返回四个候选。`yuugao quote` 直接在可读的发言中找字面匹配，可以用 `--side user` 或 `--side assistant` 限定说话者。`find` 需要向量索引，`quote` 无需向量模型。

| 返回的键 | `yuugao show` 怎样定位 |
| --- | --- |
| `版本:编号` | 校验索引版本和输入，按条目标题解析可用的引文位置。找不到可靠出处时，可以只有条目而没有原话 |
| `快照:U编号` | 校验来源快照，在允许读取的范围内直接定位发言 |

多个键可一次交给 `show`，默认共享 1,600 字的读取额度。输出把原话放回相邻对话，另附适用的修订。要续读，取输出中的首尾键，分别用 `yuugao turn 键 mae` 或 `yuugao turn 键 ato`。键过期后重新检索。`_dedokoro` 解析出处，`_kaiwa` 组织对话窗口。

### 自动递送和再访统计

时间线先排除歧义、过于常见的说法和刚聊过的对象，再从前一次会话选取最多一段短原文。`koyori/deliver.on` 控制时间线，`yuugao-geom/deliver.on` 控制当前理解候选，两者均位于 `.tools/index/` 下。反思候选通过 `_ayame_recall mode` 单独选择 `off`、`observe` 或 `deliver`。

字面或向量相似不代表“增量用途”已经成立。“前一次提到某个词”也不保证就是同一件东西。系统给模型保留核对对象、时间和语境的机会。

成团分数以天为文档，观察字串频数和覆盖天数，并用语料内的参照分布校准。一般词频不明或出现很少的别名，按现有保守策略处理。它只影响自动联想入口；阈值来自原部署实验，不保证换一个人的语料仍然最优。

`_note_read --summary` 分开统计时间线已递送的摘录、相似候选和 `omoide` 返回的位置。相似候选可能只被观察。每个渠道内，同一位置出现至少两次，`revisited` 就记一个位置。每个位置在每个渠道最多保留最近 20 条事件。统计默认关闭，[开关与本地数据](update.md)需要单独管理。

## 每轮对话里的时间和设备

```mermaid
flowchart TD
    Turn["UserPromptSubmit"] --> Clock["doko --hook<br/>当前时间与可核对的上次发言"]
    Phone["手机网络与可选围栏"] --> Place["doko_recv"]
    Bed["按分钟汇总的床边数据"] --> Estimate["toko --update"]
    Place -.-> Optional["已启用且有效的状态"]
    Estimate -.-> Optional
    Optional -.-> Clock
    Clock --> Context["当前对话"]
    Memo["外部叫醒程序的当日备忘"] -.-> Kesa["kesa"]
    Kesa -.-> Context
```

虚线标出可选输入。`doko --hook` 用东京时间。上次发言时间缺失或顺序异常时，只报当前时间。启用设备后，还可以加入地点线索和在床估计。`toko` 的估计超过五分钟就不再引用。`kesa` 按会话去重，东京时间早上五点换日。

设备调用走另一条路。`mezamashi`、`akari`、`nemonogatari` 把计划交给用户配置的程序。`--dry-run` 只显示计划。是否再次叫醒由外部程序决定。参见[设备接口](update.md)和[七个日常场景](devices.md)。

## 修订与淡化

开场与保存直接调用 Haskell 的修订模块。搜索和来源索引经 `_misekechi.py` 调用 `hikaru-misekechi`，共用修订链、原文定位和注记规则。`_taguri_revision.py` 核对自动递送涉及的来源与排除时段。见[示例和日期边界](corrections.md)。

```mermaid
flowchart TD
    Evidence[新对话 / 新资料 / 反例] --> Interpret[模型判断变化的性质]
    Interpret --> Revision[误读 / 变化 / 冲突 / 条件差异]
    Revision --> Fields[修订 ID、前一版、依据<br/>范围、旧说法位置]
    Fields --> Check[语法与引用检查]
    Check --> Notes[写入当前理解]
    Notes --> Readback[开场与检索读到登记过的旧说法]
    Readback --> Annotate[原文旁加修订注记]
    Episodes[累积经历] --> Plan[容量、时间、保护项计算]
    Notes --> Protect[仍有效修订的保护范围]
    Protect --> Plan
    Plan --> Summarize[模型压缩符合条件的部分]
    Summarize --> Commit[写回时再次检查保护约束]
    Raw[原始对话] --> Evidence
```

写入保护不等于全部文件永久不可改。累积经历的追加、正常修订、语言定点修复及压缩各有入口；`--force` 不是日常语言提示的通用绕过参数。语言复核的 `--lang-ok` 只作用于该次语言检查，不能跳过核心版本或内容保护。

如果编辑期间其他进程也更新了同一份记录，`fuutou close yuugao` 会拒绝覆盖。用 `fuutou reopen yuugao` 保存自己的草稿并取回当前版本。核对、手动合并后再关闭。

## 自主活动与反思

```mermaid
flowchart TD
    Trigger[可选时段与在场信号] --> State[OwnTime 状态机]
    State --> Value[兴趣 / 熟悉 / 饱足 / 负担<br/>计算候选价值]
    Value --> Select[Softmax 候选提议<br/>来源平衡与活动预算]
    Select --> Agent[独立工具调用过程]
    Agent --> Report[报告兴趣 / 负担 / 继续意愿]
    Report --> Continue[价值比较与泄漏累积<br/>继续 / 重选 / 退出]
    Continue --> State
    Agent --> Read[读资料 / 搜索]
    Agent --> Make[写作 / 小程序试验]
    Read --> Landing[landing.json 与 footprint.md]
    Make --> Landing
    Landing --> Validate[记录实际行为、材料进度<br/>核对活动结果]
    Validate --> Footsteps[按日足迹]
    Footsteps --> Me[关于自己活动的反思]
    CA[有后续回应依据的会话判断] --> Us[关于互动的反思]
    Me --> Roots[证据根去重<br/>派生内容不算新证据]
    Us --> Roots
    Roots --> Candidate[可被反例修订的候选]
    Candidate --> Search[按需读回]
    Validate --> Stored
    Validate -.-> Pending["保存待处理的作品 ID"]
    Pending --> Retry["核对活动结果后重试保存"]
    Retry --> Stored["已保存的作品"]
    Stored -.-> Adapter["可选的故事接收程序"]
```

这部分同时含有确定性的活动状态机和模型判断。`_ayame.py` 的来源分类、候选生成会调用外部模型；空白模板不自动复制原部署的角色、阅读计划与调度。完整字段定义见 `OwnTime/Reflection.hs`、`Michikusa.hs`、`Records.hs`、`Types.hs` 及 `Tokimori.hs`。

**作品保存与交接**　`Omoigusa.hs` 用 `pieces.pending` 记录待保存的作品 ID。重试前重新核对 `landing.json`，仍需复核的结果会暂缓处理。`Tokimori.hs` 负责安排重试。配置 `story_root` 后，符合交接条件的故事可以通过 `bin/ukeire` 交给外部程序。保存成功和实际播放是两个独立步骤。

活动价值、候选抽样、继续/退出累积，以及检索、成团筛选和证据计数，详见[数学模型与参数](mechanisms.md)。
