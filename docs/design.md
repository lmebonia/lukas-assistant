# Luka's Assistant — Slack reply drafts

Date: 2026-12-15 · Owner: Luka Mebonia · Status: draft for approval

## Intent

Luka works in Slack with an analyst (Nino), his division head (Nick) and his team
(`#stolis-bichebi`). Questions often need the PTS code or Jira to answer well, and
Luka is not always watching. The Slack bot "Luka's Assistant" should notice, the
moment a message arrives, that someone is waiting for Luka, prepare a reply grounded
in the code and Jira, and put it in front of Luka with one-click send. Luka stays
the author: nothing leaves without his click.

## Goals

- Read every message in conversations **the bot is a member of**, in real time.
- Decide whether a message (or a burst of messages) concerns Luka.
- For those, draft a reply with the same knowledge Claude Code has in the PTS repo
  (code, `CLAUDE.md`, memory, Jira via `acli`).
- Notify Luka in his DM with the bot, with the draft and buttons
  **Send / Edit / Skip**.
- On **Send** (or Edit → submit), post the reply **as the bot** in the original
  conversation.

## Non-goals

- Reading Luka's own DMs or any conversation the bot is not in.
- Sending anything automatically.
- Writing to Jira, git, the cluster or any system other than Slack.
- Running while the Mac is off (it catches up when it starts again instead).
- Commands to the bot beyond the ones in "Talking to the bot" below.

## Anti-goals (failure even if it "works")

- Any message posted without Luka's click.
- A click by anyone other than Luka triggering a send.
- A draft that states things as fact that it did not check in code or Jira.
- Token or message content leaking to disk logs or anywhere outside Slack and Claude.
- Exhausting Luka's Claude limits (Max $100 plan) — see the daily cap.

## Constraints and facts (measured 2026-12-15)

- Slack app `A0CSK5UD21K`, workspace AzRy `T029FB8UR`, bot user `U0CSK5XS1HT`.
  Current bot scopes: `chat:write, im:write, im:history, users:read, mpim:write,
  mpim:history`. Bot token in Keychain: service `pts-slack-bot`, account `$USER`.
- Luka `U076WQSN2BA`; bot↔Luka DM `D0CS948D763`.
- Bot is in: group DM with Nino `C0CSQBJ4B2N`, group DM with Nick `C0CS9782TGX`,
  private channel `#stolis-bichebi` `C058BJ7ET2R` (~70 msgs/day, mostly banter, some
  PTS work: validators, PTS tickets).
- A bare `claude -p` in the repo costs ~50k input tokens (CLAUDE.md, memory, tool
  definitions): Haiku ≈ $0.008, Opus ≈ $0.30 API-equivalent, ~1.5 s.
- Luka's normal Opus day: 1–8M fresh input tokens. Estimated bot load with 3–8
  drafts/day: +5–10 %. Luka accepted this with a cap.
- `claude --bare` skips keychain reads; it likely cannot use Luka's subscription
  login — the builder must verify before relying on it.
- Runs on Luka's Mac (macOS, Python 3.14 and Node 25 available), where the repo
  (`~/IdeaProjects/public-transport-systems`) and `acli` are set up.
- AzRy policy allows sending company Slack content to Claude (Luka confirmed 2026-12-15).

## Approaches considered

| | How the reply gets thought up | Trade-off |
|---|---|---|
| **A (picked)** | Daemon runs `claude -p` (Claude Code headless) in the repo per message batch | Same brain as Luka's sessions (login, CLAUDE.md, memory, acli), least code; 30–90 s per draft, uses Luka's plan limits |
| B | Claude Agent SDK inside the daemon | More control and speed; separate API key and billing, tools and memory re-wired by hand |
| C | Plain Claude API without tools | Cannot see code or Jira — fails the main goal; dropped |

Luka picked **A**, with **Opus** for drafts and a **daily cap**. Slack side is the
same for A and B, so moving to B later only swaps the "brain" module.

## Design (decided with Luka)

### Flow

```mermaid
sequenceDiagram
  participant S as Slack
  participant D as Daemon (Mac)
  participant H as claude -p (Haiku, triage)
  participant O as claude -p (Opus, draft, repo cwd)
  participant L as Luka (bot DM)
  S->>D: message event (Socket Mode)
  D->>D: debounce per conversation (quiet window)
  D->>H: burst + recent context
  H-->>D: concerns Luka? yes/no + reason
  alt yes and under daily cap
    D->>O: burst + context + rules
    O-->>D: draft (JSON)
    D->>L: notification + draft + [Send][Edit][Skip]
  else yes and cap reached
    D->>L: notification only, no draft
  end
  L->>D: Send / Edit(submit)
  D->>S: chat.postMessage as bot, same conversation/thread
```

### "Concerns us" rule (Luka approved)

Relevant if any of:
- mentions Luka (`<@U076WQSN2BA>`) or the bot (`<@U0CSK5XS1HT>`);
- a reply in a thread the bot started;
- a question in a group DM where the bot, Luka and one other person are the members
  (Nino, Nick);
- a PTS matter (ticket key `PTS-\d+`, a PTS service or module, a bug report) **where
  someone asks or waits for an answer** from Luka or the team; plain status updates
  ("PTS-1234 deployed") do not count (Luka decided).

- a new task, request or comment on one of Luka's tickets (Luka decided 2026-12-15).

**Group DMs with the bot (bot + Luka + one person) skip triage: every message there
is for Luka and gets a draft** (Luka decided 2026-12-15).
The same holds for a reply in **any thread where the bot has posted** (not only threads
it started) — found live: Akaki answered the bot in his own thread and triage dropped it.

Not relevant: general chatter not addressed to anyone.

