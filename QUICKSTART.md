# Super Memory · Quick Start

**English** · [简体中文](QUICKSTART.zh-CN.md) · [Technical reference](README.md)

> **Super Memory turns conversations into memory automatically.**
>
> Once scheduled updates are on, keep working as usual. You can finish a chat without asking your agent to remember or summarize it.

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start-en.png" src="promo/super-memory-quick-start-en.mp4" aria-label="Super Memory Quick Start in English. Automatic recall, document distillation and sharing.">
    <a href="promo/super-memory-quick-start-en.mp4"><img src="promo/super-memory-quick-start-en.gif" width="800" alt="Super Memory Quick Start in English. Automatic recall, document distillation and sharing."></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start-en.mp4">▶ Watch with sound · 1 min 46 sec</a> · <a href="promo/super-memory-quick-start-en.srt">English subtitles (SRT)</a></p>

By default, Super Memory checks every **5 minutes**. After **10 minutes** without new messages, a chat is ready for processing. Your agent extracts useful decisions, conventions and fixes into a local wiki. This is called *distillation*. Future chats automatically look up relevant notes.

## 1. Install

Send this to **Codex, OpenCode, Kimi Code or Claude Code**.

```text
Install Super Memory following the README at https://github.com/chaocai2001/super-memory.
Connect the coding agents on this computer. Enable and verify scheduled updates.
Show me where my wiki lives and ask whether to process older chats.
```

**Processing older chats in bulk is optional.** You can skip it and still get regular updates. Distillation uses your configured model services and counts toward their usage limits.

## 2. Work as usual

On Monday you decide to start bug fix commits with `[fix]`. On Tuesday you open the same project in another connected agent and ask for a commit message. The agent can recall Monday’s decision and write `[fix] Ignore duplicate payment callbacks`.

Use these optional prompts when you want to check something or save a change immediately.

| Goal | Ask your agent |
|---|---|
| Save a rule now | Remember to start bug fix commits in this project with `[fix]`. |
| Check a decision | What tag do we use for bug fix commits in this project? |
| Correct a note | We switched from `[fix]` to `[bug]`. Update the project note. |
| Read the notes | Open my memory wiki’s index in a text editor. |
| Explore connections | Open my memory wiki in Obsidian. |
| Update Super Memory | Update Super Memory and keep my notes, settings and local edits. |

Your notes are local Markdown files. Read them in any text editor or use Obsidian’s graph view to explore links between notes.

## 3. Learn from documents

Attach a project guide, design document or incident report. You can also give your agent a link or file path it can access.

```text
Use Super Memory to extract the coding conventions and release checklist from this guide.
Name the project, cite the source and save the result to my personal wiki.
Show me what you saved.
```

## 4. Share and use notes

**You choose which notes to publish.** Super Memory never uploads your personal wiki to a shared repository automatically. Replace the example Git address with the one you want to use.

**Share a lesson.** Lin wants to share a fix for duplicate payment callbacks with a friend. With a personal sharing repository ready, Lin asks the agent to prepare a draft.

```text
Share my notes on duplicate payment callbacks in my personal repository
git@github.com:example/lin-notes.git.
Remove sensitive details. Show me the destination and the full diff.
Wait for my approval before committing or pushing.
```

Once published, send the link to anyone who has read access. For a team repository, ask your agent to open a pull request after you approve the changes.

**Use someone else’s notes.** Open the project where you need Lin’s advice and send this request.

```text
Subscribe to git@github.com:example/lin-notes.git for this project.
What should I check first if a payment callback repeats? Cite the source.
```

Later you can ask to “list my subscriptions,” “sync all subscriptions” or “unsubscribe from this repository and keep the local copy.”
