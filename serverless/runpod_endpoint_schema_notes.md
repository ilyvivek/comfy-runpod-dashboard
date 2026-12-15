# RunPod Serverless endpoint API - trimmed notes

Source: GET https://api.runpod.io/v2/openapi.json (fetched 2026-12-15). Base `https://api.runpod.io/v2`,
header `Authorization: Bearer <RUNPOD_API_KEY>`.

Paths: `GET/POST /serverless`, `GET/PATCH/DELETE /serverless/{id}`, `GET /serverless/{id}/workers`
(`{"workers":[...], "summary":{...}, "endpointVersion":int}`), `/serverless/{id}/builds`, `/releases`,
`/metrics/*`, `/serverless/{id}/workers/{workerId}/logs`; GPU catalog `GET /catalog/gpus`
(`{"gpus":[{id,name,memory(GB),pool,price,...}]}`).

## PATCH /serverless/{id} (all fields optional)
- `workers`: `{min:int>=0, max:int>=0, idleTimeout:int 1-3600 (seconds), initTimeout:int|null 60-14400}`
- `gpu`: `{pools:[pool ids], excludedTypes:[gpu type ids], count:int>=1, allowedCudaVersions:[..], minCudaVersion:".."}`
- `image`, `disk` (GB), `env` {k:v}, `ports` ["80/http"], `registry`, `name`, `cmd`/`entrypoint`/`args`
- `flashboot`: OFF | FLASHBOOT | PRIORITY_FLASHBOOT
- `scaling`: `{type:"QUEUE_DELAY",queueDelay}` or `{type:"REQUEST_COUNT",requestCount}`
- `dataCenterIds`, `networkVolumes`, `mounts`, `timeout` (ms), `templateId`
- Unknown fields are rejected (HTTP 422).

## GET /serverless/{id} response (fields the app uses)
`id, name, type ("QUEUE"|"LOAD_BALANCER"), image, disk, env, ports, workers{min,max,idleTimeout,initTimeout},
gpu{pools,excludedTypes,count,allowedCudaVersions,minCudaVersion}, requestUrls (LB: base + health),
flashboot, timeout, scaling, version, createdAt`.

## GPU pools (from /catalog/gpus, memory GB)
AMPERE_24 (3090, L4, A5000), ADA_24 (4090), ADA_32_PRO (5090), AMPERE_48 (A40, A6000),
ADA_48_PRO (L40, L40S, 6000 Ada, + a Blackwell MIG slice), AMPERE_80 (A100), ADA_80_PRO (H100), more.
The app excludes the two "RTX PRO 6000 Blackwell ... MIG" types (the image's torch is cu128, no Blackwell).

## App behaviour
- start a session: PATCH `{"workers":{"min":0,"max":1}, "gpu":{"excludedTypes":[...]}, "env":{...tokens merged}}`
- end a session: PATCH `{"workers":{"min":0,"max":0}}`
- LB data plane: `https://ID.api.runpod.ai/<path>`, `Authorization: Bearer <key>`; `/ping` 200 ready, 204 starting.
