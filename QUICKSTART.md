# Super Memory · Quick Start

**English** · [简体中文](QUICKSTART.zh-CN.md) · [Technical reference](README.md)

> **Super Memory automatically turns conversations into notes on a schedule.** Switch to another connected coding agent and it can pick up the same project conventions.

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start-en.png" src="promo/super-memory-quick-start-en.mp4" aria-label="Super Memory Quick Start in English. See how an agent uses saved rules to write tests, creates a release checklist and removes an order number on request before sharing memories.">
    <a href="promo/super-memory-quick-start-en.mp4"><img src="promo/super-memory-quick-start-en.gif" width="800" alt="Super Memory Quick Start in English. See how an agent uses saved rules to write tests, creates a release checklist and removes an order number on request before sharing memories."></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start-en.mp4">▶ Watch with sound · 59 sec</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start-en.mp4">Download video (MP4)</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.2/super-memory-quick-start-en.srt">English subtitles (SRT)</a></p>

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

In the video, Lin and Codex discuss two rules for full refunds. The customer gets the coupon back, and the original expiration date stays the same. A week later, Lin opens the same project in Claude Code and asks, “Write tests for full refunds.”

**Lin never mentions coupons.** The new agent finds the earlier note and adds two checks for a coupon that expires on June 30.

- Does the coupon return to the customer’s account after a full refund?
- Does it still expire on June 30?

Use these optional prompts when you want to check something or save a change immediately.

| Goal | Ask your agent |
|---|---|
| Save a rule now | Remember that a full refund restores the coupon with its original expiration date. |
| Check a decision | When does a restored coupon expire? Cite the source. |
| Correct a note | Update the refund rule. Restore only unexpired coupons and keep their original expiration dates. |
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

## 4. Share and subscribe to memories

**You choose which memories to share.** Super Memory never uploads your personal wiki to a shared repository automatically. Replace the example Git address with the one you want to use.

**Share memories.** Lin wants to share the refund rules with a teammate. At Lin’s request, Super Memory automatically removes the order number from the draft and leaves the original memory unchanged. Lin reviews the destination and all changes before approving publication.

```text
Share only the coupon rules for full refunds in my personal repository
git@github.com:example/lin-notes.git.
Remove the order number and other sensitive details from the draft. Leave the original memory unchanged.
Show me the destination and the full diff.
Wait for my approval before committing or pushing.
```

Once published, send the link to anyone who has read access. For a team repository, ask your agent to open a pull request after you approve the changes.

**Subscribe to a teammate’s memories.** Open the project where you need Lin’s advice and send this request.

```text
Subscribe to git@github.com:example/lin-notes.git for this project.
What happens to a coupon after a full refund? Cite the source.
```

Later you can ask to “list my subscriptions,” “sync all subscriptions” or “unsubscribe from this repository and keep the local copy.”
