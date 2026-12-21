# 从一条记忆找到当时的对话

**中文** · [English](en/update.md) · [日本語](ja/update.md) · [七个设备案例](devices.md) · [首页](../README.md)

想知道原话旁的注记是怎么来的？读[那家书店到底周几休息？](corrections.md)

## 从哪里看起

先按[安装说明](setup.md)配置独立实例。以下命令都在项目根目录运行。检索模块需要 NumPy。查原话可以先走文字检索，不必先下载向量模型。

```sh
python3 scripts/hikaru fuutou ami
python3 scripts/hikaru _koyori --rebuild
python3 scripts/hikaru _dedokoro build
python3 scripts/hikaru yuugao quote "薄荷" --side user
python3 scripts/hikaru _ayame_recall status
python3 scripts/hikaru _note_read --summary
```

新实例的记录是空的。上面的「薄荷」只是搜索词。检索需要已经归档、用 `fuutou mark YYYY-MM-DD` 标记为有用户参与的会话，以及含有效条目的夕顔。缺少订正信息、索引过期或记录落在排除时段时，系统可能跳过候选。重新建立索引后请重新取键。

| 想做的事 | 用法 |
| --- | --- |
| 读当前理解 | `fuutou ami` 查看条目间的联系，`fuutou komoku 标题` 按标题或别名打开。多个条目同名时会列出候选 |
| 回到原话 | 把检索结果方括号内的键传给 `yuugao show 键`。沿边界用 `yuugao turn 键 mae` 向前读，`ato` 向后读。文字搜索可选 `user`、`assistant`、`both` |
| 启用向量检索 | 配好模型后用 `yuugao build`、`yuugao find 关键词`。几何校准用的词对由使用者自行准备。语义相近仍需回到来源核对 |
| 控制自动召回 | たぐり综合时间线、相似候选、订正和排除信息。原有递送开关为 `.tools/index/koyori/deliver.on`。夕顔另有 `.tools/index/yuugao-geom/deliver.on`。あやめ通过 `_ayame_recall mode off`、`observe`、`deliver` 切换，默认关闭。先查看 `status`，按自己的数据建立索引、校准阈值 |
| 阅读长输出 | 同一会话按 `mezame` 给出的页号用 `mezame 2` 等续读。独立 UTF-8 文件可用 `tsugigami 文件名 2` |
| 处理写入冲突 | `fuutou close yuugao` 遇到并发修改会拒绝覆盖。运行 `fuutou reopen yuugao` 保留改过的草稿并取回当前版本，手动合并后再关闭。合并前请保留工作目录 |
| 了解回合间隔 | 给 `doko --hook` 传入宿主的 UserPromptSubmit JSON。按东京时间显示当前和可核对的前次发言时间。缺少可靠记录时只报当前时间。设备关闭时也能用 |
| 跟踪表达重复 | 见[重复表达反馈](voice-feedback.md)。打开后续页不会再次触发开场反馈。旧记录重新排除后，反馈和来源查询会重新检查可见范围 |

### 再访统计记了什么

在本机创建 `.tools/index/koyori/note-read.on` 才开始记录。删掉开关会停止新增，已有数据库仍留在 `.local/state/taguri/reads-v2.sqlite3`。数据库保存位置标识、类别和时间等元数据，按位置和渠道各保留最近 20 条。请把它当作私有数据。查看汇总用 `python3 scripts/hikaru _note_read --summary`。

| 字段 | 如何理解 |
| --- | --- |
| `timeline_emitted` | 自动送入上下文的时间线条目 |
| `similar_candidate` | 相似检索的候选。命中后可能没有送出 |
| `omoide_result` | 主动搜索返回的结果 |
| `events / positions / revisited` | 保留的事件数、不同位置数、其中出现至少两次的位置数 |

例如，同一条虚构记录在三个渠道各出现两次，每个渠道都会显示 2 次事件、1 个位置、1 个再访位置。这些数字无法说明模型是否在回答中使用了那段记忆。`_taguri_state` 另行汇总各检索路径的运行情况。

### OwnTime

`owntime status` 可查看状态。作品暂存、重试与恢复通知使用本实例的工作目录和状态目录。运行自主任务需要另配指令、材料、Claude CLI 和凭据。可在本地设置 `claude_executable` 绝对路径。令牌路径为 `.local/config/oauth-token`。授权运行模型任务前，请审阅发送的内容和费用。安装不会登记定时任务。

## 可选设备

