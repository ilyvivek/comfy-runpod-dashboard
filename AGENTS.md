# AGENTS.md — Mandatory Behavior Rules for AI Assistants

This file defines non-negotiable operating rules for any AI coding agent (Roo, Claude Code, Copilot, etc.) working in this repository. These rules apply to **every** task, without exception, and take precedence over general defaults.

## 1. Always Push to GitHub

- **After ANY modification** to any file in this project (code, config, docs, assets), you MUST commit and push to the remote repository before ending the task or reporting completion:

  ```
  git add -A
  git commit -m "<clear, descriptive message>"
  git push origin main
  ```

- Never leave local commits unpushed. Never end a session with uncommitted changes.
- If a push fails (auth error, network error), report the failure explicitly to the user and retry once credentials/network are available. Do not silently skip pushing.

## 2. Repository

- Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`
- Default branch: `main`
- Commit messages: imperative mood, concise, descriptive (e.g., `Add pod idle watchdog auto-terminate`).

## 3. Secrets & Safety

- NEVER commit `.env`, API keys, tokens, or any secrets. Only `.env.example` may be committed.
- `.gitignore` must always exclude: `venv/`, `outputs/`, `dist/`, `build/`, `.env`.
- Before every push, verify no secret files are staged (`git status`).

## 4. Project Conventions

- Python 3.10+ / FastAPI backend in [`backend/`](backend/); all pip installs MUST use the venv executable (`.\venv\Scripts\python.exe -m pip ...`) — never global pip.
- Frontend lives in [`frontend/`](frontend/) as plain HTML/JS/CSS served by FastAPI; desktop shell via pywebview ([`desktop_app.py`](desktop_app.py)).
- ComfyUI workflow templates live in [`workflows/`](workflows/) in **API format**.
- Generated assets go to `outputs/YYYY-MM-DD/` (never committed).

## 5. Core Product Constraint

- The app must guarantee **$0.00 idle cost**: pods are 100% ephemeral, never use persistent volumes, and must be terminated on session end. Any change that risks leaving a pod running unattended is a bug.

## 6. Documentation

- Keep [`plans/plan.md`](plans/plan.md) updated when architecture decisions change.
- Update this file whenever new standing rules are agreed with the user (and push that change too).
