"""Character / body-type CONSISTENCY test (standalone harness-style script).

USER REQUEST (2026-09-27): verify that a saved character (or body type) produces
a CONSISTENT person across generations in TRULY INDEPENDENT environments — so no
content retention (chat history, a warm pod, a cached workflow) can be the reason
the images look alike.

WHY STANDALONE (not a normal harness case): the harness core spawns ONE app
instance per run and its app-close watcher aborts a check the moment the app
process exits. This test DELIBERATELY closes and reopens the app between
generations, so it manages the app lifecycle itself (reusing the harness's
spawn_app / shutdown_app + the AppDriver).

FLOW:
  1. Spawn the app; create a character via POST /api/characters (fixed seed +
     a simple appearance).
  2. Round 1: generate one image with the character.
  3. Terminate the pod, close the app, reopen a FRESH instance.
  4. Round 2: generate one image with the SAME character.
  5. Terminate the pod, close, reopen.
  6. Round 3: generate one image.
  7. Ask the USER to inspect the 3 images and confirm they look like the same
     person. The test CANNOT pass without the user's answer.

Run:
  .\\venv\\Scripts\\python.exe scripts\\test\\character_consistency.py
  .\\venv\\Scripts\\python.exe scripts\\test\\character_consistency.py --body-type
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "helpers"))

import harness  # noqa: E402
from app_driver import AppDriver  # noqa: E402

ROUNDS = 3
IMAGE_TIMEOUT_S = float(__import__("os").getenv("CRD_CHAR_IMAGE_TIMEOUT_S", "600"))
USE_BODY_TYPE = "--body-type" in sys.argv

CHARACTER_NAME = "Consistency Test"
BODY_TYPE_NAME = "Consistency Body"

CHARACTER_PROMPT = (
    f'Generate an image using my character "{CHARACTER_NAME}". '
    "Keep the character's appearance, model stack, settings, and seed exactly as saved — vary only the scene."
)
BODY_TYPE_PROMPT = (
    f'Generate an image using my body type "{BODY_TYPE_NAME}". '
    "Keep the physique exactly as saved, sample within its ranges, let the free attributes vary, "
    "and use a fresh seed so it is a different person with the same body."
)


def _outputs() -> list:
    items = harness.http_get("/api/outputs", timeout=10)
    return items if isinstance(items, list) else []


def _create_definition() -> None:
    """Create the character or body type via the API (needs a running app)."""
    if USE_BODY_TYPE:
        payload = {
            "name": BODY_TYPE_NAME,
            "gender": "female",
            "physique": "thick athletic hourglass figure, wide hips, thick thighs, slim waist, large natural breasts",
            "ranges": {"breast_size": "3-5"},
            "free_attributes": ["face", "hair", "eye_color", "skin_tone", "seed"],
            "notes": "consistency test body type",
        }
        res = harness.http_post("/api/body-types", payload, timeout=20)
        print("[test] Created body type:", res, flush=True)
    else:
        payload = {
            "name": CHARACTER_NAME,
            "gender": "female",
            "attributes": {"build": "thick athletic hourglass", "hair_color": "dark brown", "eye_color": "green"},
            "appearance": "a woman with a thick athletic hourglass figure, dark brown hair, green eyes, natural skin texture",
            "seed": 424242,
            "notes": "consistency test character",
        }
        res = harness.http_post("/api/characters", payload, timeout=20)
        print("[test] Created character:", res, flush=True)


async def _generate_one(round_no: int) -> str | None:
    """Spawn a FRESH app, generate one image, terminate the pod, close the app."""
    spawned = harness.spawn_app()
    driver = AppDriver(
        spawned["cdp_port"], harness.APP_URL, headless=False,
        log=lambda m: print("[driver]", m, flush=True),
    )
    new_name = None
    try:
        await driver.connect(timeout_s=60)
        before = {it.get("name") for it in _outputs()}
        await driver.open_assistant()
        prompt = BODY_TYPE_PROMPT if USE_BODY_TYPE else CHARACTER_PROMPT
        await driver.send_prompt(prompt)
        print(f"[test] Round {round_no}: prompt sent — waiting for a new image (up to {IMAGE_TIMEOUT_S:.0f}s)...", flush=True)
        deadline = time.time() + IMAGE_TIMEOUT_S
        while time.time() < deadline:
            await asyncio.sleep(5)
            for it in _outputs():
                if it.get("name") not in before:
                    new_name = it.get("name")
                    break
            if new_name:
                break
    finally:
        try:
            harness.http_post("/api/pod/terminate", timeout=20)
        except Exception:
            pass
        try:
            await driver.close()
        except Exception:
            pass
        harness.shutdown_app(spawned["child"])
    return new_name


async def main() -> int:
    print("=" * 72)
    print("Character / body-type consistency test" + (" (BODY TYPE)" if USE_BODY_TYPE else " (CHARACTER)"))
    print("=" * 72)

    # 1. Create the definition (needs a running app for the endpoint).
    spawned = harness.spawn_app()
    try:
        _create_definition()
    finally:
        harness.shutdown_app(spawned["child"])

    # 2. Generate 3 images, each in a FRESH app instance (no content retention).
    images: list[str | None] = []
    for r in range(1, ROUNDS + 1):
        print(f"\n--- Round {r}/{ROUNDS}: fresh app instance ---", flush=True)
        name = await _generate_one(r)
        print(f"[test] Round {r} image: {name}", flush=True)
        images.append(name)

    # 3. Ask the USER (the test cannot pass without the answer).
    print("\n" + "=" * 72)
    print("Generated images (in order):")
    for i, n in enumerate(images, 1):
        print(f"  {i}. {n}")
    print("=" * 72)
    if any(n is None for n in images):
        print("RESULT: FAIL — one or more rounds produced NO image (see the log above).")
        return 1
    # Write the filenames so the user can inspect them, and record the verdict.
    results_dir = Path(__file__).resolve().parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    if USE_BODY_TYPE:
        question = "Do the 3 images show DIFFERENT people (diversity) with the SAME body type/physique? (yes/no): "
        goal = "DIFFERENT people with the SAME body type"
    else:
        question = "Do all 3 images show the SAME person and the SAME physique? (yes/no): "
        goal = "the SAME person and physique"
    (results_dir / "character_consistency.txt").write_text(
        ("Body-type diversity test" if USE_BODY_TYPE else "Character consistency test") + "\n"
        + "\n".join(f"{i}. {n}" for i, n in enumerate(images, 1))
        + f"\n\nInspect these images and answer: {goal}?\n",
        encoding="utf-8",
    )
    # Verdict: --confirm=yes|no, else an interactive prompt, else UNKNOWN.
    confirm = None
    for a in sys.argv:
        if a.startswith("--confirm="):
            confirm = a.split("=", 1)[1].strip().lower()
    if confirm is None:
        try:
            confirm = input(question).strip().lower()
        except EOFError:
            confirm = ""
    if confirm in ("y", "yes"):
        print(f"\nRESULT: PASS — the user confirmed {goal}.")
        return 0
    if confirm in ("n", "no"):
        print(f"\nRESULT: FAIL — the user did not confirm {goal}.")
        return 1
    print("\nRESULT: UNKNOWN — no verdict given. Inspect the images listed above (also saved to "
          "scripts/test/results/character_consistency.txt) and re-run with --confirm=yes or --confirm=no.")
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
