# Future Ideas — backlog of approved-but-not-yet-built features

## 1. Scoped raw-data access for the assistant (approved 2026-08-25)

The `request_raw_access` action shipped as a MINIMAL version: when the user
approves, the frontend fetches a bounded digest (last 20 tracked generations
with feedback) from `GET /api/tracking` and hands it to the AI as the next
chat message. Nothing raw is ever attached by default.

Possible refinements, in rough priority order:

1. **Server-side scope enforcement** — today the digest is built client-side.
   Move it to a backend endpoint (`POST /api/assistant/raw_excerpt`) that
   accepts a scope descriptor (`{"kind": "tracking", "limit": 20}` or
   `{"kind": "outputs_metadata", "filename": "..."}`) so scope limits are
   enforced server-side and logged.
2. **Expiry + one-shot token** — approval should grant access for exactly one
   message (it does, socially) AND expire after N minutes / one use
   (technically), so a stale approval can't be replayed by the frontend later.
3. **Finer scopes** — let the AI request exactly what it needs: one image's
   full metadata, ratings for one criterion, or the full history. Show the
   user precisely WHICH files/fields will be visible before they approve.
4. **Audit trail** — log every raw-access grant (when, what scope, how many
   records) to `dashboard.log` so the user can audit what the AI has ever
   seen.
5. **UI polish** — show the actual digest preview in the approval dialog
   before the user consents ("you are about to show the AI these 20 rows").

## 2. Fix the pod-side ComfyUI `git clone` hang (deferred 2026-09-22, user request)

**Symptom:** with the "Use pre-built ComfyUI image" toggle OFF, a pod can hang
at the "Downloading ComfyUI itself" stage and NEVER begin the model downloads.
Seen live 2026-09-21 21:41 + 21:44 (pods `bmiiatgazkx1ii`, `otbxtn1qh5z1eb`):
the archived pod-side logs (`dist/pod_logs/<pod_id>/<ts>/all.log`) end at
"Cloning into '/ComfyUI'..." — the `git clone
https://github.com/comfyanonymous/ComfyUI` stalled on those nodes (RunPod /
GitHub network variance; earlier runs the same day cloned in seconds). The
user terminated both pods before the bootstrap's 300 s git-clone timeout could
fire. NOT an app regression — the same flow succeeded at 21:36 and all day.

**Workaround (works today):** turn the toggle ON — the baked GHCR base image
skips the clone + pip stage entirely.

**Future fix ideas (pick one or more):**
1. Retry the `git clone` (2-3 attempts with a shorter per-attempt timeout)
   before failing the boot.
2. Fall back to a cached ComfyUI copy (e.g. download a release tarball from
   GitHub as a fallback when the clone stalls, or keep a ComfyUI tarball on
   the GHCR base image and untar it when the clone fails).
3. Surface the clone stage's elapsed time in the Live Progress panel so a
   slow clone reads as "still working" instead of "hung".
4. Consider making the baked-image toggle the DEFAULT once the base image is
   verified healthy (the user decides — it is currently opt-in).
