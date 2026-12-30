# Active user preferences (always loaded)

Standing user decisions not stated elsewhere. Update only when the user changes one.

- **Multi-test harness cycle (2026-12-22):** run each test ONCE, analyse, fix, then the next
  test; loop back only after every test has had one cycle. Fix test N while N+1 runs; rebuild
  only between runs.
- **No unsolicited A/B or baseline tests (2026-12-22 / 23):** all approved optimizations on
  together, one combined run; the user judges quality.
- **Paid GPU price ladder (2026-12-22):** paid tests climb to the next more expensive
  qualifying GPU above the A40 at $0.59/h (H100 is too expensive for now). After EVERY paid run
  give a table of all GPUs used so far: GPU/VRAM, provider, $/h, boot time, download time,
  generation time per shot (frames/res/steps), total pod time, total cost, cost per finished
  video second, result, notes. Keep it updated in the report
  "Explore faster, more expensive GPUs".
- **Paid video LoRAs (2026-12-22):** each paid video test combines as many of the model's LoRAs
  as possible in ONE clip (restore at teardown); record LoRAs and verdict in the reports
  "Long-form 9" and the overall long-form tracking report.
- **Never flag extreme LoRA strengths (2026-12-22):** unusual strengths are intentional.
- **WanH3 Hybrid from an opening still (2026-12-24):** keep the half-scale Wan 2.2 draft,
  render the final clip at full 2048x1152 with the still as the exact first frame, and verify
  `start_pod_video` boots the Wan I2V pair (not T2V) when starting from a still.
- **Pseudo-hybrid (LF15) is shelved (2026-12-25):** do not raise it, and do not mention the
  shelving in the app AI's instructions.
- **Plain-English generation explanations:** everyday words for what each step does.
- **UI consistency (2026-12-25):** new or changed UI matches the app's colors, spacing,
  typography and component style.
