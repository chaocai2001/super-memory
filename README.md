# Super Memory -- Cross-harness long-term memory for AI agents

**English** · [简体中文](README.zh-CN.md)

**[Quick Start](QUICKSTART.md)** · Copy a prompt to install Super Memory, try automatic recall or share memories.

This README covers installation, configuration and troubleshooting for coding agents.

<p align="center">
  <video controls playsinline preload="none" width="800" poster="promo/super-memory-quick-start-en.png" src="promo/super-memory-quick-start-en.mp4" aria-label="Super Memory Quick Start in English. See how an agent uses saved rules to write tests, creates a release checklist and removes an order number on request before sharing memories.">
    <a href="promo/super-memory-quick-start-en.mp4"><img src="promo/super-memory-quick-start-en.gif" width="800" alt="Super Memory Quick Start in English. See how an agent uses saved rules to write tests, creates a release checklist and removes an order number on request before sharing memories."></a>
  </video>
</p>
<p align="center"><a href="promo/super-memory-quick-start-en.mp4">▶ Watch with sound · 59 sec</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start-en.mp4">Download video (MP4)</a> · <a href="https://github.com/chaocai2001/super-memory/releases/download/v0.4.3/super-memory-quick-start-en.srt">English subtitles (SRT)</a></p>

[30-second overview](promo/super-memory-30s-en.mp4) · [Animated preview](promo/super-memory-30s-en.gif)

**v0.4.3** asks Codex, OpenCode, Kimi Code and Claude Code to summarize memory recall in the final reply so you can see what informed the answer. [Changelog](CHANGELOG.md)

**Every new session, your AI agent forgets everything. Switch harnesses, and your memory resets to zero. And platform-built-in memory? You can't see it, edit it, or take it with you.**

super-memory gives AI agents **cross-session, cross-harness long-term memory**: the agent itself distills what's worth remembering (architecture decisions, project conventions, pitfalls and their fixes, environment facts, your preferences) into a local, plain-markdown **LLM wiki** (the memory organization pattern proposed by Karpathy), and any new session in any harness automatically recalls it. Two design choices, two benefits you can feel directly:

- **Memory follows you, not the harness** — a decision made in codex on Monday is live in opencode on Wednesday. No re-explaining context, no re-litigating decisions, no stepping into the same pit twice; switching or mixing harnesses is no longer a cost
- **What gets recalled is digested conclusions, not raw fragments** — knowledge is "compiled" into a wiki at write time (one fact per page, dedup and merge, cross-links), so the agent gets finished answers instead of a pile of raw session fragments it has to re-read on the spot. And the memory is just a directory of markdown: you can always see what the agent remembered, fix what it got wrong, and manage it with git

