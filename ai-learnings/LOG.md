# LOG.md — dated retrospectives (Claude Code + Antigravity)

Read on demand only (NOT loaded every chat). Newest entry at the bottom. Each entry:
date, tool, task, the numbers, what wasted limits, the strategy for next time. Rules that
proved themselves get promoted (with the user's yes) into `LEARNINGS.md`.

---

## 2026-12-19 — Claude Code — baseline measurement (why this system exists)

Measured from the saved chat records of the last 10 Claude Code chats on this app.

| Chat (start) | Opus steps | Avg conversation size per Opus step | Sonnet steps | Summarize-and-continue |
|---|---|---|---|---|
| 2026-12-17 | 1,453 | ~225k tokens | 1,195 | 4 |
| 2026-12-18 | 1,067 | ~221k tokens | 325 | 2 |
| 2026-12-15 | 741 | ~230k tokens | 370 | 1 |
| 2026-12-19 | 749 | ~216k tokens | 56 | 1 |
| small chats (5) | 40–230 | 61k–91k tokens | 0–61 | 0 |

What burned the limits:
- **Opus watched the harness itself.** In the 2026-12-17 chat, 461 of 1,173 Opus tool calls
  were harness runs, polls and result reads; 2026-12-18: 237 of 798; 2026-12-19: 188 of
  569. Each one re-sent a ~220k-token conversation.
- **Chats ran far too long.** Several tasks per chat, conversations near the size limit, up to
  4 summarize-and-continue cycles. Small one-task chats averaged ~70k tokens per step —
  about a third of the cost per step.
- **Opus did log reads and app-log digging directly** (51–106 per big chat).
- Sonnet helpers were already used for implementing, which worked — but the main seat
  still did most of the volume.

How the old chats behaved (second pass over the same records):
- **Unbatched steps:** 78–94% of Opus steps in the four big chats called ONE tool only.
  Antigravity's latest chat (2026-12-19, 93 main steps): 43% batched.
- **Repeated builds:** 14 exe builds in one Claude chat (2026-12-18); 6 builds in one
  Antigravity chat, all run by the main model.
- **Same file read 10x** in one chat (`runpod_manager.py`, `race.py`, `ah_create.js`) —
  reads in small slices instead of one whole-function read.
- **Mixed topics in one chat:** UI overhaul + design mockups + "check what Antigravity
  changed" + harness runs, all in one Opus conversation.
- **Double checking across tools:** the user asked Claude to re-verify Antigravity's harness
  work in a long Opus chat — a full main-model pass on work already reviewed.
- **The user had to step in:** "What is still taking so long?", "check again", "stop doing
  anything here, Antigravity is running the tests" — waits and monitoring were happening in
  the expensive seat.
- **Antigravity main model ran the harness 10 times itself** in an 84-minute chat
  (34.8M cached tokens re-read).

Strategy adopted (now in LEARNINGS.md): helpers run and watch the harness and return one
short report; one task per chat; fresh chat early; review by diff; capped fix loops.
