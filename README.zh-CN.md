# Super Memory -- AI agent 的跨 harness 长期记忆

[English](README.md) · **简体中文**

**[Quick Start · 快速上手](QUICKSTART.zh-CN.md)** · 复制安装指令给编程助手，体验自动召回和分享记忆。

本 README 供 Coding Agent 查阅安装步骤、命令和故障排查细节。

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start.png" src="promo/super-memory-quick-start.mp4" aria-label="Super Memory 中文快速上手，演示如何用上周的退款规则补充测试、从文档提炼清单，以及分享记忆时按指令删除敏感信息">
    <a href="promo/super-memory-quick-start.mp4"><img src="promo/super-memory-quick-start.gif" width="800" alt="Super Memory 中文快速上手，演示如何用上周的退款规则补充测试、从文档提炼清单，以及分享记忆时按指令删除敏感信息"></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start.mp4">▶ 播放有声视频 · 59 秒</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start.mp4">下载视频 (MP4)</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start.zh-CN.srt">中文字幕 (SRT)</a></p>

[30 秒简介](promo/super-memory-30s.mp4) · [查看动图](promo/super-memory-30s.gif)

**v0.4.3** 为 Codex、OpenCode、Kimi Code 和 Claude Code 增加召回简报指令，方便在最终回复里查看助手召回并采用了哪些记忆。[变更记录](CHANGELOG.md)

**每次开新会话，你的 AI agent 就失忆一次；换个 harness，记忆直接归零；而平台内置的记忆，你又看不见、改不了、带不走。**

super-memory 给 AI agent 装上**跨会话、跨 harness 的长期记忆**：agent 自己把值得长期记住的知识（架构决策、项目约定、踩坑与解法、环境事实、你的偏好）蒸馏进一个本地纯 markdown 的 **LLM wiki**（Karpathy 提出的记忆组织模式），之后任何 harness 的新会话都自动召回。两个设计，对应两笔你能直接感受到的价值：

- **记忆跟着人走，不跟着 harness 走**——周一在 codex 敲定的方案，周三在 opencode 直接生效。背景不用重复交代，决策不重新讨论，坑不踩第二次；换 harness、混用 harness 都不再是代价
- **召回的是消化过的结论，不是原始碎片**——知识在写入时就被"编译"成 wiki（一个事实一个页面、去重合并、互链），agent 每次拿到的是成品，而不是一堆需要现场重读的原始会话碎片。而且记忆是一目录纯 markdown：agent 记住了什么、记错了什么，你随时看得见、随手改得动、用 git 管得住

