# Super Memory · 快速上手

[English](QUICKSTART.md) · **简体中文** · [技术说明](README.zh-CN.md)

> **换个编程助手，也能用上之前定好的项目规则。** Super Memory 会定时整理对话，让已接入的助手在新会话中查到相关约定。

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start.png" src="promo/super-memory-quick-start.mp4" aria-label="Super Memory 中文快速上手，演示如何用上周的退款规则补充测试、从文档提炼清单，以及分享记忆时按指令删除敏感信息">
    <a href="promo/super-memory-quick-start.mp4"><img src="promo/super-memory-quick-start.gif" width="800" alt="Super Memory 中文快速上手，演示如何用上周的退款规则补充测试、从文档提炼清单，以及分享记忆时按指令删除敏感信息"></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start.mp4">▶ 播放有声视频 · 59 秒</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start.mp4">下载视频 (MP4)</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start.zh-CN.srt">中文字幕 (SRT)</a></p>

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

视频里的团队约定，全额退款时，优惠券退回账户，原到期日不变。上周，小林和 Codex 讨论了这两条规则。今天，他在同一个项目里换用 Claude Code，只说了句「帮我写全额退款的测试」。

**小林没有再提优惠券。** 助手从上周的笔记里找到了这两条规则，为一张原定 6 月 30 日到期的优惠券补上两项检查。

- 全额退款后，优惠券是否退回了用户账户？
- 退回后，到期日是否仍为 6 月 30 日？

**以下操作都可选。** 想让某条约定立即生效，可以直接告诉助手。

| 想做什么 | 发给 Agent |
|---|---|
| 立即记住 | 记住，本项目全额退款时，优惠券退回账户，原到期日不变。 |
| 找回记忆 | 全额退款后，优惠券的到期日怎么算？请标明来源。 |
| 纠正记忆 | 退款规则有变。只退回未过期的优惠券，到期日不变，请更新记忆。 |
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

## 4. 分享和订阅记忆

**你可以分享自己选定的记忆，也可以使用别人分享的记忆。** 个人记忆不会自动上传到共享仓库。请把示例地址换成实际的 Git 仓库地址。

**分享记忆**。小林想把退款规则分享给同事。Super Memory 会按指令自动从分享稿中删除订单号等敏感信息，保留本地原文。小林核对目标地址和完整改动，确认后助手才会发布。

准备好有写入权限的个人共享库后，可以这样告诉助手。

```text
只把全额退款时的优惠券处理规则分享到我的个人共享库
git@github.com:example/lin-notes.git。
请从分享稿中删除订单号等敏感信息，保留本地原文。
给我看目标地址和完整改动，等我确认后再提交和推送。
```

发布后，把仓库地址发给有读取权限的同事。如果目标是团队仓库，请让 Agent 在确认后发起评审。

**订阅同事的记忆**。拿到小林的地址后，在你需要这些经验的项目里说：

```text
订阅小林的共享库 git@github.com:example/lin-notes.git，关联当前项目。
全额退款后，优惠券怎么处理？请标明来源。
```

以后可以说「列出我的订阅」「同步所有订阅」或「退订这个库，保留本地副本」。
