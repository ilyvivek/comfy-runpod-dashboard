"use strict";

const fs = require("fs");
const path = require("path");

function main() {
  try {
    const lsAddress = (process.env.ANTIGRAVITY_LS_ADDRESS || "").trim();
    const csrfToken = (process.env.ANTIGRAVITY_CSRF_TOKEN || "").trim();
    const projectId = (process.env.ANTIGRAVITY_PROJECT_ID || "").trim();

    if (!lsAddress || !csrfToken) {
      process.exit(0);
    }

    const repoRoot = path.resolve(__dirname, "..", "..");
    const distDir = path.join(repoRoot, "dist");
    if (!fs.existsSync(distDir)) {
      fs.mkdirSync(distDir, { recursive: true });
    }

    const outPath = path.join(distDir, "agy_bridge.json");
    if (fs.existsSync(outPath)) {
      try {
        const existing = JSON.parse(fs.readFileSync(outPath, "utf8"));
        if (
          existing &&
          existing.ls_address === lsAddress &&
          existing.csrf_token === csrfToken &&
          (existing.project_id || "") === projectId
        ) {
          process.exit(0);
        }
      } catch (_) {
        // Rewrite if existing file is unreadable or invalid JSON.
      }
    }

    const payload = {
      ls_address: lsAddress,
      csrf_token: csrfToken,
      project_id: projectId,
      updated_at: new Date().toISOString(),
    };
    fs.writeFileSync(outPath, JSON.stringify(payload, null, 2), "utf8");
  } catch (_) {
    // Never block Antigravity on hook errors.
  }
  process.exit(0);
}

main();
