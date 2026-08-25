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