目前支持 [Codex](https://openai.com/codex/)、[opencode](https://opencode.ai)、[Kimi Code](https://www.kimi.com/code/) 和 [Claude Code](https://code.claude.com/)；每个 harness 的适配相互独立（解析器 + skill 模板 + 消化 worker 各一套），接入新 harness 只需照此加一组文件，记忆天然继承。

蒸馏由后台 worker 复用各 harness 的 CLI 和订阅完成，不需要额外的 LLM API key；没有向量数据库，也没有常驻服务进程。


## 优势

**跨 harness 的记忆打通——记忆跟着人走，不跟着 harness 走。**

```
周一:  codex    里敲定架构方案      ─┐
周二:  opencode 里踩了一个网关的坑  ─┼─► 同一个 wiki
周三:  随便开哪个 harness           ─┘    ↑
       → 周一的方案、周二的坑都在上下文里 ──┘
```

- 不同harness的会话被蒸馏进**同一个 wiki**：在 codex 里沉淀的决策，在 opencode 的新会话里直接可用，反之亦然。换 harness、混用 harness 都不再意味着记忆清零
- 记忆是本地纯 markdown（`~/.super-memory/wiki/`），不绑定任何 harness 的私有格式——未来接入新 harness（或你自己换用新 agent），只要装上对应 skill 就能立刻继承全部历史记忆
- 各 harness 的消化互不干扰又汇入一体：各自独立的解析器和增量游标（codex 按字节偏移、opencode 按消息 ID、内容指纹和活动时间、Kimi Code 按 wire.jsonl 字节偏移、Claude Code 按项目 JSONL 字节偏移），产出遵循同一套 wiki 原则（一个事实一个页面、页面互链、来源可回溯），不会因为来源不同而割裂

**不只跨 harness，也跨机器——记忆是可迁移、可版本管理的个人资产。**

- `~/.super-memory/wiki/` 就是一目录纯 markdown，可以复制或同步到另一台机器；装好 super-memory 后即可继续使用，不依赖原机器上的 harness 或会话数据
- 可以把 wiki 放进 Git 仓库，甚至用 GitHub 私有仓库同步和备份：每次记忆变更都能 diff、review、回溯历史或回滚，记忆不再锁死在某台机器、某个产品里

**记忆的载体是 Karpathy 式的 LLM wiki——写入时"编译"，而非检索时拼凑。**

主流记忆方案大体三类，super-memory 选了第三条路：

| 方案 | 做法 | 短板 |
|---|---|---|
| 平台内置记忆（各 chat 产品的 memory 功能） | provider 黑盒托管 | 锁死在单个产品里：不可看、不可改、带不走，换产品即清零 |
| RAG / 向量库记忆（Mem0 等） | 原始文本切成碎片存 embedding，每次查询临时检索、现场拼凑 | 检索 ≠ 理解：碎片从未被消化成知识；矛盾事实越积越多；还多一个向量库依赖 |
| **LLM wiki（本项目）** | LLM 把原始会话**编译**成结构化 wiki 并持续维护 | 需要 agent 参与蒸馏——但这恰好复用 harness 订阅，零额外成本 |

- 模式出自 Karpathy 2026 年 4 月提出的 LLM Wiki（[作为 agent 记忆的分析](https://aaif.io/blog/karpathys-llm-wiki-as-agent-memory)）：原始会话是"源代码"，wiki 是"编译产物"。知识**只消化一次**，之后每次用的是成品，而不是让 LLM 每次重读原料
- **去重与合并发生在写入时**：一个事实只住一个页面，过时的事实由 `revise` 修正——而不是往向量库里再塞一条和旧切片互相矛盾的新切片
- `index.md` 按上下文窗口大小设计，agent 一眼看到全部记忆目录；检索只是"翻到对应页面"，理解早在写入时就已完成
- 这也是跨 harness 打通的地基：wiki 是纯 markdown 的中立格式，天然不属于任何一家 harness

**蒸馏零额外成本。**

- 「判断什么值得记」由后台 worker 完成，沿用你已付费的 harness 订阅，不需要额外申请和保管 LLM API key
- 新任务自动召回；普通会话静默后由 launchd / cron 自动批量消化，主对话不额外调用 LLM；「记住 / 纠正」等显式请求仍立即写入

**确定性与可控性。**

- LLM 只做"判断"，不碰"存储"：`pending`/`apply` 是确定性代码，ops 经 schema 校验后才落盘；确认契约保证只有 agent 明确确认的 session 才推进游标，分批消化不丢数据、中断可续
- 每条事实带来源标签 `(session <id>, <date)`，可回溯到原始会话；记忆可 diff、可 git 管理、可用 Obsidian 打开、可手动编辑
- 零依赖（Python ≥ 3.11 标准库）、无向量数据库、无 Web UI——整个系统就是几个脚本加一目录 markdown，出问题时每一环都可以直接检查和修复

## 工作原理

```
普通对话：只写原有会话日志，主链路零额外 LLM
                  │
                  ▼
launchd / cron 每 5 分钟本地检查
  ├─ 无新增或会话仍活跃：退出，零 token
  └─ 会话静默 10 分钟：启动后台 worker 批量消化
                  │
                  ▼
supermemory pending --json ──► agent 阅读浓缩转录，产出 ops
                  │
                  ▼
supermemory apply ──► ~/.super-memory/wiki/
确定性落盘 + 推进游标   pages/ + index.md + log.md
                  │
                  ▼
新任务开始：supermemory inject "关键词"
相关记忆进入 agent 上下文

显式「记住 / 纠正」：主 agent 立即写 wiki，不等后台调度
```

- **蒸馏由后台 agent 完成**：LLM 只做"判断"，不碰"存储"；`apply` 校验 ops schema 后落盘。普通任务开始只召回，不顺带消化；显式「记住 / 纠正」仍立即写入 wiki
- **最终一致**：自动记忆通常在会话静默 10–15 分钟后可检索；睡眠、关机期间错过的调度会在唤醒或登录后补跑，原始日志和游标不会丢失
- **确认契约**：只有被 agent 明确列入结果的 session 才推进游标，分批消化不丢数据、中断可续
- **增量幂等**：codex 按字节偏移增量读取，opencode 按消息 ID、内容指纹和活动时间、Kimi Code 按 wire.jsonl 字节偏移、Claude Code 按项目 JSONL 字节偏移增量读取；重复运行零重复工作，append 自动去重
- **零依赖**：Python ≥ 3.11 标准库实现，无第三方包

## 安装

### 交给你的agent安装

把下面这句话发给你的 agent：

```text
请按项目文档安装 super-memory：https://github.com/chaocai2001/super-memory，自动完成本机接入和定时记忆蒸馏。在 macOS 上自动安装缺少的 Obsidian，已有则直接复用，并将 ~/.super-memory/wiki 关联为本地仓库。安装后询问我是否进行首次记忆蒸馏。
```

<details>
<summary>Agent 执行细节</summary>

1. 检查 Python >= 3.11。优先下载并解压 [main.zip](https://github.com/chaocai2001/super-memory/archive/refs/heads/main.zip)，无需 Git；需要更新现有仓库时再用 Git。安装目录已存在时，不要删除或覆盖，先询问用户。
2. 在安装目录中，macOS 默认运行 `./install.sh --with-obsidian`，无需单独询问是否安装 Obsidian。用户明确要求跳过 Obsidian 或使用 Linux 时运行 `./install.sh`。两种方式都会接入检测到的所有 harness。
3. macOS 的 launchd 任务由安装脚本自动注册：每 5 分钟检查，静默 10 分钟后消化，登录与睡眠唤醒后补跑。Linux 经用户确认后用周期 cron + `@reboot` 执行 `scripts/digest.sh`。运行 `.venv/bin/supermemory status` 验证 CLI，并检查定时任务是否已生效。
4. 安装加载时可能先做一次最多 5 个会话的常规补跑；大规模首次回灌仍需询问用户。确认后运行 `scripts/digest.sh --max-sessions 500`，检查 `~/.super-memory/digest.log`，最后汇报安装、定时任务和首次蒸馏结果。
5. 在 macOS 上核对安装输出中的 Obsidian 应用路径、`Registered: yes` 和 `Index: ready`。若首次关联时应用正在运行，请用户保存工作并按 ⌘Q 退出后重试 `.venv/bin/supermemory obsidian setup`，再执行 `.venv/bin/supermemory obsidian status`。单独报告未完成的步骤，保留已安装的 Super-Memory。

</details>

### 交给 Agent 更新

已经安装过的，把下面这句话发给你的 Agent：

```text
请更新本机已安装的 super-memory：先定位安装目录，保留我的配置、~/.super-memory 记忆数据和本地修改；如果是 Git 仓库，从 https://github.com/chaocai2001/super-memory 拉取最新 main，否则先询问我更新方式。然后运行 ./install.sh 更新本机接入和定时任务，最后用 .venv/bin/supermemory status 验证。不要强行覆盖本地修改；如有冲突先问我。
```

### 手动安装

```bash
git clone https://github.com/chaocai2001/super-memory.git
cd super-memory
./install.sh                        # 缺省对本机检测到的 harness 全部安装
./install.sh --harness codex        # 只装 codex
./install.sh --harness opencode     # 只装 opencode（可重复传 --harness）
./install.sh --harness=kimi         # 只装 Kimi Code
./install.sh --harness=claude       # 只装 Claude Code
```

安装脚本会依次完成：

1. 创建 `.venv` 并安装 `supermemory` CLI
2. 按 harness 安装 skill（codex → `~/.codex/skills/super-memory/`；opencode → `~/.config/opencode/skills/super-memory/`；Kimi Code → `${KIMI_CODE_HOME:-~/.kimi-code}/skills/super-memory/`；Claude Code → `${CLAUDE_CONFIG_DIR:-~/.claude}/skills/super-memory/`；触发词：记忆 / 消化积压 / 沉淀记忆 / remember / recall）
3. 向对应全局指令文件追加记忆协议块（codex `~/.codex/AGENTS.md`；opencode `~/.config/opencode/AGENTS.md`；Kimi Code `${KIMI_CODE_HOME:-~/.kimi-code}/AGENTS.md`；Claude Code `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md`；幂等，带标记注释，可安全重装）
4. 【仅 codex】把 `~/.super-memory` 合并进 `~/.codex/config.toml` 的 `[sandbox_workspace_write].writable_roots`（幂等；让 codex 沙箱直接可写记忆目录，记忆更新不触发审批，规避 auto_review 审批服务 503）
5. 注册 launchd 定时任务 `com.supermemory.digest`（每 5 分钟检查、会话静默 10 分钟后消化，登录/唤醒后补跑；`./install.sh --no-launchd` 可跳过）

要求：macOS（launchd 定时任务）；Linux 下 skill 与协议照常工作，定时消化可自行用 cron 跑 `scripts/digest.sh`。

## 使用

安装后**正常使用 codex / opencode / Kimi Code / Claude Code 即可**，无需手动操作。也可以主动驱动：

| 你在 agent 里说 | agent 做 |
|---|---|
| 「之前我们讨论的 MCP 方案是什么」 | `inject` 召回相关记忆页 |
| 「记住：这个项目统一用 pnpm」 | 写入 wiki 对应页面 |
| 「消化积压 / 沉淀记忆」 | 跑一轮 pending → apply |

召回后，可在最终回复里找一行 **super-memory** 简报，例如「super-memory · 2 次，首次无命中，重试命中测试约定（2026-05-03），已采用推荐命令并在本地验证」。首批结果也可能出现在进度里。用户要求静默、输出格式不允许或后台运行时省略简报。各客户端自行控制历史与展示，无法保证跨端去重或永久保留。已有安装可运行 `./install.sh --no-launchd` 刷新模板并开启新会话，保留现有调度。

终端直接查看记忆：

```bash
.venv/bin/supermemory status            # wiki 页数、消化进度
.venv/bin/supermemory search "MCP" "网关"      # 关键词检索，可传多个改写查询（英文分词+词干 + 中文 bigram/unigram）
.venv/bin/supermemory inject "SaaS" "订阅制"   # agent 实际会收到的记忆块
cat ~/.super-memory/wiki/index.md       # 浏览全部记忆页（markdown，可直接用 Obsidian 打开）
```

### 在 Obsidian 浏览记忆（macOS）

通过 Agent 安装后，直接说「打开记忆库」即可。已有用户也可以说「开启记忆可视化」，或在安装目录运行下面的命令。

```bash
.venv/bin/supermemory obsidian setup    # 首次关联并请求打开首页，缺少应用时自动安装
.venv/bin/supermemory obsidian status   # 只读检查应用、Wiki 路径、仓库登记和首页
.venv/bin/supermemory obsidian open     # 打开已关联的首页
```

Agent 默认使用 `./install.sh --with-obsidian`。已有 Obsidian 时直接复用。缺少应用时优先通过 Homebrew 安装，没有 Homebrew 时自动下载官方 DMG，核对 Homebrew 公布的 SHA-256 并通过 macOS 安全检查后安装到 `~/Applications`。手动执行 `./install.sh` 或按更新流程操作会跳过 Obsidian。

首次登记前请按 **⌘Q** 退出 Obsidian。`setup` 会把个人 Wiki 原目录 `~/.super-memory/wiki` 注册为本地仓库，仅在缺少 `index.md` 时生成首页。首次蒸馏前首页可能为空。打开首页后可点击双链浏览记忆，按 **⌘G** 查看关系图。图谱供人浏览，Agent 的关键词召回可独立工作。

自动登记依赖 Obsidian 1.x 的内部配置格式。修改已有 `~/Library/Application Support/obsidian/obsidian.json` 前会在同目录创建 `obsidian.json.*.bak` 备份。若自动登记不可用，请在 Obsidian 选择「打开本地仓库」（Open folder as vault），按 **⌘⇧G** 输入 `~/.super-memory/wiki`。自定义路径可在子命令前加 `--wiki-dir "/你的路径"`，后续命令也要指定相同路径。

## 团队记忆（可选）

**分享时说清楚把哪些记忆发到哪个 Git 地址。订阅时说清楚把哪个地址的记忆引入哪些项目。** 在 Codex、OpenCode、Kimi Code 或 Claude Code 中安装或更新本仓库的 Super-Memory Skill 后，把下面的示例地址换成自己的即可。

### 分享个人记忆（Publish）

先在 GitHub 或 GitLab 准备一个你有写权限的独立仓库。首次分享时，可以复制下面的请求。

```text
把我本地关于 Agent 架构、模型优化和软件工程的记忆分享到我的个人共享库
git@gitlab.company.com:memory/chaocai.git。
排除公司内部信息和个人隐私，按主题整理，补一份说明用途和订阅方式的 README。
先给我看目标分支、文件清单和完整变更，等我确认后再提交和推送。
```

后续只想更新一个主题时，可以缩小范围。

```text
把我最近新增的模型优化经验同步到我的个人共享库 git@gitlab.company.com:memory/chaocai.git。
与仓库现有内容比较，只补充新结论，保留其他人的修改。先给我看差异。
```

Agent 在独立目录中整理分享稿，按指令自动删除其中的敏感信息，保留本地个人库原样。发布前请核对目标地址和完整改动。没有新内容就不提交。确认后，个人共享库可直推默认分支，团队库走独立分支和 Pull Request / Merge Request。**个人记忆不会自动上传。** 分享无需先订阅。Git 提交会记录作者姓名和邮箱，分享前请核对提交身份。

### 订阅他人的记忆（Subscribe）

默认分支有了首次提交后，有读取权限的同事就可以在项目目录里发出订阅请求。

```text
帮我引入 git@gitlab.company.com:memory/chaocai.git 的记忆，关联当前项目。
用“模型优化”验证一下召回结果，告诉我哪些内容来自共享库。
```

也可以一次关联多个项目。

```text
把 git@gitlab.company.com:memory/chaocai.git 的记忆关联到 ~/git/train 和 ~/git/inference。
```

在关联项目中，Agent 会同时召回个人和共享记忆。切换到未关联的项目后，这个库的内容就不会出现。可以随时说「列出我的订阅」「立即同步所有订阅」或「退订 chaocai，保留本地副本」。

### 仓库结构和命令

个人和团队共享库使用相同的结构。只检索仓库根目录下 `pages/` 直属的 Markdown 文件，每个主题一页。根目录的 `README.md` 可用于说明用途和订阅方式。

```text
memory-repo/
├── README.md
└── pages/
    ├── agent-architecture.md
    ├── model-optimization.md
    └── coding-practices.md
```

例如，`pages/model-optimization.md` 可以这样写。

```markdown
# 模型优化

## 数据加载
- 先测量每个训练批次等待数据的时间，再调整数据加载进程数。
```

Agent 用现有命令管理订阅。也可以在终端运行以下示例。请使用 SSH 或 Git 凭据管理器，避免把令牌写进地址。

```bash
supermemory add chaocai git@gitlab.company.com:memory/chaocai.git
supermemory list                    # 查看关联项目、版本和同步状态
supermemory inject "模型优化"        # 在关联项目中验证来源
supermemory sync                    # 只拉取所有订阅的更新
supermemory remove chaocai          # 退订所有关联项目，保留本地副本
```

**一分钟离线演示**。在本仓库根目录运行 `.venv/bin/python scripts/demo_team.py --auto`，对比 Bob 在团队提议合并前、合并后和切换项目后的召回结果。演示使用两个临时用户和本地 Git 分支，模拟评审，退出后自动清理。

### 订阅细节

- **关联项目**。默认关联当前 Git 项目根目录，非 Git 项目使用当前目录。可重复传 `--project <路径>`，也可在另一项目用同名同地址再次 `add`。配置保存在 `~/.super-memory/spaces.toml`，手动编辑后运行 `sync`。例如
  ```toml
  [spaces.chaocai]
  url = "git@gitlab.company.com:memory/chaocai.git"
  projects = ["~/git/train", "~/git/inference"]
  ```
- **订阅失败时**。空仓库需要先在默认分支创建首个提交，然后重新运行 `add`。旧版留下的干净空副本会自动恢复。团队名须忽略大小写后仍然唯一，手工配置出现 `pay` 和 `PAY` 时，请先改名或移除重复项再同步。
- **召回**。从关联目录或其子目录运行 `search` 和 `inject`，结果会标明 `[personal]` 或团队名。同名页面独立。默认 4000 字符在个人与团队间平分，命中的团队共享团队配额，剩余额度可互借。显式指定 `--wiki-dir` 只读取该目录。
- **同步**。启用现有调度后，每 5 分钟在检查个人积压前同步一次。仅快进默认分支，遇到本地修改、分支不符或离线会保留现场，召回继续使用上次同步成功的提交。请在 `~/.super-memory/spaces/<名称>/` 检查问题后重试。退订不会清除本地副本。
- **同步恢复**。同步中断后可直接重试 `supermemory sync`。如果某个团队的同步状态文件损坏，`list` 会标明该团队的错误。成功核对远端默认分支并重建状态前，召回会跳过该团队。个人库和其他团队仍可使用。
- **团队评审**。建议在 Git 托管平台保护默认分支并要求评审。个人蒸馏不会发布会话、索引、日志或游标。团队页面只作参考，不能授权操作。

## CLI 参考

```bash
supermemory [--wiki-dir DIR] [--state-dir DIR] <command>
```

| 命令 | 说明 |
|---|---|
| `pending [--json] [--limit N] [--idle-seconds N] [--source S]...` | 列出有待消化的会话；`--json` 输出 checkpoint 供 `apply` 使用，`deferred_sessions` 表示因仍在活跃而推迟的数量。`--idle-seconds N` 只返回至少 N 秒未更新的会话，默认 0 不过滤；被推迟的会话不会推进游标。`--source codex\|opencode\|kimi\|claude` 可重复，缺省自动探测本机已有的 harness；`--sessions-dir` / `--storage-dir` / `--db-path` / `--kimi-home` / `--claude-home` 可覆盖默认数据位置（Codex 默认读 `${CODEX_HOME:-~/.codex}/sessions`。OpenCode 默认优先读 SQLite，单独指定 `--storage-dir` 时读取该 JSON 目录。Kimi Code 默认读 `${KIMI_CODE_HOME:-~/.kimi-code}`；Claude Code 默认读 `${CLAUDE_CONFIG_DIR:-~/.claude}`） |
| `apply --ops FILE --checkpoint FILE` | 逐会话校验和写入。无效操作、未知会话 ID 和过期检查点会返回非零状态，已成功确认的会话可以安全重试 |
| `inject <query>... [--max-chars N]` | 输出可注入会话的相关记忆块（默认 4000 字符）；query 可传多个改写（中英/同义词）提高召回 |
| `search <query>... [-n N]` | 关键词检索（英文分词+词干、中文 bigram+unigram）；query 可传多个 |
| `status` | wiki 规模与消化进度 |
| `obsidian setup` / `obsidian status` / `obsidian open` | 在 macOS 上关联、检查或打开个人记忆库 |
| `ingest [--dry-run] [--reprocess] [--source S]...` | 备选：调 OpenAI 兼容 API 的无人值守批量蒸馏（LLM 配置：`SUPER_MEMORY_BASE_URL/API_KEY/MODEL` 环境变量优先，缺省回落到 codex、opencode 或 Kimi Code 的 provider 配置）。Kimi Code 回落只读取带 API key 的 provider；OAuth 登录请使用 Skill 或 `kimi -p` 主路径，无需额外 API key。Claude Code 的 Anthropic 兼容配置不作为此 API 路径的回落来源 |

agent 产出的 ops schema 与 wiki 原则详见各 harness 的 skill 模板（`codex/SKILL.md` / `opencode/SKILL.md` / `kimi/SKILL.md` / `claude/SKILL.md`）。

## 定时消化管理

```bash
scripts/digest.sh                                        # 手动立即触发（默认不过滤活跃会话）
scripts/digest.sh --idle-seconds 600                     # 只消化已静默 10 分钟的会话
scripts/digest.sh --max-sessions 200                     # 本次最多消化 200 个会话
launchctl kickstart gui/$(id -u)/com.supermemory.digest  # 立即触发
launchctl print gui/$(id -u)/com.supermemory.digest      # 查看状态
```

- Codex 子会话按 `subagent_history_start_ordinal` 跳过继承的历史记录，保留子会话自己的内容。OpenCode 只提交新增或变化的消息内容，改标题不会重复蒸馏。首次升级时，旧游标按消息和分段的时间戳建立指纹基线。此后同一毫秒内的编辑也能被识别。
- `digest.sh` 是调度器：无 ready backlog 直接退出（零 token 消耗）；有积压时按 codex → opencode → Kimi Code → Claude Code 的顺序选择 worker。Codex 使用 `--ephemeral`，Claude 使用 `--no-session-persistence`；所有 worker 的首条提示统一以 `super-memory digest` 开头。解析器同时识别历史 worker 提示，OpenCode 还保留标题识别；Codex 和 OpenCode 连同 worker 的派生会话一起排除。过滤在日志发现阶段执行，对 `pending` 和 `ingest` 以及已有游标都生效。
- [Super-RSI](https://github.com/chaocai2001/super-rsi) 的内部评审、修订与专用学习会话也会排除：首条真实任务以 `super-rsi review` / `super-rsi learning` 开头，或终端工具调用 `super-rsi auto`，整条会话都会跳过。独立和合并的上下文消息会先被剥离，再查找真实任务；OpenCode 同时识别 JSON 字符串和以双引号包裹的多行工作提示。已有增量游标不会绕过过滤。普通讨论、打印示例、工具输出和普通会话中后续出现的前缀不触发排除。
- 命令检测读取原始工具参数，长参数不会因转录截断而漏过；OpenCode 同时检查内联、外部 part 与新旧 SQLite 记录。Codex 和 OpenCode 连同多级派生会话一起排除。`apply` 复查旧检查点的原始日志及发现结果，阻止被排除会话写入 wiki 或推进其游标。检测使用本项目内的纯解析器，不依赖 [Super-RSI](https://github.com/chaocai2001/super-rsi) 安装或调用其 CLI；无法静态识别的动态调用应在专用学习会话的首条真实任务中使用 `super-rsi learning` 前缀。历史已写入的记忆不会自动删除。
- `SM_DIGEST_WORKER=opencode` 可指定首选消化 worker；支持 `auto`（默认）、`codex`、`opencode`、`kimi`、`claude`。每个 harness 每轮最多尝试三次，任一尝试成功即停止；第三次失败后切换其他已安装的 harness，并沿用各自的 CLI 和模型配置。所有错误使用同一重试规则，不再单独识别配额耗尽。日志来源仍自动覆盖所有 harness。可用 `OPENCODE_MODEL=provider/model` 固定 OpenCode 后台模型；worker 选择、`OPENCODE_BIN` 和 `OPENCODE_MODEL` 在重新安装 launchd 配置时保留。
- 同一 worker 第一次、第二次失败后分别等待 5 分钟、15 分钟再重试，第三次失败后立即切换；可用 `SM_DIGEST_RETRY_BACKOFF_SECONDS=300,900` 调整。重试期间保留单实例锁，会话处理上限在重试和切换之间共享。失败次数不跨轮次保存，下一轮重新从首选 worker 开始；历史 `digest-quota.json` 不再使用。单独运行 `digest_<harness>.sh` 不经过调度器，也不执行重试或跨 harness 切换。
- macOS：`StartCalendarInterval` 每 5 分钟触发，睡眠唤醒后合并补跑；`RunAtLoad=true` 在登录/加载后补跑。默认 `SM_DIGEST_IDLE_SECONDS=600`，活跃会话只推迟、不推进游标
- Linux：经用户确认后配置以下 cron（把 `REPO_DIR` 替换为安装目录）；`@reboot` 负责关机后的补跑，单实例锁避免与周期任务重叠：

  ```cron
  */5 * * * * SM_DIGEST_IDLE_SECONDS=600 SM_DIGEST_MAX_SESSIONS=5 /bin/bash REPO_DIR/scripts/digest.sh >> "$HOME/.super-memory/digest.log" 2>&1
  @reboot SM_DIGEST_IDLE_SECONDS=600 SM_DIGEST_MAX_SESSIONS=5 /bin/bash REPO_DIR/scripts/digest.sh >> "$HOME/.super-memory/digest.log" 2>&1
  ```

- 每轮消化量：launchd/cron 默认最多 5 个会话；手工执行默认最多 50 个，`--max-sessions N` 仅对本次运行生效。也可用 `SM_DIGEST_MAX_SESSIONS` 或 `SM_DIGEST_BATCHES`（默认 10 批 × 5 会话）调整
- 互斥：定时和手工 `digest.sh` 共用 `~/.super-memory/digest.lock`；已有 worker 运行时，新触发直接退出
- 日志：`~/.super-memory/digest.log`
- codex CLI 定位顺序：`CODEX_BIN` 环境变量 → PATH → `/Applications/ChatGPT.app/Contents/Resources/codex`；Kimi CLI 定位顺序：`KIMI_BIN` 环境变量 → PATH → `${KIMI_CODE_HOME:-~/.kimi-code}/bin/kimi`；Claude CLI 定位顺序：`CLAUDE_BIN` 环境变量 → PATH → `~/.local/bin/claude`
- opencode CLI 定位顺序：`OPENCODE_BIN` 环境变量 → PATH → `~/.opencode/bin/opencode`，支持定时任务的精简 PATH。

## 数据

```
~/.super-memory/
  wiki/pages/<slug>.md   # 实体/主题页：front-matter(标题/摘要/来源) + 分节正文 + [[互链]]
  wiki/index.md          # 全局索引，由 front-matter 自动重建
  wiki/log.md            # 会话时间线
  state.json             # 增量游标（codex/Kimi Code/Claude Code=字节偏移，opencode=消息内容指纹和活动时间；删除后全量重扫）
  digest.log             # 定时任务日志
  digest.lock            # 定时/手工调度单实例锁（文件可长期存在，锁由进程持有）
```

所有记忆都是纯 markdown——可以直接编辑、git 管理、或用 Obsidian 打开。wiki 原则：一个事实只住一个页面；页面互链；只记长期知识；每条事实带来源标签 `(session <id>, <date>)` 可回溯。

## 卸载

```bash
./uninstall.sh                        # 移除 launchd 任务、各 harness 的 skill/协议块与 codex 沙箱放行（保留记忆数据）
./uninstall.sh --harness opencode     # 只移除 opencode 集成
./uninstall.sh --harness=kimi         # 只移除 Kimi Code 集成
./uninstall.sh --harness=claude       # 只移除 Claude Code 集成
./uninstall.sh --purge                # 连同 ~/.super-memory 记忆数据与 .venv 一起删除
```

## 故障排查

| 现象 | 处理 |
|---|---|
| 更新记忆时报「权限审批服务持续返回 503」（codex） | 审批走了 `approvals_reviewer = "auto_review"` 但模型网关没有 codex-auto-review 通道。先重跑 `./install.sh`（自动把 `~/.super-memory` 并入 `writable_roots`，记忆写入即不再触发审批）；仍触发审批时在 `~/.codex/config.toml` 顶层设 `approvals_reviewer = "user"` 并完全重启 codex。重启后仍被强制 auto_review 说明被组织托管策略覆盖，需管理员调整 |
| agent 没有自动召回 | 对它说「请按 super-memory skill 的协议工作」；确认对应全局指令文件（codex `~/.codex/AGENTS.md`、opencode `~/.config/opencode/AGENTS.md`、Kimi Code `${KIMI_CODE_HOME:-~/.kimi-code}/AGENTS.md`、Claude Code `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md`）含协议块；协议块陈旧时重跑 `./install.sh` 刷新 |
| opencode 会话没被消化 | 新版 opencode 的会话存在 `~/.local/share/opencode/opencode.db`（sqlite），旧版才是 `storage/` JSON 目录；老版本 super-memory 只读 JSON 目录会扫不到新会话，更新本仓库代码即可。其他排查：确认安装时包含了 opencode harness（`./install.sh --harness opencode`）；用 `supermemory pending --source opencode` 直接看积压 |
| Kimi Code 会话没被消化 | 确认安装时包含了 Kimi Code（`./install.sh --harness=kimi`）；用 `supermemory pending --source kimi` 查看积压。自定义数据目录时设置 `KIMI_CODE_HOME` 或传 `--kimi-home`；只解析主 Agent 的 `agents/main/wire.jsonl`，子 Agent 和消化 worker 会话会有意跳过 |
| Claude Code 会话没被消化 | 确认安装时包含了 Claude Code（`./install.sh --harness=claude`）；用 `supermemory pending --source claude` 查看积压。自定义数据目录时设置 `CLAUDE_CONFIG_DIR` 或传 `--claude-home`；只解析 `projects/*/*.jsonl` 中的主 Agent 内容，sidechain 与消化 worker 会话会有意跳过 |
| Claude Code 更新记忆时报 401「API Key invalid or expired」 | 通常是误调用了 `supermemory ingest`：它使用独立的 OpenAI 兼容 API 凭证，不复用 Claude Code 的 OAuth 或 `apiKeyHelper`。交互会话应只走 Skill 协议二的 `pending → ops → apply`，不要调用 `ingest`，无需额外 API key；若确需使用 `ingest`，则更新 `SUPER_MEMORY_BASE_URL/API_KEY/MODEL` |
| 定时任务没跑 | `launchctl print gui/$(id -u)/com.supermemory.digest` 看 last exit code；查 `~/.super-memory/digest.log` |
| 仓库移动了位置 | 重跑 `./install.sh`（幂等，会刷新所有绝对路径） |
| 想重建全部记忆 | 删除 `~/.super-memory/state.json`（重扫历史）或整个 `~/.super-memory/`（连 wiki 一起重来） |

## 仓库结构

```
src/super_memory/      # CLI 实现（标准库，零依赖）
  parser_codex.py      #   codex：jsonl → 浓缩转录（字节偏移游标）
  parser_opencode.py   #   opencode：opencode.db sqlite（旧版 JSON 目录回落）→ 浓缩转录（消息内容指纹和活动时间）
  parser_kimi.py       #   Kimi Code：主 Agent wire.jsonl → 浓缩转录（字节偏移游标）
  parser_claude.py     #   Claude Code：项目 jsonl → 浓缩转录（字节偏移游标）
  state.py             #   增量游标
  wiki.py              #   页面/index/log 落盘
  search.py            #   关键词检索与记忆块渲染
  distill.py           #   OpenAI 兼容 API 蒸馏（ingest 备选路径；LLM 配置 env → codex/opencode/Kimi Code 配置回落）
  cli.py               #   pending/apply/inject/search/status/ingest
codex/                 # codex harness 模板
  SKILL.md             #   codex skill（安装时渲染绝对路径）
  AGENTS.snippet.md    #   codex AGENTS.md 协议块模板
opencode/              # opencode harness 模板（与 codex 侧相互独立，各自演化）
  SKILL.md
  AGENTS.snippet.md
kimi/                  # Kimi Code harness 模板
  SKILL.md
  AGENTS.snippet.md
claude/                # Claude Code harness 模板
  SKILL.md
  CLAUDE.snippet.md
scripts/
  digest.sh            # 定时消化调度器（launchd 入口）
  digest_codex.sh      # codex 消化 worker
  digest_opencode.sh   # opencode 消化 worker
  digest_kimi.sh       # Kimi Code 消化 worker
  digest_claude.sh     # Claude Code 消化 worker
  codex_config.py      # config.toml 沙箱放行幂等合并（install/uninstall 共用）
  com.supermemory.digest.plist  # launchd 模板
install.sh / uninstall.sh   # --harness codex|opencode|kimi|claude|all
```

## 设计边界（有意不做）

- 无向量数据库/embedding——关键词检索（支持一次传多个改写查询，由 LLM 调用方做语义桥接）在页面量级内足够，`search.py` 留作扩展点
- harness 适配隔离——每个 harness 独立成 `parser_<harness>.py` + `<harness>/` 模板 + `digest_<harness>.sh`，互不引用；新增 harness 照此加文件即可
- 无 Web UI——wiki 就是 markdown

## License

MIT
