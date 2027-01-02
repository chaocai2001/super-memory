# Changelog

本项目的重要变更记录在此文件中。

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.4.3] - 2027-01-02

[中文快速上手](https://github.com/chaocai2001/super-memory/blob/v0.4.3/QUICKSTART.zh-CN.md) · [English Quick Start](https://github.com/chaocai2001/super-memory/blob/v0.4.3/QUICKSTART.md)

### 召回简报

- Codex、OpenCode、Kimi Code 和 Claude Code 的全局指令与技能说明现在都要求助手在最终回复中用一行概括本轮召回。助手直接执行 `supermemory inject` 时也适用。
- 简报区分命中、无命中、失败和跳过的来源，说明重试结果、是否采用及验证情况。按要求省略查询、记忆原文和私有标识。用户要求静默、输出格式不允许或后台运行时不加简报。
- 重装时原位更新协议块，保留相邻的个人指令和其他工具的配置，避免重复添加空行。

### 升级与限制

更新安装目录后运行 `./install.sh --no-launchd`，再开启新会话。此命令保留现有定时任务。单独安装下方的 Python wheel 不会更新助手指令。

简报由模型生成，仍可能漏报。客户端决定如何保存和展示历史，原始工具日志可能包含查询和输出。可按[客户端验收步骤](https://github.com/chaocai2001/super-memory/blob/v0.4.3/tests/recall_notices.md)检查。

### Downloads

- [中文视频 (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start.mp4) · [中文字幕 (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start.zh-CN.srt)
- [English video (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start-en.mp4) · [English subtitles (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start-en.srt)

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.4.2...v0.4.3)

## [0.4.2] - 2027-01-01

[中文快速上手](https://github.com/chaocai2001/super-memory/blob/v0.4.2/QUICKSTART.zh-CN.md) · [English Quick Start](https://github.com/chaocai2001/super-memory/blob/v0.4.2/QUICKSTART.md)

### 分享和订阅记忆

中英文 Quick Start 完整视频已更新。最后两章统一使用「分享记忆」和「订阅记忆」（Share memories / Subscribe to memories）。演示中，小林让助手从分享稿中删除订单号，确认后再发布。同事订阅后就能查到退款规则和出处。

两版视频均约 59 秒，保留原有配音和字幕。封面、预览动图和快速上手指南已同步更新。已有用户无需重新安装。

### Downloads

- [中文视频 (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start.mp4) · [中文字幕 (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start.zh-CN.srt)
- [English video (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start-en.mp4) · [English subtitles (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start-en.srt)

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.4.1...v0.4.2)

## [0.4.1] - 2027-01-01

[中文快速上手](https://github.com/chaocai2001/super-memory/blob/v0.4.1/QUICKSTART.zh-CN.md) · [English Quick Start](https://github.com/chaocai2001/super-memory/blob/v0.4.1/QUICKSTART.md)

### 快速上手视频与示例

- 中英文视频均约 59 秒，分为 8 个章节，配有男声旁白和字幕。片尾直接提示查看项目中的 Quick Start，移除了独立的扫码页面。
- 同一个退款案例贯穿两版指南。换用编程助手后，只需提出全额退款的测试需求，新助手就能根据已有笔记补上退回优惠券和保留原到期日两项检查。
- 分享演示展示了如何按指令自动删除分享稿中的订单号，保留本地原文，并在用户核对目标和改动、确认发布后供同事订阅。

本次更新仅涉及视频和文档，已有用户无需重新安装。

### Downloads

- [中文视频 (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.1/super-memory-quick-start.mp4) · [中文字幕 (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.1/super-memory-quick-start.zh-CN.srt)
- [English video (MP4)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.1/super-memory-quick-start-en.mp4) · [English subtitles (SRT)](https://github.com/chaocai2001/super-memory/releases/download/v0.4.1/super-memory-quick-start-en.srt)

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.4.0...v0.4.1)

## [0.4.0] - 2027-01-01

[中文快速上手](https://github.com/chaocai2001/super-memory/blob/v0.4.0/QUICKSTART.zh-CN.md) · [English Quick Start](https://github.com/chaocai2001/super-memory/blob/v0.4.0/QUICKSTART.md)

### 快速上手

- 中英文指南和视频演示自动蒸馏、跨会话召回、从外部文档提炼经验，以及如何分享选定的笔记和订阅他人的记忆。两版视频均含配音、字幕和 10 个章节。
- 启用定时任务后，后台会自动整理已静默的会话。日常使用无需手动触发，首次批量整理历史会话可跳过。

### Obsidian 接入

- 在 macOS 上让 Agent 按项目文档安装时，默认复用已有的 Obsidian，缺少时自动安装，随后关联个人 Wiki。手动安装可用 `./install.sh --with-obsidian`。
- 新增 `supermemory obsidian setup`、`status` 和 `open` 子命令。首次登记前检查应用是否退出，修改已有仓库配置前创建备份。个人记忆仍保存为本地 Markdown 文件，可用任意文本编辑器阅读。

### 升级与下载

已有用户请更新源码并运行 `./install.sh` 刷新客户端接入。需要关联 Obsidian 时，在安装目录运行 `.venv/bin/supermemory obsidian setup`。安装脚本和客户端模板见源码包，Python 命令行安装包需要 Python 3.11 或更高版本。

[中文视频](https://github.com/chaocai2001/super-memory/releases/download/v0.4.0/super-memory-quick-start.mp4) · [English video](https://github.com/chaocai2001/super-memory/releases/download/v0.4.0/super-memory-quick-start-en.mp4) · [完整变更](https://github.com/chaocai2001/super-memory/compare/v0.3.1...v0.4.0)

## [0.3.1] - 2026-12-31

### 记忆分享与订阅

- 在 Codex、OpenCode、Kimi Code 和 Claude Code 中，可以指定主题和目标 Git 仓库，让助手整理、脱敏并展示完整变更。确认后，明确指定的个人共享库可直推默认分支，团队库仍走分支评审。分享无需先订阅。
- 中英文 README 增加首次分享、增量更新和关联多个项目的示例。

### 修复

- 个人记忆搜索和召回支持匹配小节标题，避免按主题分享时漏掉相关内容。个人页的自动关联链接不参与检索。
- `list` 会检查本地副本和已同步的提交。再次 `add` 时会尝试恢复缺失的副本或版本，恢复失败不会新增项目关联。已有可用副本时仍可离线关联项目。
- 项目路径按文件系统实际识别的目录匹配，修复 macOS 上路径大小写不同导致的召回遗漏。
- 共享 Markdown 页面中的后续一级标题及其正文可正常检索。

### 验证与升级

macOS 上 208 项自动化测试通过，包含 7 项新增回归测试。双人 Git 离线演示通过。

已有用户请更新源码后运行 `./install.sh` 刷新客户端模板。安装包需要 Python 3.11 或更高版本，安装脚本和客户端模板见源码包。

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.3.0...v0.3.1)

## [0.3.0] - 2026-12-31

### 新增

- 用 `add`、`remove`、`list` 和 `sync` 管理可选的 Git 团队记忆库。在关联项目中，`search` 和 `inject` 同时检索个人和团队页面，并标明来源。
- 现有调度器每 5 分钟同步团队默认分支。离线或有本地修改时，召回继续读取上次同步成功的提交。同步中断可重试，单个团队的状态文件损坏不影响其他团队。
- Codex、OpenCode、Kimi Code 和 Claude Code 支持用自然语言管理订阅。个人记忆不会自动上传。明确要求分享时，助手会在独立工作目录中脱敏整理，展示变更，确认后再推送分支并发起评审。

### 验证与升级

macOS 上 200 项自动化测试通过。可在源码目录运行 `.venv/bin/python scripts/demo_team.py --auto`，离线体验两位成员在合并前后和切换项目时的召回结果。

已有用户更新源码后运行 `./install.sh` 刷新 CLI 和客户端模板。团队功能需要 Git，未订阅团队的用户可继续使用个人库。安装包需要 Python 3.11 或更高版本，安装脚本和客户端模板见源码包。

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.2.8...v0.3.0)

## [0.2.8] - 2026-12-20

### 修复

- OpenCode 以消息 ID 和内容指纹识别增量。只修改标题不会重复消化，追加和修改消息只提交变化内容。支持新旧 SQLite 表和旧版 JSON 存储。
- 消化前跳过无消息的 OpenCode 空会话。确认结果前复核快照，避免同毫秒内的编辑被过期结果覆盖。
- 识别 OpenCode 用双引号包裹的多行工作提示，并排除内部任务的后代。Codex 按日志标记跳过子会话继承的父会话历史。

### 验证与升级

macOS 上 177 项测试通过，另与 [Super-RSI v0.8.1](https://github.com/chaocai2001/super-rsi/releases/tag/v0.8.1) 完成使用模拟模型回复的七轮联测。

升级时请保留 `state.json`。首次扫描按原有时间戳建立内容指纹，之后可以识别同一毫秒内的消息变化。安装包需要 Python 3.11 或更高版本，安装脚本和集成模板见源码包。

[完整变更](https://github.com/chaocai2001/super-memory/compare/v0.2.7...v0.2.8)

## [0.2.7] - 2026-12-17

### Fixed

- OpenCode 新旧 SQLite 表并存时，如果新表只有附件或工具记录，解析器会找回旧表中的正文，优先保留新表已有的正文。
- Wiki 写入时会去掉章节名首尾空白，读取同名章节时会合并正文，避免追加内容时丢失旧记录。
- `ingest` 在写入前复核已读取的 JSONL 字节或 OpenCode 会话快照。原文被改写时拒绝过期结果，正常追加的 JSONL 记录留到下次处理。
- 模型返回损坏的 JSON、空值或其他非文本内容时，`ingest` 会报告对应会话失败并继续处理其余会话。
- `session_` 前缀会话的短 ID 统一取自前缀之后，覆盖 Wiki 来源、时间线、命令行输出、蒸馏提示词和四套集成模板。
- 进度文件损坏或不可读时，命令会报错并保留原文件，避免覆盖历史进度。
- `inject` 将标题、分隔符和换行计入字符上限，截取长页面时优先保留命中片段。
- `status` 按文件修改时间和 OpenCode 各会话的实际活动时间判断最新日志，跳过已不存在的文件。

## [0.2.6] - 2026-12-16

### Fixed

- `ingest` 从同一服务配置选取地址、模型和密钥，避免不同服务间误用凭据。显式指定服务地址时，仅允许同源地址继承已保存的密钥。
- 对已有页面重复执行 `create` 会向目标章节追加事实，并保留原有标题、摘要与正文。
- `apply` 拒绝无效操作、未知会话 ID 和过期检查点。重复确认已提交的检查点不会重复写入。新生成的 JSONL 检查点会核对已读取的字节，兼容日志追加和截断后的重新读取。
- 并发执行 `pending`、`apply` 和 `ingest` 时保护已提交进度。日志写入后若游标保存失败，重试同一检查点会对时间线条目去重。
- Codex 保留与环境说明拼接的用户正文。OpenCode 读取混合 SQLite 表时，可恢复仅保存在旧消息记录中的正文。
- 自定义会话目录参与自动发现。`CODEX_HOME` 适用于默认日志路径和 macOS 后台任务。单独传入 `--storage-dir` 可读取指定的 OpenCode JSON 存储。
- Codex 后台任务和调度入口正确区分读取失败、无效数据和空积压。安装及卸载脚本都支持 `--harness codex` 和 `--harness=codex` 两种写法。

## [0.2.5] - 2026-12-16

### Changed

- 后台消化不再识别配额耗尽或持久化 24 小时冷却；每个 harness 统一在一轮内最多尝试三次，第一次、第二次失败后分别等待 5 分钟、15 分钟，第三次失败后立即切换其他本地可用 harness。可通过 `SM_DIGEST_RETRY_BACKOFF_SECONDS=300,900` 调整退避，会话处理上限在重试与切换之间共享，下一轮重新从首选 worker 开始。

## [0.2.4] - 2026-12-15

### Fixed

- Codex、OpenCode、Kimi Code 和 Claude Code 排除首条真实任务以 `super-rsi review` / `super-rsi learning` 开头的内部评审、修订与专用学习会话；终端工具调用中的 `super-rsi auto` 也会排除整条会话，普通讨论、打印示例和工具输出不会触发排除。
- 在日志发现阶段读取原始工具参数，避免长参数被转录截断后漏过过滤；OpenCode 同时检查内联、外部 part 和新旧 SQLite 记录，避免迁移后的空消息或错误结果遮住实际调用。
- 剥离独立及合并的上下文消息，继续查找首条真实任务；OpenCode 还兼容 JSON 引号包装。已保存的增量游标不会绕过过滤，普通会话中后续出现的前缀不会误触发排除。
- Codex 和 OpenCode 将排除结果传播到多级派生会话；`apply` 复查旧检查点的原始日志及发现结果，阻止内部会话写入 wiki 或推进其游标。

### Documentation

- 中英文 README 说明 [Super-RSI](https://github.com/chaocai2001/super-rsi) 会话过滤、保留前缀用法、旧检查点保护及静态命令识别边界。已有 wiki 内容保持不变，不自动清理历史写入。

## [0.2.3] - 2026-12-15

### Added

- 支持通过 `SM_DIGEST_WORKER` 指定首选后台消化 worker，并在重新安装 launchd 配置时保留选择、OpenCode CLI 路径及 `OPENCODE_MODEL` 模型设置。
- 后台调度确认额度耗尽后默认冷却当前 harness 24 小时，再使用其他已安装 harness 的原有配置；每轮每个 harness 最多尝试一次，会话处理上限在切换之间共享。普通错误和暂时限流不会触发额度切换。

### Fixed

- OpenCode 消化 worker 支持 `OPENCODE_BIN` 和用户目录中的 CLI，适配定时任务的精简 PATH；读取积压失败或 JSON 无效时明确报错。
- 各 harness 统一后台提示标记；Codex 排除历史持久 worker 及其派生会话，OpenCode 在标题缺失或修改后仍从首条真实用户提示排除 worker。Kimi Code 和 Claude Code 兼容历史及带前导空白的 worker 提示，避免后台会话再次进入蒸馏积压。
- OpenCode 兼容本机 CLI 将整条后台提示保存为 JSON 引号字符串的格式；实际运行会话改名后仍排除自身及派生会话。
- Claude Code 和 OpenCode 的结构化错误结果正确返回失败状态，避免把额度耗尽误报为消化成功。

### Documentation

- 中英文 README 更新后台会话过滤、首选 worker、跨 harness 切换和额度冷却说明。

## [0.2.2] - 2026-12-08

### Fixed

- Codex 增量读取保留完整会话 ID、工作目录和开始时间，派生会话使用自身元数据，避免父会话覆盖及消化确认混淆。
- Codex、Kimi Code 和 Claude Code 按实际 JSONL 换行边界解析，保留正文中的 Unicode 分行符和未写完的尾行，并在日志被截短后重新读取。
- OpenCode 兼容直接保存在消息中的正文及工具结果，与新旧外部 part 记录合并去重；游标和静默检查包含消息及 part 的更新时间，并使用一致的 SQLite 读取快照。
- Kimi Code 恢复旧版 `workDir` 工作目录字段；Claude Code 增量读取保留原始会话开始时间和工作目录。
- Kimi Code 和 Claude Code 消化会话识别不再受 64 KiB 扫描窗口限制，并过滤非真实用户提示；OpenCode 同时排除消化会话的派生会话。

## [0.2.1] - 2026-12-02

### Fixed

- 兼容不再提供 `title` / `lastPrompt` 的新版 Kimi Code 会话状态，改为同时从 `wire.jsonl` 首条真实用户消息识别消化 worker，避免 worker 会话反复进入积压并产生无效调用；保留旧版状态和消息格式支持。

### Documentation

- 中英文 README 增加通过 Agent 更新 super-memory 的操作指令，覆盖本地修改保护、代码更新、重新安装和结果验证。

## [0.2.0] - 2026-12-01

### Fixed

- 兼容新版 Kimi Code 的 `context.append_message` 和 `context.append_loop_event` 日志事件，同时保留旧版嵌套消息解析，避免新会话被误标记为已消化。
- 兼容新版 OpenCode 的 `session_v2` / `session_message` / `session_part` 存储结构，同时保留旧版 SQLite 和 JSON 解析；混合数据库按消息 ID 去重，避免新会话漏扫及转录重复。

### Documentation

- 中英文 README 增加演示视频和显式 MP4 播放链接。

## [0.1.0] - 2026-11-26

### Added

- `supermemory pending` 新增 `--idle-seconds N`：只提取至少 N 秒未更新的会话，并在 JSON 输出中通过 `deferred_sessions` 返回因活跃而推迟的会话数。
- macOS 定时消化改为每 5 分钟本地检查，默认仅在会话静默 10 分钟后启动后台蒸馏；常规后台任务每轮最多处理 5 个会话。
- macOS 使用 `RunAtLoad` 在登录或任务加载后补跑，使用 `StartCalendarInterval` 在睡眠唤醒后合并补跑，覆盖笔记本关机和合盖场景。
- 定时与手工 `digest.sh` 共用单实例锁，避免多个 worker 并发修改 wiki、会话游标和日志。
- Linux 文档增加周期 cron 与 `@reboot` 配置示例，支持定时检查和重启后补跑。

### Changed

- 普通任务开始时只自动召回记忆，不再在主会话中顺带消化积压；显式「消化积压 / 沉淀记忆」仍可按需执行。
- 显式「记住 / 纠正」继续立即写入 wiki；普通自动记忆改为静默后最终一致，通常延迟约 10–15 分钟。
- 四个 harness 的后台 worker 均使用统一的静默期参数，活跃会话不会被提前蒸馏。
- 手工执行 `digest.sh` 默认仍立即处理积压，并保留原有每轮最多 50 个会话的默认值。
- 安装或重新加载 launchd 时可能立即执行一次常规补跑，最多处理 5 个会话；大规模首次历史回灌仍需用户确认。

### Fixed

- 活跃会话因静默期过滤而推迟时，不再推进其增量游标。
- opencode SQLite 按每个 session 的 `time_updated` 独立判断静默状态，避免一个活跃会话阻塞其他会话。
- `apply` 遇到无效 ops 时不再确认对应会话或推进游标，失败批次可由后续任务重试。
- 空积压和锁竞争均直接退出，避免不必要的 worker 启动及模型 token 消耗。

### Documentation

- 更新中英文 README 的架构图、安装流程、CLI 参数、调度配置、延迟语义和故障排查说明。
- 更新 Codex、opencode、Kimi Code 和 Claude Code 的全局协议与 skill，明确后台自动消化和交互按需消化的边界。