[七个案例](devices.md)展示了生活中的差别。没有设备时，完成基础配置和构建后也能试下面的命令。前两条只打印计划，第三条只生成虚构数据。

```sh
python3 scripts/hikaru mezamashi --dry-run 8:30
python3 scripts/hikaru nemonogatari --dry-run
python3 templates/device_demo.py bed
```

设备开关 `devices.enabled` 默认关闭。要在空白测试实例里试数据流，可将 [示例配置](../templates/devices.example.json) 放到 `settings.local.json` 的 `devices` 字段，把三个 Python 路径换成本机解释器绝对路径，再把开关设为 `true`。示例适配器只打印命令。用完把开关关掉。配置中的程序会以本机用户权限运行，请只填写信任的可执行文件。

```sh
python3 templates/device_demo.py bed | python3 scripts/hikaru toko --update
python3 scripts/hikaru toko
python3 scripts/hikaru mezamashi watch --by 8:30
```

| 接口 | 公开代码和外部依赖 |
| --- | --- |
| `toko --update` | 由采集端经标准输入交付 JSON。每分钟一条，`minutes` 内按时间升序排列。字段为整分钟开始的 Unix 秒 `t`、帧数 `n`、目标帧占比 `ft`、距离分箱 `rb`、两个运动量指标 `om` 和 `p90`。可另给就寝时刻 `bedtime`，单位为 Unix 秒。采集端需按硬件校准。只写入 `.local/state/toko.json` 的状态与时间信息。连续几分钟一致才判断在床或离床，长时间平静可估计入睡。缺帧、状态矛盾或过期时省略提示 |
| `akari` | 将 `on/off/up/down/8/eco` 交给自己的灯控程序。`sleep` 等待 7–12 秒后关灯，等待期间可从另一进程用 `cancel` 取消 |
| `nemonogatari` | 无参数时延时后同时发出 `akari off` 和故事 `play`。可用 `--no-akari` 跳过灯光，用 `now` 查询、`stop` 停播。停播只取消故事。合成、播放和库存由外部程序负责。OwnTime 可通过绝对目录 `story_root/bin/ukeire` 的 `zaiko` 和 `uketoru 目录 文件 作品ID 标题` 交接已完成作品，退回标记位于 `story_root/検査/作品ID.txt` |
| `mezamashi`、`kesa` | 外部叫醒程序接收 `H:MM`、`watch --by H:MM`、`watch`、`status` 或 `cancel`。调度、语音和根据在床状态再次催促由该程序完成。可将当日简短备忘写入 `.local/state/kesa/YYYY-MM-DD.txt`，由 `kesa` 在用户发言时按会话去重。日期以东京时间早上五点切换 |
| 手机与环境 | `doko_recv` 需要另行启动并配置接收端和令牌。参考[地点表](../templates/doko_places.example.json)，本地文件为 `.local/config/doko_places.json`，OwnTime 另读 `home_wifi`。地理围栏可选。`omron_read` 需兼容仪表，`kehai` 的媒体信息依赖 `.local/lib/mediaremote-adapter`。声级只能说明声音大小 |

设备程序按配置的参数数组启动，工作目录为项目根目录，命令参数追加在末尾。未包含硬件驱动服务、个人地址、语音服务、已有作品或真实轨迹。基础验证见[验证记录](validation.md)。

## 设备数据会留在哪里

可选的多边形围栏读取 `.local/config/region.json`。其中 `rings` 是多边形列表，每个多边形由若干 `[纬度, 经度]` 点组成。区域名以 `devices.region_prefix` 开头，默认值为 `region`。迁移已有围栏时，请在本地将原多边形文件复制到新路径，并把前缀设成原值。

- `.local/state/doko.json` 保存当前和上次的网络、区域及时间等状态，可能包含 BSSID、电量和充电状态。另保留最近五条事件摘要。手机上报的经纬度只参与判断，不写入该文件。
- `.local/state/toko.json` 保存估计结果和时间。超过五分钟就不再引用，文件仍会保留。启用设备后，`doko --hook` 可将地点描述和在床状态估计交给对话模型。建议用通用地点名。
- `kesa` 可将当天的备忘正文加入模型上下文。东京时间早上五点换日，下次正常调用或运行 `kesa --keshi` 时清理旧日期的备忘文件。

通过 `scripts/hikaru` 使用时，关闭 `devices.enabled` 会停用新的设备调用和上述设备提示，时间提示仍可用。请另行停止已运行的接收端。关掉开关不会删除本地状态或对话平台已有的记录。
