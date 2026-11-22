const puppeteer = require("puppeteer-core");
const path = require("path");
const fs = require("fs");
const http = require("http");

async function capture() {
  const chromePath = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
  const edgePath = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
  const executablePath = fs.existsSync(chromePath) ? chromePath : edgePath;

  console.log(`Using browser: ${executablePath}`);

  // Spin up an internal static file server for simulator directory
  const simDir = path.join(__dirname, "..", "simulator");
  const server = http.createServer((req, res) => {
    let reqPath = req.url.split("?")[0];
    if (reqPath === "/" || reqPath === "") reqPath = "/index.html";
    const filePath = path.join(simDir, reqPath);
    if (!fs.existsSync(filePath)) {
      res.writeHead(404);
      res.end();
      return;
    }
    const ext = path.extname(filePath);
    const mimes = {
      ".html": "text/html",
      ".css": "text/css",
      ".js": "application/javascript",
      ".json": "application/json",
      ".png": "image/png"
    };
    res.writeHead(200, { "Content-Type": mimes[ext] || "text/plain" });
    fs.createReadStream(filePath).pipe(res);
  });

  await new Promise(resolve => server.listen(8089, "127.0.0.1", resolve));
  const baseUrl = "http://127.0.0.1:8089/index.html";

  const browser = await puppeteer.launch({
    executablePath,
    headless: true,
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-gpu"]
  });

  const page = await browser.newPage();
  await page.setViewport({ width: 1200, height: 900 });

  // Navigate to local simulator
  console.log(`Navigating to ${baseUrl}...`);
  await page.goto(baseUrl, { waitUntil: "networkidle0" });

  const screenHandle = await page.$("#screen");
  if (!screenHandle) {
    throw new Error("Could not find #screen canvas element");
  }

  const outDir = path.join(__dirname, "..", "docs", "screenshots");
  const brainDir = path.join(
    process.env.USERPROFILE || "C:\\Users\\ASUS",
    ".gemini",
    "antigravity-ide",
    "brain",
    "2460fc97-f7e1-40f2-8369-1ffc1a9717bd"
  );

  fs.mkdirSync(outDir, { recursive: true });
  fs.mkdirSync(brainDir, { recursive: true });

  async function saveScreenshot(filename) {
    const filePath = path.join(outDir, filename);
    await screenHandle.screenshot({ path: filePath });
    console.log(`Saved: ${filePath}`);

    if (fs.existsSync(brainDir)) {
      const brainPath = path.join(brainDir, filename);
      fs.copyFileSync(filePath, brainPath);
      console.log(`Copied to brain: ${brainPath}`);
    }
  }

  // Phase 5 Capture 1: Uncommitted Dot
  await page.select("#project-select", "0");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.has_uncommitted = true;
        proj.mascot_mood = "HAPPY";
      }
      sim.state.agentOnline = true;
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("uncommitted_dot.png");

  // Phase 5 Capture 2: SLEEPING state (mascot sleeping when laptop is idle)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.mascot_mood = "SLEEPING";
        proj.has_uncommitted = false;
      }
      sim.state.agentOnline = true;
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("sleeping_state.png");

  // 1. HAPPY Mood (Core API - Project 0)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.mascot_mood = "HAPPY";
        proj.has_uncommitted = false;
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("mood_happy.png");

  // 2. CAUTIOUS Mood (Web Portal - Project 1)
  await page.select("#project-select", "1");
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("mood_cautious.png");

  // 3. PANIC Mood (Auth Service - Project 2)
  await page.select("#project-select", "2");
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("mood_panic.png");

  // 4. SLEEPING Mood (Docs Wiki - Project 3)
  await page.select("#project-select", "3");
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("mood_sleeping.png");

  // 5. Blue Hold Ring (Push hold progress)
  await page.select("#project-select", "0");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = "PUSH";
      sim.state.holdProgress = 0.65;
      const st = sim.getProjectActionState("core-api");
      st.action = null;
      st.state = "IDLE";

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_push_hold_blue.png");

  // 6. Orange Hold Ring (Deploy hold progress)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = "DEPLOY";
      sim.state.holdProgress = 0.65;
      const st = sim.getProjectActionState("core-api");
      st.action = null;
      st.state = "IDLE";

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_deploy_hold_orange.png");

  // 7. ARMED Deploy state (Core API: High-visibility orange/red theme + 5s countdown shrinking bar)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = null;
      sim.state.holdProgress = 0;
      const st = sim.getProjectActionState("core-api");
      st.action = "DEPLOY_AWS";
      st.state = "ARMED";
      st.remaining_ms = 3500;

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_armed_deploy.png");

  // 8. IN_PROGRESS state (2-frame pixel spinner sprite, NO text string)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = null;
      sim.state.holdProgress = 0;
      const st = sim.getProjectActionState("core-api");
      st.action = "DEPLOY_AWS";
      st.state = "IN_PROGRESS";
      st.remaining_ms = 0;

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_in_progress.png");

  // 9. SUCCESS state (Checkmark icon sprite, NO text string)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = null;
      sim.state.holdProgress = 0;
      const st = sim.getProjectActionState("core-api");
      st.action = "DEPLOY_AWS";
      st.state = "SUCCESS";
      st.error_code = null;

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_success.png");

  // 10. FAILED state (Error icon sprite + PANIC mascot, NO text string)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.holdSlot = null;
      sim.state.holdProgress = 0.0;
      const st = sim.getProjectActionState("core-api");
      st.action = "DEPLOY_AWS";
      st.state = "FAILED";
      st.error_code = "ERR_BUILD_FAILED";

    }
  });
  await new Promise(r => setTimeout(r, 100));
  await saveScreenshot("action_failed_alarm.png");

  // 11. Pairing Screen
  // Reset action state & switch to connected mode without token
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const st = sim.getProjectActionState("core-api");
      st.state = "IDLE";
    }
    localStorage.removeItem("pulsebox_device_token");
    const modeSelect = document.getElementById("mode-select");
    modeSelect.value = "CONNECTED";
    modeSelect.dispatchEvent(new Event("change"));
  });

  await new Promise(r => setTimeout(r, 800));
  await saveScreenshot("screen_pairing.png");

  // -------------------------------------------------------------
  // Required Phase 7 Headless Screenshots (8 Exact Specifications)
  // -------------------------------------------------------------

  await page.evaluate(() => {
    localStorage.setItem("pulsebox_device_token", "test_token");
    const modeSelect = document.getElementById("mode-select");
    if (modeSelect) {
      modeSelect.value = "STANDALONE";
      modeSelect.dispatchEvent(new Event("change"));
    }
  });

  // 1. Normal Card (Core API: GREEN, streak 14, $78.40/120 OK, tree GROWN, no alert)
  await page.select("#project-select", "0");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.name = "Core API";
        proj.type = "GITHUB_AWS";
        proj.status = "GREEN";
        proj.mascot_mood = "HAPPY";
        proj.streak = 14;
        proj.monthly_cost = 78.4;
        proj.monthly_budget = 120.0;
        proj.budget_state = "OK";
        proj.tree_stage = "GROWN";
        proj.alert = "NONE";
        proj.has_uncommitted = false;
        proj.cost_spike = false;
        proj.is_orphaned = false;
        proj.late_night_dim = false;
        proj.night = false;
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("normal_card.png");

  // 2. Near-Budget Card (Core API at 80% boundary: WARN, cracked piggy, white cost text)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.monthly_cost = 96.0; // exactly 80% of $120
        proj.monthly_budget = 120.0;
        proj.budget_state = "WARN";
        proj.tree_stage = "GROWN";
        proj.alert = "NONE";
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("near_budget.png");

  // 3. Over-Budget Card (Web Portal at 123%: OVER, broken piggy, red cost text)
  await page.select("#project-select", "1");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[1];
      if (proj) {
        proj.monthly_cost = 135.5;
        proj.monthly_budget = 110.0;
        proj.budget_state = "OVER";
        proj.streak = 8;
        proj.tree_stage = "GROWN";
        proj.alert = "NONE";
        proj.cost_spike = false;
        proj.is_orphaned = false;
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("over_budget.png");

  // 4. Spike Alert (Cost Spike: ONE amber pip in status bar at x=270, y=6; no on-card glyphs)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      const proj = sim.state.projects[1];
      if (proj) {
        proj.alert = "SPIKE";
        proj.cost_spike = true;
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("spike_alert.png");

  // 5. Zombie Alert (Forgotten Resource: ONE red-orange pip in status bar at x=270, y=6; tree wilted)
  await page.select("#project-select", "3");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[3];
      if (proj) {
        proj.monthly_cost = 14.2;
        proj.monthly_budget = 25.0;
        proj.budget_state = "OK";
        proj.streak = 3;
        proj.tree_stage = "WILTED";
        proj.alert = "ZOMBIE";
        proj.is_orphaned = true;
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("zombie_alert.png");

  // 6. Unlit Flame (Auth Service with streak 0: unlit flame sprite, cost 0, zero piggy)
  await page.select("#project-select", "2");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[2];
      if (proj) {
        proj.streak = 0;
        proj.monthly_cost = 0;
        proj.monthly_budget = 0;
        proj.budget_state = "OK";
        proj.tree_stage = "SAPLING";
        proj.alert = "NONE";
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("unlit_flame.png");

  // 7. Worst-Case Card (Max elements within budget: 14-char name, uncommitted dot, tree, flame, broken piggy, red cost, 2 action slots, alert pip)
  await page.select("#project-select", "0");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.name = "CORE-PLATFORM";
        proj.type = "GITHUB_AWS";
        proj.status = "RED";
        proj.mascot_mood = "PANIC";
        proj.has_uncommitted = true;
        proj.tree_stage = "GROWN";
        proj.streak = 14;
        proj.monthly_cost = 150.0;
        proj.monthly_budget = 100.0;
        proj.budget_state = "OVER";
        proj.alert = "ZOMBIE";
        proj.deploy_history = ["failure", "failure", "failure", "failure", "failure"];
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("worst_case_card.png");

  // 8. Night Mode (Palette swap to fixed 8-colour table, sleeping mascot, no dimming overlay, no alpha/blur)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = true;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.night = true;
        proj.mascot_mood = "HAPPY"; // will switch to SLEEPING automatically when idle at night
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("night_mode.png");

  // Phase 8 Capture 1: Null Cost Card (Grey dash glyph '--' in place of cost)
  await page.select("#project-select", "0");
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.monthly_cost = null;
        proj.cost_stale = false;
        proj.mascot_mood = "HAPPY";
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("cost_null.png");

  // Phase 8 Capture 2: Stale Cost Card (Small stale dot next to cost)
  await page.evaluate(() => {
    if (window.pulseboxSimulator) {
      const sim = window.pulseboxSimulator;
      sim.state.night = false;
      const proj = sim.state.projects[0];
      if (proj) {
        proj.monthly_cost = 78.4;
        proj.cost_stale = true;
        proj.mascot_mood = "HAPPY";
      }
    }
  });
  await new Promise(r => setTimeout(r, 200));
  await saveScreenshot("cost_stale.png");

  await browser.close();
  server.close();
  console.log("All screenshots captured successfully from actual browser simulator!");
}

capture().catch((err) => {
  console.error("Capture failed:", err);
  process.exit(1);
});
