"""Temporary probe round 3: REST template schema. Delete after use."""
import httpx, json
from dotenv import dotenv_values

key = dotenv_values("dist/.env")["RUNPOD_API_KEY"].strip()
headers = {"Authorization": f"Bearer {key}"}

spec = httpx.get("https://rest.runpod.io/v1/openapi.json", timeout=20).json()
post = spec["paths"]["/templates"]["post"]
print("POST /templates summary:", post.get("summary"))
ref = post["requestBody"]["content"]["application/json"]["schema"]
print("schema ref:", json.dumps(ref)[:300])
# Resolve the ref
name = ref["$ref"].split("/")[-1]
schema = spec["components"]["schemas"][name]
print("FIELDS:")
for prop, meta in schema.get("properties", {}).items():
    print(f"  {prop}: {meta.get('type')} {('enum=' + str(meta.get('enum'))) if meta.get('enum') else ''} {('default=' + str(meta.get('default'))) if 'default' in meta else ''}")

# List existing templates to see structure of a real one
r = httpx.get("https://rest.runpod.io/v1/templates", headers=headers, timeout=20)
print("\nGET /templates ->", r.status_code)
tpls = r.json()
print(f"{len(tpls)} template(s)")
for t in tpls[:3]:
    print(" ", {k: t.get(k) for k in ("templateId", "name", "imageName")})