Currently supports [Codex](https://openai.com/codex/), [opencode](https://opencode.ai), [Kimi Code](https://www.kimi.com/code/), and [Claude Code](https://code.claude.com/); each harness adapter is self-contained (its own parser + skill template + digest worker). Adding a new harness is just another set of files — and all existing memory carries over.

Background workers reuse each harness's CLI and subscription for distillation, so no extra LLM API key is needed; there is no vector database or resident server process.


## Why super-memory

**Cross-harness memory — memory follows you, not the harness.**

```
Mon:  decisions made in codex       ─┐
Tue:  a gateway pitfall in opencode ─┼─► one single wiki
Wed:  open any harness              ─┘    ↑
       → Mon's plan and Tue's pitfall ────┘
       are already in context
```

- Sessions from different harnesses are distilled into **the same wiki**: what you work out in codex is directly usable in a new opencode session, and vice versa. Switching or mixing harnesses no longer means memory loss
- Memory is local plain markdown (`~/.super-memory/wiki/`), not locked into any harness's private format — when a new harness is supported (or you switch to a new agent), installing its skill instantly inherits your entire history
- Each harness digests independently yet converges into one: separate parsers and incremental cursors (codex by byte offset, OpenCode by message ID, content fingerprints and activity time, Kimi Code by wire.jsonl byte offset, Claude Code by project JSONL byte offset), but the output follows one set of wiki principles (one fact one page, cross-linked pages, traceable sources), so knowledge never fragments by origin

**Not just cross-harness, but cross-machine — your memory is a portable, versionable personal asset.**

- `~/.super-memory/wiki/` is simply a directory of plain markdown: copy or sync it to another machine, install super-memory, and keep using it — no dependency on the original machine's harnesses or session data
- You can put the wiki in a Git repository, or even use a private GitHub repository to sync and back it up: every memory change can be diffed, reviewed, traced through history, or rolled back. Your memory is no longer locked to one machine or product

**The memory substrate is a Karpathy-style LLM wiki — "compiled" at write time, not assembled at retrieval time.**

Mainstream memory solutions fall into three camps; super-memory takes the third path:

| Approach | How it works | Weakness |
|---|---|---|
| Platform built-in memory (chat products' memory features) | Black-box hosted by the provider | Locked inside one product: invisible, uneditable, unportable — gone when you switch |
| RAG / vector-store memory (Mem0 etc.) | Raw text chunked into embeddings; every query retrieves and assembles fragments on the fly | Retrieval ≠ understanding: fragments are never digested into knowledge; contradictory facts pile up; plus a vector DB dependency |
| **LLM wiki (this project)** | The LLM **compiles** raw sessions into a structured wiki and maintains it over time | Requires an agent to do the distillation — but that reuses your harness subscription, at zero extra cost |

- The pattern comes from Karpathy's LLM Wiki (April 2026; see [an analysis of it as agent memory](https://aaif.io/blog/karpathys-llm-wiki-as-agent-memory)): raw sessions are the "source code", the wiki is the "compiled artifact". Knowledge is **digested once**; afterwards you use the finished product instead of making the LLM re-read the raw material every time
- **Dedup and merge happen at write time**: one fact lives on exactly one page, stale facts are fixed by `revise` — instead of pushing yet another contradicting chunk into a vector store
- `index.md` is sized to fit a context window, so the agent sees the whole memory table of contents at a glance; retrieval is just "turning to the right page" — understanding was already done at write time
- This is also the foundation of cross-harness memory: a wiki is a neutral plain-markdown format that belongs to no harness

**Distillation at zero extra cost.**

- Background workers decide what's worth remembering, riding on the harness subscription you already pay for — no extra LLM API key to apply for and guard
- New tasks recall automatically; launchd / cron digests idle sessions in batches without adding an LLM call to the main conversation. Explicit remember/correction requests still write immediately

**Deterministic and controllable.**

- The LLM only "judges", never "stores": `pending`/`apply` are deterministic code; ops are schema-validated before hitting disk; the acknowledgment contract advances the cursor only for sessions the agent explicitly confirmed — batched digestion loses nothing and resumes after interruption
- Every fact carries a source tag `(session <id>, <date>)`, traceable back to the original session; memory can be diffed, git-managed, opened in Obsidian, edited by hand
- Zero dependencies (Python ≥ 3.11 standard library), no vector database, no Web UI — the whole system is a few scripts plus a directory of markdown; every link in the chain can be inspected and fixed directly

## How it works

```
Normal chat: write only the existing session log, no extra LLM on the hot path
                  │
                  ▼
launchd / cron checks locally every 5 minutes
  ├─ no changes or session still active: exit with zero token cost
  └─ session idle for 10 minutes: start a background worker and digest in batches
                  │
                  ▼
supermemory pending --json ──► agent reads condensed transcripts and produces ops
                  │
                  ▼
supermemory apply ──► ~/.super-memory/wiki/
deterministic write + cursor    pages/ + index.md + log.md
                  │
                  ▼
New task starts: supermemory inject "keywords"
Relevant memory enters the agent's context

Explicit remember/correction: the main agent writes immediately without waiting for the scheduler
```

- **Distillation is done by a background agent**: the LLM only "judges", never "stores"; `apply` writes to disk after validating the ops schema. Normal task startup recalls without digesting; explicit remember/correction requests still write immediately
- **Eventual consistency**: automatic memories are usually searchable 10–15 minutes after a session becomes idle. Missed sleep/shutdown schedules are caught up after wake or login without losing source logs or cursors
- **Acknowledgment contract**: the cursor advances only for sessions the agent explicitly lists in its results — batched digestion loses nothing, interruption is resumable
- **Incremental and idempotent**: codex is read incrementally by byte offset, OpenCode by message ID, content fingerprints and activity time, Kimi Code by wire.jsonl byte offset, Claude Code by project JSONL byte offset; reruns do zero duplicate work, appends auto-dedupe
- **Zero dependencies**: Python ≥ 3.11 standard library only, no third-party packages

## Installation

### Install with your agent

Send this sentence to your agent:

```text
Install super-memory from https://github.com/chaocai2001/super-memory by following the project documentation. Set up the local integrations and scheduled memory distillation automatically. On macOS install Obsidian if missing, reuse any existing installation and register ~/.super-memory/wiki as a local vault. Then ask whether I want to run initial memory distillation.
```

<details>
<summary>Agent instructions</summary>

1. Check for Python >= 3.11. Prefer downloading and extracting [main.zip](https://github.com/chaocai2001/super-memory/archive/refs/heads/main.zip), which does not require Git; use Git when updating an existing repository. If the installation directory already exists, do not delete or overwrite it; ask the user first.
2. On macOS, run `./install.sh --with-obsidian` by default without a separate Obsidian prompt. On Linux or if the user explicitly skips Obsidian, run `./install.sh`. Both commands install for every detected harness.
3. The installer registers the launchd job on macOS: checks every 5 minutes, digests after 10 idle minutes, and catches up after login or wake. On Linux, ask for the user's consent before configuring periodic cron plus `@reboot` to run `scripts/digest.sh`. Verify the CLI with `.venv/bin/supermemory status` and confirm that the scheduled job is active.
4. Loading the job may first run a regular catch-up capped at 5 sessions; large historical backfill still requires user confirmation. With confirmation, run `scripts/digest.sh --max-sessions 500`, check `~/.super-memory/digest.log`, and report the installation, scheduled-job, and initial-distillation results.
5. On macOS, check the installer output for the Obsidian app path, `Registered: yes` and `Index: ready`. If first registration requires quitting Obsidian, ask the user to save their work and quit with ⌘Q, retry `.venv/bin/supermemory obsidian setup` and check `.venv/bin/supermemory obsidian status`. Report any unfinished steps separately and keep Super-Memory installed.

</details>

### Update with your agent

If super-memory is already installed, send this sentence to your agent:

```text
Update my existing super-memory installation. Locate the installation directory and preserve my configuration, ~/.super-memory memory data, and local changes. If it is a Git repository, pull the latest main from https://github.com/chaocai2001/super-memory; otherwise ask me how to update it. Then run ./install.sh to refresh the local integrations and scheduled job, and verify the installation with .venv/bin/supermemory status. Do not overwrite local changes; ask me about any conflicts.
```

### Manual installation

```bash
git clone https://github.com/chaocai2001/super-memory.git
cd super-memory
./install.sh                        # default: install for every harness detected on this machine
./install.sh --harness codex        # codex only
./install.sh --harness opencode     # opencode only (--harness is repeatable)
./install.sh --harness=kimi         # Kimi Code only
./install.sh --harness=claude       # Claude Code only
```

The install script performs, in order:

1. Create `.venv` and install the `supermemory` CLI
2. Install the skill per harness (codex → `~/.codex/skills/super-memory/`; opencode → `~/.config/opencode/skills/super-memory/`; Kimi Code → `${KIMI_CODE_HOME:-~/.kimi-code}/skills/super-memory/`; Claude Code → `${CLAUDE_CONFIG_DIR:-~/.claude}/skills/super-memory/`; trigger words: 记忆 / 消化积压 / 沉淀记忆 / remember / recall)
3. Append the memory protocol block to each global instruction file (codex `~/.codex/AGENTS.md`; opencode `~/.config/opencode/AGENTS.md`; Kimi Code `${KIMI_CODE_HOME:-~/.kimi-code}/AGENTS.md`; Claude Code `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md`) — idempotent, marker-commented, safe to reinstall
4. **[codex only]** Merge `~/.super-memory` into `[sandbox_workspace_write].writable_roots` in `~/.codex/config.toml` (idempotent; lets the codex sandbox write the memory directory directly, so memory updates don't trigger approvals — works around auto_review approval-service 503s)
5. Register the launchd job `com.supermemory.digest` (checks every 5 minutes, digests after 10 idle minutes, catches up after login/wake; skip with `./install.sh --no-launchd`)

Requirements: macOS (for the launchd job); on Linux the skill and protocol work as usual — run `scripts/digest.sh` from cron for scheduled digestion.

## Usage

After installation, **just use codex / opencode / Kimi Code / Claude Code normally** — nothing manual. You can also drive it actively:

| You say to the agent | The agent does |
|---|---|
| "之前我们讨论的 MCP 方案是什么" (what was the MCP approach we discussed) | `inject` recalls the relevant memory pages |
| "记住：这个项目统一用 pnpm" (remember: this project uses pnpm) | Writes it into the corresponding wiki page |
| "消化积压 / 沉淀记忆" (digest the backlog) | Runs a round of pending → apply |

After a recall, look for a short **super-memory** line in the final reply. For example, “super-memory · 2 attempts · no match, then a hit on test conventions (2026-05-03) · used the recommended test command, verified locally.” A progress update may cover the first batch. The agent omits notices for silent requests, incompatible output formats and background jobs. Clients control history and display, so retention and deduplication across clients can vary. To refresh existing templates without changing the schedule, run `./install.sh --no-launchd` and start a new chat.

Inspect memory directly from the terminal:

```bash
.venv/bin/supermemory status            # wiki page count, digestion progress
.venv/bin/supermemory search "MCP" "网关"      # keyword search; multiple rephrased queries supported (English tokenize+stem + Chinese bigram/unigram)
.venv/bin/supermemory inject "SaaS" "订阅制"   # the exact memory block the agent would receive
cat ~/.super-memory/wiki/index.md       # browse all memory pages (markdown; opens in Obsidian)
```

### Browse memory in Obsidian (macOS)

After agent installation, ask your agent to “open my memory wiki”. Existing users can ask to “set up Obsidian for my memory wiki”. You can also run these commands from the installation directory.

```bash
.venv/bin/supermemory obsidian setup    # Install if missing, register and open the wiki
.venv/bin/supermemory obsidian status   # Check the app, wiki path, registration and index without changes
.venv/bin/supermemory obsidian open     # Open the registered wiki's index
```

Agents use `./install.sh --with-obsidian` by default. Setup reuses an existing app or installs it via Homebrew. Without Homebrew, setup downloads the official DMG, verifies the SHA-256 published by Homebrew and checks the app with macOS Gatekeeper before installing to `~/Applications`. Manual `./install.sh` and regular updates skip Obsidian.

Quit Obsidian with **⌘Q** before first registration. Setup registers the original personal wiki folder `~/.super-memory/wiki` as a local vault and creates `index.md` only if missing. It may be empty until the first distillation. Follow links from the index or press **⌘G** for Graph view. The agent's keyword recall works independently.

Automatic registration depends on Obsidian 1.x's internal configuration format. Before changing an existing `~/Library/Application Support/obsidian/obsidian.json`, setup saves an `obsidian.json.*.bak` copy alongside it. If registration is unavailable, choose **Open folder as vault**, press **⌘⇧G** and enter `~/.super-memory/wiki`. For a custom wiki, pass `--wiki-dir "/your/path"` before `obsidian` on every invocation.

## Team memory (optional)

**To share, tell your agent which notes to publish and where. To subscribe, give it the Git URL and the projects that should use those notes.** Install or refresh the Super-Memory Skill from this repository for Codex, OpenCode, Kimi Code, or Claude Code. Replace the example URL with your own.

### Publish selected personal notes

Start with a separate GitHub or GitLab repository you can write to. For your first share, try this prompt.

```text
Share my local notes on agent architecture, model optimization, and software engineering
to my personal sharing repository at git@gitlab.company.com:memory/chaocai.git.
Exclude personal and company-confidential information. Organize the lessons by topic
and add a README explaining the repository and how to subscribe.
Show me the target branch, file list, and full diff. Wait for my confirmation before committing or pushing.
```

For later updates, narrow the request to one topic.

```text
Share my recent model optimization lessons to my personal sharing repository
at git@gitlab.company.com:memory/chaocai.git. Compare them with the existing pages.
Only add new findings, preserve other contributors' edits, and show me the diff first.
```

The agent prepares a copy in a separate directory and automatically removes the sensitive details you specify. Your personal wiki stays intact. Review the destination and the full diff before approving publication. If nothing changed, it skips the commit. After confirmation, the agent can push to your personal repository's default branch. Team changes go through a separate branch and a pull or merge request. **Personal notes are never uploaded automatically.** You can share without subscribing. Check your Git author name and email before sharing, as both appear in the commit.

### Subscribe a project to shared notes

Once the default branch has its first commit, anyone with read access can use this prompt in their project directory.

```text
Subscribe this project to the shared notes at git@gitlab.company.com:memory/chaocai.git.
Search for "model optimization" and show me which results came from the shared repository.
```

You can also link several projects at once.

```text
Link the notes at git@gitlab.company.com:memory/chaocai.git to both ~/git/train and ~/git/inference.
```

The agent recalls personal and shared notes together in linked projects. Switching to an unrelated project excludes this repository from recall. You can also ask the agent to list subscriptions, sync all subscriptions now, or unsubscribe from chaocai and keep the local copy.

### Repository layout and commands

Personal and team repositories use the same layout. Recall reads Markdown files directly inside the top-level `pages/` directory. Use one page per topic and an optional root `README.md` for subscription instructions.

```text
memory-repo/
├── README.md
└── pages/
    ├── agent-architecture.md
    ├── model-optimization.md
    └── coding-practices.md
```

For example, `pages/model-optimization.md` might contain the following.

```markdown
# Model optimization

## Data loading
- Measure how long each training batch waits for data before tuning the worker count.
```

The agent manages subscriptions with the existing CLI. You can also run these commands yourself. Use SSH or a Git credential helper and keep tokens out of URLs.

```bash
supermemory add chaocai git@gitlab.company.com:memory/chaocai.git
supermemory list                    # linked projects, revision and sync status
supermemory inject "model optimization"
supermemory sync                    # pull updates for all subscriptions
supermemory remove chaocai          # unlink all projects and keep the clone
```

**One-minute offline demo in Chinese.** From the repository root, run `.venv/bin/python scripts/demo_team.py --auto` to compare Bob's recall before and after a team change merges, then after switching projects. The demo uses temporary profiles, real local Git branches and simulated review. It cleans up on exit.

### Subscription details

- **Projects**. The default is the current Git root or the working directory outside Git. Repeat `--project <path>` or run `add` with the same name and URL from another project to link more directories. You can also edit `~/.super-memory/spaces.toml` and run `sync`.
  ```toml
  [spaces.chaocai]
  url = "git@gitlab.company.com:memory/chaocai.git"
  projects = ["~/git/train", "~/git/inference"]
  ```
- **Retrying a subscription**. For an empty repository, create the first commit on the default branch and run `add` again. Clean, empty clones left by previous versions recover automatically. Space names must be unique ignoring case. If the configuration contains both `pay` and `PAY`, rename or remove the duplicate before syncing.
- **Recall**. In those directories and descendants, `search` and `inject` label results with `[personal]` or the team name. Pages with identical names stay separate. The default 4,000 characters split evenly between personal and shared memory, with equal shares for matching teams and unused space redistributed. Explicit `--wiki-dir` reads only that directory.
- **Sync**. The existing five-minute scheduler syncs before checking the personal backlog. Only the default branch can fast-forward. Offline, dirty or diverged clones retain their last successfully synced commit for recall. Inspect `~/.super-memory/spaces/<name>/` and retry after resolving issues. Unsubscribing leaves the local copy in place.
- **Recovery**. Retry interrupted updates with `supermemory sync`. If a team's sync status file is corrupt, `list` reports the error for that team. Recall skips that team until a successful sync verifies the remote default branch and rebuilds the status. Personal memory and other teams remain available.
- **Team reviews**. Configure review and default branch protection on your Git host. Personal digestion never publishes sessions, indexes, logs or cursors. Treat team pages as reference material only.

## CLI reference

```bash
supermemory [--wiki-dir DIR] [--state-dir DIR] <command>
```

| Command | Description |
|---|---|
| `pending [--json] [--limit N] [--idle-seconds N] [--source S]...` | List sessions pending digestion; `--json` emits a checkpoint for `apply`, and `deferred_sessions` counts sessions postponed because they are still active. `--idle-seconds N` includes only sessions unchanged for at least N seconds (default 0 = no filter); deferred sessions do not advance cursors. `--source codex\|opencode\|kimi\|claude` is repeatable, defaults to auto-detecting installed harnesses; `--sessions-dir` / `--storage-dir` / `--db-path` / `--kimi-home` / `--claude-home` override default data locations (Codex defaults to `${CODEX_HOME:-~/.codex}/sessions`. OpenCode prefers SQLite by default. Supplying only `--storage-dir` selects that JSON directory. Kimi Code defaults to `${KIMI_CODE_HOME:-~/.kimi-code}`; Claude Code defaults to `${CLAUDE_CONFIG_DIR:-~/.claude}`) |
| `apply --ops FILE --checkpoint FILE` | Validate and commit each session. Invalid operations, unknown session IDs and stale checkpoints return a nonzero status. Retrying a committed session skips its writes |
| `inject <query>... [--max-chars N]` | Render the relevant-memory block for injection into a session (default 4000 chars); multiple query rephrasings (Chinese/English/synonyms) improve recall |
| `search <query>... [-n N]` | Keyword search (English tokenize+stem, Chinese bigram+unigram); multiple queries supported |
| `status` | Wiki size and digestion progress |
| `obsidian setup` / `obsidian status` / `obsidian open` | Register, check or open the personal wiki on macOS |
| `ingest [--dry-run] [--reprocess] [--source S]...` | Alternative: unattended batch distillation via an OpenAI-compatible API (LLM config: `SUPER_MEMORY_BASE_URL/API_KEY/MODEL` env vars first, then codex, opencode, or Kimi Code provider config). Kimi fallback only reads providers with an API key; OAuth users should use the Skill or `kimi -p` main path, which needs no extra API key. Claude Code's Anthropic-compatible configuration is not a fallback for this API path |

The ops schema the agent produces and the wiki principles are documented in each harness's skill template (`codex/SKILL.md` / `opencode/SKILL.md` / `kimi/SKILL.md` / `claude/SKILL.md`).

## Managing scheduled digestion

```bash
scripts/digest.sh                                        # trigger immediately (includes active sessions by default)
scripts/digest.sh --idle-seconds 600                     # only digest sessions idle for at least 10 minutes
scripts/digest.sh --max-sessions 200                     # digest at most 200 sessions in this run
launchctl kickstart gui/$(id -u)/com.supermemory.digest  # trigger immediately
launchctl print gui/$(id -u)/com.supermemory.digest      # check status
```

- Codex skips inherited records before `subagent_history_start_ordinal` and keeps the child's own work. OpenCode sends only changed or new content. Renaming a session does not replay its messages. The first scan uses message and part timestamps to initialize fingerprints for old cursors. Subsequent scans can detect edits within the same millisecond.
- `digest.sh` is the scheduler: it exits immediately when there is no ready backlog (zero token cost); with a backlog it selects codex, then opencode, Kimi Code, and Claude Code. Codex uses `--ephemeral` and Claude uses `--no-session-persistence`; every worker's first prompt starts with `super-memory digest`. Parsers also recognize historical worker prompts, while OpenCode retains title detection. Codex and OpenCode exclude worker descendants. Filtering happens during discovery for both `pending` and `ingest`, including sessions with saved cursors.
- Internal [Super-RSI](https://github.com/chaocai2001/super-rsi) review, repair, and dedicated learning sessions are excluded: a first actual task beginning with `super-rsi review` / `super-rsi learning`, or a shell-tool invocation of `super-rsi auto`, excludes the entire session. Separate and combined context messages are removed before locating the actual task; OpenCode recognizes both JSON strings and literal quotes around multiline worker prompts. Saved incremental cursors do not bypass filtering. Ordinary discussion, printed examples, tool output, and prefixes in later user messages do not trigger exclusion.
- Command detection reads raw tool arguments before transcript clipping, including long inputs. OpenCode checks inline content, external parts, and both legacy and current SQLite records. Codex and OpenCode also exclude descendants at every level. `apply` rechecks old checkpoints against source logs and discovery results, preventing excluded sessions from writing wiki content or advancing their cursors. The local static parser needs no [Super-RSI](https://github.com/chaocai2001/super-rsi) installation or CLI invocation. For dynamic calls that cannot be recognized statically, begin the dedicated learning session's first actual task with `super-rsi learning`. Previously written wiki content is preserved.
- Set `SM_DIGEST_WORKER=opencode` to select a preferred worker; supported values are `auto` (default), `codex`, `opencode`, `kimi`, and `claude`. Each harness is attempted at most three times per run, stopping immediately on success. After the third failure, the scheduler switches to another installed harness using its own CLI and model configuration. All errors follow the same retry rule; quota exhaustion is no longer detected separately. Log sources still include all detected harnesses. Set `OPENCODE_MODEL=provider/model` to select the OpenCode background model. Reinstalling preserves the launchd worker selection, `OPENCODE_BIN`, and `OPENCODE_MODEL`.
- After the first and second failures of the same worker, the scheduler waits 5 minutes and 15 minutes respectively; after the third failure it switches immediately. Set `SM_DIGEST_RETRY_BACKOFF_SECONDS=300,900` to change these delays. The single-instance lock and session budget are shared across retries and fallback. Failure counts are not persisted, so the next run starts with the preferred worker again. Historical `digest-quota.json` files are ignored. Running `digest_<harness>.sh` directly bypasses the scheduler, retries, and cross-harness fallback.
- macOS: `StartCalendarInterval` runs every 5 minutes and coalesces missed runs after sleep; `RunAtLoad=true` catches up after login/load. The default `SM_DIGEST_IDLE_SECONDS=600` defers active sessions without advancing their cursors
- Linux: after user confirmation, configure these cron entries (replace `REPO_DIR` with the installation directory); `@reboot` catches up after shutdown, while the single-instance lock prevents overlap:

  ```cron
  */5 * * * * SM_DIGEST_IDLE_SECONDS=600 SM_DIGEST_MAX_SESSIONS=5 /bin/bash REPO_DIR/scripts/digest.sh >> "$HOME/.super-memory/digest.log" 2>&1
  @reboot SM_DIGEST_IDLE_SECONDS=600 SM_DIGEST_MAX_SESSIONS=5 /bin/bash REPO_DIR/scripts/digest.sh >> "$HOME/.super-memory/digest.log" 2>&1
  ```

- Work per round: launchd/cron defaults to at most 5 sessions; manual runs default to 50. `--max-sessions N` applies only to that run. You can also use `SM_DIGEST_MAX_SESSIONS` or `SM_DIGEST_BATCHES` (default 10 batches × 5 sessions)
- Mutual exclusion: scheduled and manual `digest.sh` runs share `~/.super-memory/digest.lock`; a new trigger exits immediately when another worker is active
- Logs: `~/.super-memory/digest.log`
- codex CLI lookup order: `CODEX_BIN` env var → PATH → `/Applications/ChatGPT.app/Contents/Resources/codex`; Kimi CLI lookup order: `KIMI_BIN` env var → PATH → `${KIMI_CODE_HOME:-~/.kimi-code}/bin/kimi`; Claude CLI lookup order: `CLAUDE_BIN` env var → PATH → `~/.local/bin/claude`
- opencode CLI lookup order: `OPENCODE_BIN` env var → PATH → `~/.opencode/bin/opencode`, including scheduled jobs with a minimal PATH.

## Data

```
~/.super-memory/
  wiki/pages/<slug>.md   # entity/topic pages: front-matter (title/summary/sources) + sectioned body + [[cross-links]]
  wiki/index.md          # global index, auto-rebuilt from front-matter
  wiki/log.md            # session timeline
  state.json             # incremental cursors (codex/Kimi Code/Claude Code = byte offset, OpenCode = content fingerprints and activity time; delete to rescan everything)
  digest.log             # scheduled-job log
  digest.lock            # scheduler mutex (the file may persist; the lock is held by the process)
```

All memory is plain markdown — edit it directly, manage it with git, or open it in Obsidian. Wiki principles: one fact lives on exactly one page; pages cross-link; only long-term knowledge is recorded; every fact carries a source tag `(session <id>, <date>)` for traceability.

## Uninstall

```bash
./uninstall.sh                        # remove the launchd job, each harness's skill/protocol block, and the codex sandbox grant (memory data is kept)
./uninstall.sh --harness opencode     # remove only the opencode integration
./uninstall.sh --harness=kimi         # remove only the Kimi Code integration
./uninstall.sh --harness=claude       # remove only the Claude Code integration
./uninstall.sh --purge                # also delete the ~/.super-memory memory data and .venv
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Permission approval service keeps returning 503" when updating memory (codex) | Approvals went through `approvals_reviewer = "auto_review"` but the model gateway has no codex-auto-review channel. First re-run `./install.sh` (it merges `~/.super-memory` into `writable_roots`, after which memory writes no longer trigger approvals); if approvals still trigger, set `approvals_reviewer = "user"` at the top level of `~/.codex/config.toml` and fully restart codex. If auto_review is still forced after restart, an organization managed policy is overriding it — ask your admin |
| The agent doesn't recall automatically | Tell it "请按 super-memory skill 的协议工作" (work per the super-memory skill protocol); check that the corresponding global instruction file (codex `~/.codex/AGENTS.md`, opencode `~/.config/opencode/AGENTS.md`, Kimi Code `${KIMI_CODE_HOME:-~/.kimi-code}/AGENTS.md`, Claude Code `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md`) contains the protocol block; re-run `./install.sh` to refresh a stale block |
| opencode sessions not being digested | Newer opencode stores sessions in `~/.local/share/opencode/opencode.db` (sqlite); only older versions use the `storage/` JSON directory. Old super-memory builds only read the JSON directory and miss new sessions — update this repo. Also: confirm the opencode harness was included at install time (`./install.sh --harness opencode`); inspect the backlog directly with `supermemory pending --source opencode` |
| Kimi Code sessions not being digested | Confirm Kimi Code was included at install time (`./install.sh --harness=kimi`); inspect the backlog with `supermemory pending --source kimi`. For a custom data root, set `KIMI_CODE_HOME` or pass `--kimi-home`. Only the main Agent's `agents/main/wire.jsonl` is parsed; sub-Agent and digest-worker sessions are deliberately skipped |
| Claude Code sessions not being digested | Confirm Claude Code was included at install time (`./install.sh --harness=claude`); inspect the backlog with `supermemory pending --source claude`. For a custom data root, set `CLAUDE_CONFIG_DIR` or pass `--claude-home`. Only main-Agent records in `projects/*/*.jsonl` are parsed; sidechains and digest-worker sessions are deliberately skipped |
| 401 "API Key invalid or expired" when updating memory in Claude Code | Usually caused by calling `supermemory ingest` by mistake: it uses separate OpenAI-compatible API credentials and does not reuse Claude Code's OAuth or `apiKeyHelper`. Interactive sessions should only use the Skill protocol's `pending → ops → apply` path, not `ingest`; no extra API key is needed. If you intentionally use `ingest`, update `SUPER_MEMORY_BASE_URL/API_KEY/MODEL` |
| The scheduled job didn't run | `launchctl print gui/$(id -u)/com.supermemory.digest` for the last exit code; check `~/.super-memory/digest.log` |
| The repo moved | Re-run `./install.sh` (idempotent; refreshes all absolute paths) |
| Want to rebuild all memory | Delete `~/.super-memory/state.json` (rescan history) or the whole `~/.super-memory/` (start over including the wiki) |

## Repository layout

```
src/super_memory/      # CLI implementation (standard library, zero dependencies)
  parser_codex.py      #   codex: jsonl → condensed transcript (byte-offset cursor)
  parser_opencode.py   #   opencode: opencode.db sqlite (legacy JSON directory fallback) → condensed transcript (content fingerprints and activity time)
  parser_kimi.py       #   Kimi Code: main-Agent wire.jsonl → condensed transcript (byte-offset cursor)
  parser_claude.py     #   Claude Code: project jsonl → condensed transcript (byte-offset cursor)
  state.py             #   incremental cursors
  wiki.py              #   page/index/log persistence
  search.py            #   keyword search and memory-block rendering
  distill.py           #   OpenAI-compatible API distillation (alternative ingest path; LLM config falls back env → codex/opencode/Kimi Code config)
  cli.py               #   pending/apply/inject/search/status/ingest
codex/                 # codex harness templates
  SKILL.md             #   codex skill (absolute paths rendered at install time)
  AGENTS.snippet.md    #   codex AGENTS.md protocol-block template
opencode/              # opencode harness templates (independent from the codex side; they evolve separately)
  SKILL.md
  AGENTS.snippet.md
kimi/                  # Kimi Code harness templates
  SKILL.md
  AGENTS.snippet.md
claude/                # Claude Code harness templates
  SKILL.md
  CLAUDE.snippet.md
scripts/
  digest.sh            # scheduled-digestion dispatcher (launchd entry point)
  digest_codex.sh      # codex digestion worker
  digest_opencode.sh   # opencode digestion worker
  digest_kimi.sh       # Kimi Code digestion worker
  digest_claude.sh     # Claude Code digestion worker
  codex_config.py      # idempotent config.toml sandbox-grant merge (shared by install/uninstall)
  com.supermemory.digest.plist  # launchd template
install.sh / uninstall.sh   # --harness codex|opencode|kimi|claude|all
```

## Design boundaries (deliberately not done)

- No vector database / embeddings — keyword search (with multiple rephrased queries per call, the LLM caller bridging semantics) is enough at page scale; `search.py` is the extension point
- Harness adapter isolation — each harness is its own `parser_<harness>.py` + `<harness>/` templates + `digest_<harness>.sh`, with no cross-references; add the same set of files for a new harness
- No Web UI — the wiki is markdown

## License

MIT
