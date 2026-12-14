---
trigger: glob
globs: "backend/main.py, backend/context_fetchers.py, backend/memory_edit.py, backend/pod_manager.py, backend/queue_manager.py"
description: "Keep the Comfy Studio tool program and panes working when app endpoints change."
---

# Comfy Studio compatibility (shared by Antigravity and Claude Code)

The separate creative project `F:\Stash\comfy-studio` (its own git repo) drives this app through
the studio tool program `server.mjs` (live copy: `C:\Users\epicv\.gemini\config\plugins\comfy-studio\`,
used by BOTH Antigravity and Claude Code). It calls these app endpoints: `/api/studio/*`,
`/api/pod/status`, `/api/pod/terminate`, `/api/runpod/pods*`, `/api/queue*`, `/api/outputs`,
`/api/gallery/favorites*`, `/api/default-models/resolve`, `/api/models/library`,
`/api/recipes*`, `/api/characters`, `/api/body-types`, `/api/assistant/edit/apply`,
`/api/settings/agent-mode`, and the context fetchers.

- If you rename, remove or change the request/response shape of any of these, update
  `server.mjs` in the SAME task (and both studio panes if the snapshot changes — see
  `F:\Stash\comfy-studio\GEMINI.md` "Keeping both environments in step"), then commit the
  comfy-studio repo too. Tell the user the studio was updated.
- Adding new endpoints needs nothing; offer to expose them as studio tools.