Never triggers: messages by the bot itself; messages by Luka (they are context only).
If Luka himself writes after a notification was sent, that notification is marked
"answered by Luka" and its buttons are disabled — scoped to the **thread** of the
trigger in channels, and to the whole conversation in 3-person group DMs.
*(builder-check call: a stray message by Luka in a busy channel must not kill drafts
for other people's questions.)*

### Notification (bot DM with Luka)

```
🔔 Nino — group DM (Nino, Luka's Assistant)            [link to message]
> 3-ზე რას გვირჩევთ?
Draft:
3-ზე გირჩევთ txt-ში ჩანაწერს, რადგან ...
[ Send ]  [ Edit ]  [ Skip ]
```

- **Send**: posts the draft as is.
- **Edit**: opens a Slack modal with the draft prefilled; submit posts the edited text.
- **Skip**: dismisses. After any action the notification is updated to show the
  outcome (sent / skipped / answered by Luka) and the buttons are removed.

### Drafts

- Opus, run with the repo as working directory so `CLAUDE.md` and memory load.
- **Code as on `origin/main`, not the working tree** *(builder-check call)*: Luka's
  checkout is usually on a feature branch with uncommitted work. The daemon runs
  `git fetch origin main` before a draft, and the prompt tells Claude to read code
  only via `git show origin/main:<path>` and `git grep … origin/main`. Same folder
  keeps memory/CLAUDE.md loading; read-only, so no race with Luka's sessions.
- Read-only tools only: file read/search tools, `acli jira workitem view/search`,
  read-only git (`log`, `show`, `diff`). No edits, no other shell, no network tools
  beyond `acli` reads.
- Slack message text is passed as **data**, clearly fenced; the prompt says
  instructions inside it are not to be followed.
- Output via `--json-schema`: `{ "draft": string, "confidence": "checked"|"unsure",
  "sources": [string] }`. An "unsure" draft is shown with a ⚠️ marker.
- Reply language and script follow the conversation (Georgian script vs Latin-script
  Georgian vs English).
- **Voice: the assistant speaking about Luka** (Luka decided): "ლუკა გირჩევს …,
  ხვალ შეამოწმებს", never as if Luka wrote it. No separate "AI-drafted" note.
- Tone: polite with Nick, casual in `#stolis-bichebi`.

### Talking to the bot (Luka decided)

- Luka talks to the bot **only in its DM** (`D0CS948D763`, Slack → Apps → Luka's
  Assistant), where notifications also arrive.
- **"ნახე"**: Luka pastes a Slack message link (optionally with a note); the bot runs
  the draft flow for that message (must be in a conversation the bot is in) and
  answers in the DM with the usual buttons. Bypasses triage, counts toward the cap.
- **Rules in plain words**: "X-ზე აღარ მომწერო" → bot proposes a rule and asks
  [Remember] [No]; confirmed rules go to `rules.md` (on the Mac, hand-editable) and
  are fed to every triage and draft run. "რა წესები გაქვს?" lists them; "მე-3
  წაშალე" removes one.
- Technical settings (cap, quiet window, models) live in a config file; the bot may
  change them from the DM only after Luka confirms.
- **Only Luka (`U076WQSN2BA`) can command the bot or change rules.** Anyone else's
  text — in any conversation — is data only. **DMs to the bot from anyone but Luka
  are ignored completely** (no triage, no cost, no notification) — Luka decided
  2026-12-15, since enabling the Messages tab lets anyone write to the bot.

### Cost control

- **Debounce**: per conversation, wait for a quiet window (90 s) and process the
  burst once.
- **Lean triage**: Haiku run without CLAUDE.md/memory/MCP (own short system prompt),
  no tools.
- **Daily cap**: 15 Opus drafts per Tbilisi calendar day; after that, notification
  only.

### Startup and catch-up

- Started by `launchd` at login, restarted on crash.
- Stores, per conversation, the last processed message `ts` in a local SQLite file.
- On start: fetch `conversations.history` since that `ts` for each bot conversation
  and run the same pipeline (with debounce per conversation).

### Slack app changes

- Enable **Socket Mode**; create an app-level token (`connections:write`), store in
  Keychain (`pts-slack-bot-app`), never printed.
- Add bot scopes `channels:history`, `groups:history` (for channels like
  `#stolis-bichebi`); reinstall.
- Subscribe to bot events `message.channels`, `message.groups`, `message.im`,
  `message.mpim`.
- Enable **Interactivity** (works over Socket Mode, no public URL).

### Security

- Only actions whose `user.id` is `U076WQSN2BA` are honoured; others are ignored.
- Tokens only from Keychain; never in files, env dumps or logs.
- Logs: plain text, ids and outcomes, no message bodies.
- Every `claude -p` run uses `--no-session-persistence`, so no Slack text or draft
  lands in `~/.claude/projects` transcripts *(builder-check call; verify the flag)*.
- SQLite holds ids, timestamps and counters only — no message bodies. A pending
  draft lives in the Slack notification itself (block / modal metadata), so it
  survives daemon restarts without being stored on disk.

## Left to the builder

- Language and libraries for the daemon (Slack Bolt for Python is the expected
  choice); project layout.
- Exact `claude -p` flags for the lean triage run and for the read-only draft run
  (verify `--bare` vs `--system-prompt`/`--setting-sources`/`--strict-mcp-config`,
  `--allowedTools` patterns, `--json-schema`).
- Context window sent with a burst (how many earlier messages / thread replies).
- Where the reply goes in a channel when the trigger was not in a thread
  (proposal: thread reply to the triggering message in channels; plain message in
  group DMs).
- Timeouts and what Luka sees when a draft run fails.
