# Super Memory · 快速上手

[English](QUICKSTART.md) · **简体中文** · [技术说明](README.zh-CN.md)

> **Super Memory 会定时自动形成记忆，无需手动触发。**
>
> 装好并启用定时任务后，照常和 Agent 工作就行。你不用说「记住」，也不用在每次对话结束时要求它总结。

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start.png" src="promo/super-memory-quick-start.mp4" aria-label="Super Memory 中文快速上手，演示自动记忆、文档蒸馏和记忆分享">
    <a href="promo/super-memory-quick-start.mp4"><img src="promo/super-memory-quick-start.gif" width="800" alt="Super Memory 中文快速上手，演示自动记忆、文档蒸馏和记忆分享"></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start.mp4">▶ 播放有声视频 · 1 分 46 秒</a> · <a href="promo/super-memory-quick-start.zh-CN.srt">中文字幕 (SRT)</a></p>

默认每 **5 分钟**检查一次。会话连续 **10 分钟**没有新消息后，后台会分批提炼项目约定、技术决策和排错经验，存入记忆库。这个过程叫「蒸馏」。下次遇到相关任务，Agent 会自动查找这些记忆。

## 1. 安装

把下面的话发给 **Codex、OpenCode、Kimi Code 或 Claude Code**。

```text
请按 https://github.com/chaocai2001/super-memory 的 README 安装 Super Memory，
接入本机的 Coding Agent，开启并验证定时整理记忆。
装好后告诉我记忆库在哪里，并问我是否整理历史会话。
```

**首次批量整理历史会话是可选的。** 选「暂时跳过」，后台仍会按计划自动蒸馏。蒸馏会使用已配置的模型服务并消耗额度。

## 2. 日常使用

比如，今天你和 Agent 讨论后决定把项目的提交说明统一改成中文。即使没说「记住」，后台也会自动整理这次讨论。明天新开会话，让 Agent 写提交说明时，它会自动查找相关约定。

**以下操作都可选。** 如果希望某条约定立刻写入，才需要特意说「记住」。

| 想做什么 | 发给 Agent |
|---|---|
| 立即记住 | 记住，这个项目的提交说明统一用中文。 |
| 找回记忆 | 这个项目的提交说明用什么语言？ |
| 纠正记忆 | 提交说明改用英文了，请更新这个项目的记忆。 |
| 查看记忆 | 用文本编辑器打开我的记忆库首页。 |
| 查看关系图谱 | 用 Obsidian 打开我的记忆库。 |
| 更新版本 | 帮我更新 Super Memory，保留已有记忆、配置和本地修改。 |

记忆保存在本地 Markdown 文件里，用文本编辑器就能阅读。也可以用 Obsidian 浏览笔记之间的联系。

## 3. 从外部文档提炼记忆

把项目规范、设计文档或复盘报告发给 Agent，也可以提供它能访问的链接或文件路径。

```text
请用 Super Memory 蒸馏这份项目规范，提炼编码约定和发布前的检查项。
标明适用项目和文档来源，写入我的个人记忆，告诉我记住了哪些要点。
```

## 4. 记忆分享

**你可以分享自己选定的经验，也可以使用别人分享的记忆。** 个人记忆不会自动上传到共享仓库。请把示例地址换成实际的 Git 仓库地址。

**分享给别人**。小林想把排查支付回调重复的经验分享给朋友。他准备好一个自己有写入权限的个人共享库，然后发给 Agent 这段话。

```text
把我排查支付回调重复的经验分享到我的个人共享库
git@github.com:example/lin-notes.git。
去掉敏感信息，给我看目标地址和完整改动，等我确认后再提交和推送。
```

发布后，把仓库地址发给有读取权限的朋友。如果目标是团队仓库，请让 Agent 在确认后发起评审。

**使用别人的记忆**。拿到小林的地址后，在你需要这些经验的项目里说：

```text
订阅小林的共享库 git@github.com:example/lin-notes.git，关联当前项目。
支付回调重复时，我应该先查什么？请标明来源。
```

以后可以说「列出我的订阅」「同步所有订阅」或「退订这个库，保留本地副本」。
