"""List recent ComfyUI commits/tags (live GitHub API) to pick a pin ref."""
import httpx

# follow_redirects: the repo 301-redirects (org move) — GitHub API needs it.
r = httpx.get("https://api.github.com/repos/comfyanonymous/ComfyUI/commits",
              follow_redirects=True,
              params={"per_page": 10, "until": "2026-08-25T00:00:00Z"}, timeout=30)
print("status:", r.status_code)
data = r.json()
if isinstance(data, dict):
    print("API message:", data.get("message"))
else:
    for c in data:
        print(c["sha"][:12], c["commit"]["committer"]["date"], c["commit"]["message"].splitlines()[0][:70])

r2 = httpx.get("https://api.github.com/repos/comfyanonymous/ComfyUI/tags", params={"per_page": 5}, timeout=30, follow_redirects=True)
print("\ntags status:", r2.status_code)
for t in (r2.json() if isinstance(r2.json(), list) else []):
    print(t["name"], t["commit"]["sha"][:12])
