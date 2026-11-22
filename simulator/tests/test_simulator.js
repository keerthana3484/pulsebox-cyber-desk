/**
 * Unit Tests for PulseBox Touchscreen Simulator (Phase 2)
 * Tests:
 * 1. Gesture recognizer: swipe, tap, hold edge cases including 1.8s release & 2.0s complete
 * 2. Card budget check: at most 5 text strings and <= 48 primitives
 * 3. Action slot visibility: AWS deploy slot never appears for GITHUB_ONLY or VIEW_ONLY
 */

const { describe, it } = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const { GestureRecognizer } = require("../gesture.js");
const { PixelRenderer } = require("../renderer.js");
const {
  CardRenderer,
  UI_COLORS,
  NIGHT_PALETTE_8,
  getStreakFlameTier,
  calculateBudgetMeter,
  formatLastDeployed,
  isLateNightTime,
  PHASE7_SPRITES,
  BUDGET_BANDS,
  FLAME_TIERS
} = require("../card_renderer.js");

const spritesData = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "sprites.json"), "utf-8")
);

describe("GestureRecognizer Pure Logic", () => {
  it("recognizes SWIPE right when dx > 45px within 350ms", () => {
    let swiped = null;
    const recognizer = new GestureRecognizer({
      onSwipe: (dir, dx, dur) => { swiped = { dir, dx, dur }; }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.touchMove(155, 102, 1150);
    recognizer.touchEnd(155, 102, 1200);

    assert.ok(swiped, "Swipe should be detected");
    assert.strictEqual(swiped.dir, "RIGHT");
    assert.strictEqual(swiped.dx, 55);
    assert.strictEqual(swiped.dur, 200);
  });

  it("recognizes SWIPE left when dx < -45px within 350ms", () => {
    let swiped = null;
    const recognizer = new GestureRecognizer({
      onSwipe: (dir, dx, dur) => { swiped = { dir, dx, dur }; }
    });

    recognizer.touchStart(150, 100, 1000);
    recognizer.touchMove(90, 100, 1100);
    recognizer.touchEnd(90, 100, 1150);

    assert.ok(swiped, "Left swipe should be detected");
    assert.strictEqual(swiped.dir, "LEFT");
    assert.strictEqual(swiped.dx, -60);
    assert.strictEqual(swiped.dur, 150);
  });

  it("does NOT swipe if travel <= 45px", () => {
    let swiped = false;
    const recognizer = new GestureRecognizer({
      onSwipe: () => { swiped = true; }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.touchEnd(140, 100, 1200); // dx = 40 <= 45

    assert.strictEqual(swiped, false, "Should not swipe for dx <= 45px");
  });

  it("does NOT swipe if duration > 350ms", () => {
    let swiped = false;
    const recognizer = new GestureRecognizer({
      onSwipe: () => { swiped = true; }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.touchEnd(180, 100, 1400); // dx = 80, but duration = 400ms > 350ms

    assert.strictEqual(swiped, false, "Should not swipe for duration > 350ms");
  });

  it("recognizes TAP under 300ms and under 12px movement", () => {
    let tapped = null;
    const recognizer = new GestureRecognizer({
      onTap: (x, y) => { tapped = { x, y }; }
    });

    recognizer.touchStart(80, 80, 1000);
    recognizer.touchMove(84, 83, 1100); // movement = sqrt(16+9) = 5px < 12px
    recognizer.touchEnd(84, 83, 1150); // duration = 150ms < 300ms

    assert.ok(tapped, "Tap should be recognized");
    assert.strictEqual(tapped.x, 80);
    assert.strictEqual(tapped.y, 80);
  });

  it("does NOT TAP if duration >= 300ms", () => {
    let tapped = false;
    const recognizer = new GestureRecognizer({
      onTap: () => { tapped = true; }
    });

    recognizer.touchStart(80, 80, 1000);
    recognizer.touchEnd(82, 82, 1350); // duration = 350ms

    assert.strictEqual(tapped, false, "Should not tap when duration >= 300ms");
  });

  it("does NOT TAP if movement >= 12px", () => {
    let tapped = false;
    const recognizer = new GestureRecognizer({
      onTap: () => { tapped = true; }
    });

    recognizer.touchStart(80, 80, 1000);
    recognizer.touchEnd(95, 80, 1100); // movement = 15px >= 12px

    assert.strictEqual(tapped, false, "Should not tap when movement >= 12px");
  });

  it("HOLD edge case: 1.8s release cancels with RELEASED_EARLY and does NOT complete", () => {
    let completed = false;
    let cancelInfo = null;
    const progressTicks = [];

    const recognizer = new GestureRecognizer({
      onHoldComplete: () => { completed = true; },
      onHoldCancel: (reason, dur) => { cancelInfo = { reason, dur }; },
      onHoldProgress: (prog) => { progressTicks.push(prog); }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.tick(1500); // at 500ms
    recognizer.tick(2000); // at 1000ms
    recognizer.tick(2500); // at 1500ms
    recognizer.touchEnd(103, 102, 2800); // released at 1800ms (1.8s)

    assert.strictEqual(completed, false, "1.8s hold must NOT complete");
    assert.ok(cancelInfo, "Cancel callback should be triggered");
    assert.strictEqual(cancelInfo.reason, "RELEASED_EARLY");
    assert.strictEqual(cancelInfo.dur, 1800);
    assert.ok(progressTicks.length > 0, "Progress should have been emitted during hold");
  });

  it("HOLD: 2.0s hold completes successfully", () => {
    let completed = false;
    let lastProgress = 0;

    const recognizer = new GestureRecognizer({
      onHoldComplete: () => { completed = true; },
      onHoldProgress: (prog) => { lastProgress = prog; }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.tick(2000); // 1000ms
    recognizer.tick(3000); // 2000ms (reaches 2.0s target)

    assert.strictEqual(completed, true, "2.0s hold must complete");
    assert.strictEqual(lastProgress, 1.0, "Progress should reach 1.0 at completion");
  });

  it("HOLD: movement > 15px radius cancels with MOVED_TOO_FAR", () => {
    let cancelReason = null;
    let completed = false;

    const recognizer = new GestureRecognizer({
      onHoldComplete: () => { completed = true; },
      onHoldCancel: (reason) => { cancelReason = reason; }
    });

    recognizer.touchStart(100, 100, 1000);
    recognizer.touchMove(110, 100, 1200); // dist = 10 <= 15
    assert.strictEqual(cancelReason, null, "Should still be holding within 15px");

    recognizer.touchMove(120, 100, 1400); // dist = 20 > 15px radius
    assert.strictEqual(cancelReason, "MOVED_TOO_FAR", "Should cancel when moving outside 15px radius");
    assert.strictEqual(completed, false);
  });
});

describe("Card Budget and Automated Budget Checks", () => {
  it("enforces budget: standard cards pass with <= 4 text strings and <= 48 primitives", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const testProjects = [
      { id: "p1", name: "Core API", type: "GITHUB_AWS", status: "GREEN", mascot_mood: "HAPPY", monthly_cost: 78.4 },
      { id: "p2", name: "Web Portal", type: "GITHUB_AWS", status: "AMBER", mascot_mood: "CAUTIOUS", monthly_cost: 135.5, stale: true },
      { id: "p3", name: "Auth Service", type: "GITHUB_ONLY", status: "RED", mascot_mood: "PANIC", monthly_cost: 0 },
      { id: "p4", name: "Docs Wiki", type: "VIEW_ONLY", status: "NO_CI", mascot_mood: "SLEEPING", monthly_cost: 14.2 }
    ];

    for (const project of testProjects) {
      const stats = cardRenderer.renderProjectCard(project, { totalPages: 4, pageIndex: 0, animTick: 0 }, true);
      assert.ok(stats.textStringCount <= 4, `Project ${project.id} text strings (${stats.textStringCount}) must be <= 4`);
      assert.ok(stats.primitiveCount <= 48, `Project ${project.id} primitives (${stats.primitiveCount}) must be <= 48`);
      assert.strictEqual(stats.exceeded, false);
    }
  });

  it("fails automated check when text string count exceeds 4", () => {
    const renderer = new PixelRenderer();
    renderer.startFrame();

    // Draw 6 text strings
    for (let i = 0; i < 6; i++) {
      renderer.drawText(10, 10 + i * 15, `STR_${i}`, "#ffffff", 1);
    }

    assert.throws(
      () => renderer.endFrame(true),
      /\[BudgetCheckFailed\] Exceeded budget: 6\/4 text strings/
    );
  });

  it("fails automated check when primitive count exceeds fixed ceiling (48)", () => {
    const renderer = new PixelRenderer();
    renderer.startFrame();

    // Draw 50 rect primitives
    for (let i = 0; i < 50; i++) {
      renderer.fillRect(i * 2, 10, 2, 10, "#ffffff");
    }

    assert.throws(
      () => renderer.endFrame(true),
      /\[BudgetCheckFailed\] Exceeded budget: 0\/4 text strings, 50\/48 primitives/
    );
  });
});

describe("Action Slot Visibility by Project Type", () => {
  it("GITHUB_ONLY renders Git push slot and NEVER renders AWS slot", () => {
    const renderer = new PixelRenderer();
    let awsSlotDrawn = false;
    let gitSlotDrawn = false;

    // Track text strings and sprites drawn
    const originalDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      if (text === "DEPLOY") awsSlotDrawn = true;
      if (text === "PUSH") gitSlotDrawn = true;
      return originalDrawText(x, y, text, color, scale);
    };
    const originalDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      if (spriteRows === PHASE7_SPRITES.ICON_ROCKET) awsSlotDrawn = true;
      if (spriteRows === PHASE7_SPRITES.ICON_BRANCH) gitSlotDrawn = true;
      return originalDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    const githubOnlyProject = {
      id: "auth-srv",
      name: "Auth Service",
      type: "GITHUB_ONLY",
      status: "RED",
      mascot_mood: "PANIC",
      monthly_cost: 0
    };

    cardRenderer.renderProjectCard(githubOnlyProject, { totalPages: 4, pageIndex: 2 }, true);

    assert.strictEqual(gitSlotDrawn, true, "Git push slot MUST be rendered for GITHUB_ONLY");
    assert.strictEqual(awsSlotDrawn, false, "AWS deploy slot MUST NOT exist in rendering at all for GITHUB_ONLY");
  });

  it("VIEW_ONLY renders lock icon and NEVER renders AWS slot or Git slot", () => {
    const renderer = new PixelRenderer();
    let awsSlotDrawn = false;
    let gitSlotDrawn = false;

    const originalDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      if (text === "DEPLOY") awsSlotDrawn = true;
      if (text === "PUSH") gitSlotDrawn = true;
      return originalDrawText(x, y, text, color, scale);
    };
    const originalDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      if (spriteRows === PHASE7_SPRITES.ICON_ROCKET) awsSlotDrawn = true;
      if (spriteRows === PHASE7_SPRITES.ICON_BRANCH) gitSlotDrawn = true;
      return originalDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    const viewOnlyProject = {
      id: "docs-wiki",
      name: "Docs Wiki",
      type: "VIEW_ONLY",
      status: "NO_CI",
      mascot_mood: "SLEEPING",
      monthly_cost: 14.2
    };

    cardRenderer.renderProjectCard(viewOnlyProject, { totalPages: 4, pageIndex: 3 }, true);

    assert.strictEqual(gitSlotDrawn, false, "Git push slot MUST NOT exist for VIEW_ONLY");
    assert.strictEqual(awsSlotDrawn, false, "AWS deploy slot MUST NOT exist for VIEW_ONLY");
  });

  it("GITHUB_AWS renders BOTH Git push slot and AWS deploy slot", () => {
    const renderer = new PixelRenderer();
    let awsSlotDrawn = false;
    let gitSlotDrawn = false;

    const originalDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      if (text === "DEPLOY") awsSlotDrawn = true;
      if (text === "PUSH") gitSlotDrawn = true;
      return originalDrawText(x, y, text, color, scale);
    };
    const originalDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      if (spriteRows === PHASE7_SPRITES.ICON_ROCKET) awsSlotDrawn = true;
      if (spriteRows === PHASE7_SPRITES.ICON_BRANCH) gitSlotDrawn = true;
      return originalDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    const githubAwsProject = {
      id: "core-api",
      name: "Core API",
      type: "GITHUB_AWS",
      status: "GREEN",
      mascot_mood: "HAPPY",
      monthly_cost: 78.4
    };

    cardRenderer.renderProjectCard(githubAwsProject, { totalPages: 4, pageIndex: 0 }, true);

    assert.strictEqual(gitSlotDrawn, true, "Git push slot MUST be rendered for GITHUB_AWS");
    assert.strictEqual(awsSlotDrawn, true, "AWS deploy slot MUST be rendered for GITHUB_AWS");
  });
});

describe("Phase 3: Two-Tier Action Engine Visual States & Budget Enforcement", () => {
  const sampleProject = {
    id: "core-api",
    name: "Core API",
    type: "GITHUB_AWS",
    status: "GREEN",
    mascot_mood: "HAPPY",
    monthly_cost: 78.4
  };

  it("passes budget in ARMED state with 5s countdown timer", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const stats = cardRenderer.renderProjectCard(sampleProject, {
      totalPages: 4,
      pageIndex: 0,
      actionState: {
        action: "DEPLOY_AWS",
        state: "ARMED",
        remaining_ms: 4800,
        error_code: null
      }
    }, true);

    assert.strictEqual(stats.exceeded, false, "ARMED state must strictly pass budget checks");
    assert.ok(stats.textStringCount <= 5, "ARMED state text strings must be <= 5");
    assert.ok(stats.primitiveCount <= 48, "ARMED state primitives must be <= 48");
  });

  it("does not render 'ARM 5s' text, renders shrinking bar instead", () => {
    const renderer = new PixelRenderer();
    const texts = [];
    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      texts.push(text);
      return origDrawText(x, y, text, color, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    cardRenderer.renderProjectCard(sampleProject, {
      totalPages: 4,
      pageIndex: 0,
      actionState: {
        action: "DEPLOY_AWS",
        state: "ARMED",
        remaining_ms: 3500
      }
    }, true);

    assert.ok(!texts.some(t => t.includes("ARM")), "Must NOT render 'ARM 5s' or 'ARM' text");
    assert.ok(!texts.some(t => t.includes("5s")), "Must NOT render countdown text string");
    assert.strictEqual(texts.includes("DEPLOY"), false, "In Phase 7 action slots are icon-only (zero text strings)");
  });

  it("passes budget in IN_PROGRESS state with 2-frame pixel spinner and NO text", () => {
    const renderer = new PixelRenderer();
    const texts = [];
    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      texts.push(text);
      return origDrawText(x, y, text, color, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    const stats = cardRenderer.renderProjectCard(sampleProject, {
      totalPages: 4,
      pageIndex: 0,
      actionState: {
        action: "DEPLOY_AWS",
        state: "IN_PROGRESS",
        remaining_ms: 0,
        error_code: null
      },
      animTick: 0
    }, true);

    assert.strictEqual(stats.exceeded, false, "IN_PROGRESS state must strictly pass budget checks");
    assert.ok(stats.textStringCount <= 5, "IN_PROGRESS text strings must be <= 5");
    assert.ok(stats.primitiveCount <= 48, "IN_PROGRESS primitives must be <= 48");
    assert.ok(!texts.some(t => t.includes("WAIT")), "Must NOT render '+ WAIT' or 'x WAIT' text");
  });

  it("passes budget in SUCCESS state with icon and NO text", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const stats = cardRenderer.renderProjectCard(sampleProject, {
      totalPages: 4,
      pageIndex: 0,
      actionState: {
        action: "PUSH_GITHUB",
        state: "SUCCESS",
        remaining_ms: 0,
        error_code: null
      }
    }, true);

    assert.strictEqual(stats.exceeded, false, "SUCCESS state must strictly pass budget checks");
    assert.ok(stats.textStringCount <= 5, "SUCCESS text strings must be <= 5");
    assert.ok(stats.primitiveCount <= 48, "SUCCESS primitives must be <= 48");
  });

  it("passes budget in FAILED state, overrides mascot to PANIC, and displays NO error text", () => {
    const renderer = new PixelRenderer();
    let mascotMoodDrawn = null;
    const texts = [];
    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      texts.push(text);
      return origDrawText(x, y, text, color, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    cardRenderer.renderMascot = function(mood, animTick) {
      mascotMoodDrawn = mood;
    };

    const stats = cardRenderer.renderProjectCard(sampleProject, {
      totalPages: 4,
      pageIndex: 0,
      actionState: {
        action: "PUSH_GITHUB",
        state: "FAILED",
        remaining_ms: 0,
        error_code: "ERR_BUILD_FAILED"
      },
      animTick: 0
    }, true);

    assert.strictEqual(stats.exceeded, false, "FAILED state must strictly pass budget checks");
    assert.ok(stats.textStringCount <= 5, "FAILED state text strings must be <= 5");
    assert.ok(stats.primitiveCount <= 48, "FAILED state primitives must be <= 48");
    assert.strictEqual(mascotMoodDrawn, "PANIC", "Mascot mood MUST be overridden to PANIC during FAILED state");
    assert.ok(!texts.some(t => t.includes("BUILD") || t.includes("FAIL")), "Must NOT render BUILD_FAIL as text on device");
  });
});

describe("Phase 5: Laptop Agent Visual Telemetry & Presence", () => {
  const baseProject = {
    id: "core-api",
    name: "Core API",
    type: "GITHUB_AWS",
    status: "GREEN",
    mascot_mood: "HAPPY",
    monthly_cost: 78.4,
    monthly_budget: 120.0,
    streak: 14,
    deploy_history: ["success", "success", "success", "success", "success"],
    has_uncommitted: false
  };

  it("uncommitted dot renders and strictly stays within card budget", () => {
    const renderer = new PixelRenderer();
    let dotDrawn = false;
    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      if (w === 4 && h === 4 && color === UI_COLORS.STALE_YELLOW) {
        dotDrawn = true;
      }
      return origFillRect(x, y, w, h, color);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);
    const dirtyProject = { ...baseProject, has_uncommitted: true };

    const stats = cardRenderer.renderProjectCard(dirtyProject, { totalPages: 4, pageIndex: 0 }, true);

    assert.strictEqual(dotDrawn, true, "Uncommitted changes small pixel dot MUST be rendered");
    assert.strictEqual(stats.exceeded, false, "Must pass card budget");
    assert.ok(stats.textStringCount <= 5, "Text strings must be <= 5");
    assert.ok(stats.primitiveCount <= 48, "Primitives must be <= 48");
  });

  it("renders SLEEPING mascot mood when laptop is idle and passes budget", () => {
    const renderer = new PixelRenderer();
    let moodDrawn = null;
    const cardRenderer = new CardRenderer(renderer, spritesData);
    cardRenderer.renderMascot = function(mood, animTick) {
      moodDrawn = mood;
    };

    const sleepingProject = { ...baseProject, mascot_mood: "SLEEPING" };
    const stats = cardRenderer.renderProjectCard(sleepingProject, { totalPages: 4, pageIndex: 0 }, true);

    assert.strictEqual(moodDrawn, "SLEEPING", "Mascot mood MUST be SLEEPING");
    assert.strictEqual(stats.exceeded, false, "Must pass card budget with SLEEPING mood");
    assert.ok(stats.textStringCount <= 5);
    assert.ok(stats.primitiveCount <= 48);
  });

  it("Git push slot turns grey when agent is offline and blue when online", () => {
    const renderer = new PixelRenderer();
    let gitSlotFill = null;
    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      // Slot 1 (Git push slot): x=16, y=202, w=136, h=32
      if (x === 16 && y === 202 && w === 136 && h === 32) {
        gitSlotFill = color;
      }
      return origFillRect(x, y, w, h, color);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // 1. Offline agent -> grey fill (#334155)
    cardRenderer.renderProjectCard(baseProject, { totalPages: 4, pageIndex: 0, agentOnline: false }, true);
    assert.strictEqual(gitSlotFill, "#334155", "Git push slot MUST be grey when agent is offline");

    // 2. Online agent -> blue fill (UI_COLORS.GIT_FILL)
    cardRenderer.renderProjectCard(baseProject, { totalPages: 4, pageIndex: 0, agentOnline: true }, true);
    assert.strictEqual(gitSlotFill, UI_COLORS.GIT_FILL, "Git push slot MUST be blue when agent is online");
  });
});

describe("Phase 7: Strict Layout, Sprites, Alerts, Night Mode & Primitives Budget", () => {
  const fullPhase7Projects = [
    {
      id: "core-api",
      name: "Core API",
      type: "GITHUB_AWS",
      status: "GREEN",
      mascot_mood: "HAPPY",
      monthly_cost: 78.4,
      monthly_budget: 120.0,
      streak: 14,
      deploy_history: ["success", "success", "success", "success", "success"],
      has_uncommitted: false,
      budget_state: "OK",
      alert: "NONE",
      tree_stage: "GROWN"
    },
    {
      id: "web-portal",
      name: "Web Portal",
      type: "GITHUB_AWS",
      status: "AMBER",
      mascot_mood: "CAUTIOUS",
      monthly_cost: 135.5,
      monthly_budget: 110.0,
      streak: 6,
      deploy_history: ["success", "failure", "success", "success", "success"],
      has_uncommitted: true,
      budget_state: "OVER",
      alert: "SPIKE",
      tree_stage: "GROWN"
    },
    {
      id: "auth-srv",
      name: "Auth Service",
      type: "GITHUB_ONLY",
      status: "RED",
      mascot_mood: "PANIC",
      monthly_cost: 0.0,
      monthly_budget: 0.0,
      streak: 0,
      deploy_history: ["success", "success", "failure", "failure", "failure"],
      has_uncommitted: false,
      budget_state: "OK",
      alert: "NONE",
      tree_stage: "GROWN"
    },
    {
      id: "docs-wiki",
      name: "Docs Wiki",
      type: "VIEW_ONLY",
      status: "NO_CI",
      mascot_mood: "SLEEPING",
      monthly_cost: 14.2,
      monthly_budget: 25.0,
      streak: 3,
      deploy_history: ["no_data", "no_data", "no_data", "no_data", "no_data"],
      has_uncommitted: false,
      budget_state: "OK",
      alert: "ZOMBIE",
      tree_stage: "SAPLING"
    }
  ];

  // 1. Every sprite state renders
  it("renders every sprite state correctly across states", () => {
    const spritesRendered = new Set();
    const renderer = new PixelRenderer();
    const origDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      // Find matching sprite key
      for (const [k, rows] of Object.entries(PHASE7_SPRITES)) {
        if (spriteRows === rows) {
          spritesRendered.add(k);
        }
      }
      return origDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // 1a. Normal piggy (<80%), Grown tree, Lit flame, Git & AWS icons
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0 }, true);
    assert.ok(spritesRendered.has("PIGGY_NORMAL"), "PIGGY_NORMAL must render for <80% budget");
    assert.ok(spritesRendered.has("TREE_GROWN"), "TREE_GROWN must render for tree_stage=GROWN");
    assert.ok(spritesRendered.has("FLAME_LIT"), "FLAME_LIT must render for streak > 0");
    assert.ok(spritesRendered.has("ICON_BRANCH"), "ICON_BRANCH must render for Push slot");
    assert.ok(spritesRendered.has("ICON_ROCKET"), "ICON_ROCKET must render for Deploy slot");

    // 1b. Broken piggy (>100%), Spike alert
    cardRenderer.renderProjectCard(fullPhase7Projects[1], { totalPages: 4, pageIndex: 1 }, true);
    assert.ok(spritesRendered.has("PIGGY_BROKEN"), "PIGGY_BROKEN must render for >100% budget");
    assert.ok(spritesRendered.has("ALERT_SPIKE"), "ALERT_SPIKE must render for spike alert");

    // 1c. Unlit flame (streak 0)
    cardRenderer.renderProjectCard(fullPhase7Projects[2], { totalPages: 4, pageIndex: 2 }, true);
    assert.ok(spritesRendered.has("FLAME_UNLIT"), "FLAME_UNLIT must render when streak is 0");

    // 1d. Cracked piggy (80-100%)
    const nearBudgetProj = {
      ...fullPhase7Projects[0],
      monthly_cost: 90.0,
      monthly_budget: 100.0,
      budget_state: "WARN"
    };
    cardRenderer.renderProjectCard(nearBudgetProj, { totalPages: 4, pageIndex: 0 }, true);
    assert.ok(spritesRendered.has("PIGGY_CRACKED"), "PIGGY_CRACKED must render for 80-100% budget");

    // 1e. Sapling tree, Lock icon, Zombie alert
    cardRenderer.renderProjectCard(fullPhase7Projects[3], { totalPages: 4, pageIndex: 3 }, true);
    assert.ok(spritesRendered.has("TREE_SAPLING"), "TREE_SAPLING must render for tree_stage=SAPLING");
    assert.ok(spritesRendered.has("ICON_LOCK"), "ICON_LOCK must render for VIEW_ONLY project");
    assert.ok(spritesRendered.has("ALERT_ZOMBIE"), "ALERT_ZOMBIE must render for zombie alert");

    // 1f. Wilted tree
    const wiltedProj = { ...fullPhase7Projects[0], tree_stage: "WILTED" };
    cardRenderer.renderProjectCard(wiltedProj, { totalPages: 4, pageIndex: 0 }, true);
    assert.ok(spritesRendered.has("TREE_WILTED"), "TREE_WILTED must render for tree_stage=WILTED");
  });

  // 2. Budget check passes for the worst-case combination
  it("passes automated budget check for the worst-case combination (<= 48 primitives)", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    // Worst-case combination:
    // GITHUB_AWS (both Push and Deploy slots active),
    // Over budget (>100%), streak > 0, alert active (ZOMBIE),
    // tree stage WILTED, uncommitted dot active, hold progress active,
    // 4 carousel pips, 4 signal bars, status bar time string.
    const worstCaseProj = {
      id: "worst-case-app",
      name: "Worst Case App",
      type: "GITHUB_AWS",
      status: "AMBER",
      mascot_mood: "CAUTIOUS",
      monthly_cost: 150.0,
      monthly_budget: 100.0,
      streak: 99,
      deploy_history: ["failure", "success", "failure", "success", "failure"],
      has_uncommitted: true,
      budget_state: "OVER",
      alert: "ZOMBIE",
      tree_stage: "WILTED"
    };

    const worstCaseState = {
      totalPages: 4,
      pageIndex: 1,
      isOnline: true,
      signalLevel: 4,
      timeString: "23:59",
      animTick: 0,
      focusedSlot: "DEPLOY",
      holdSlot: "DEPLOY",
      holdProgress: 0.75, // Adds perimeter progress border rects!
      actionState: { state: "ARMED", remaining_ms: 3200 } // Adds armed countdown bar!
    };

    // Must NOT throw BudgetCheckFailed with enforceBudget=true
    const stats = cardRenderer.renderProjectCard(worstCaseProj, worstCaseState, true);

    assert.strictEqual(stats.exceeded, false, "Worst-case combination must pass budget check");
    assert.ok(stats.primitiveCount <= 48, `Worst-case primitive count (${stats.primitiveCount}) must be <= 48`);
    assert.ok(stats.textStringCount <= 4, `Worst-case text strings (${stats.textStringCount}) must be <= 4`);
  });

  // 3. No alpha or blur anywhere
  it("renders with zero alpha and zero blur anywhere in day and night modes", () => {
    const recordedColors = [];
    const renderer = new PixelRenderer();

    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      if (color) recordedColors.push(color);
      return origFillRect(x, y, w, h, color);
    };

    const origDrawLine = renderer.drawLine.bind(renderer);
    renderer.drawLine = function(x0, y0, x1, y1, color) {
      if (color) recordedColors.push(color);
      return origDrawLine(x0, y0, x1, y1, color);
    };

    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      if (color) recordedColors.push(color);
      return origDrawText(x, y, text, color, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // Render day mode
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0 }, true);

    // Render night mode
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0, night: true }, true);

    for (const color of recordedColors) {
      assert.ok(!color.includes("rgba"), `No rgba colors allowed: found ${color}`);
      assert.ok(!color.includes("hsla"), `No hsla colors allowed: found ${color}`);
      assert.ok(!color.includes("/"), `No alpha channel slash notation allowed: found ${color}`);
      assert.ok(!color.includes("blur"), `No blur filter allowed: found ${color}`);
    }
  });

  // 4. Alert pip shows the more severe alert
  it("alert pip shows the more severe alert (ZOMBIE > SPIKE precedence)", () => {
    const renderer = new PixelRenderer();
    let renderedAlertSprite = null;

    const origDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      if (spriteRows === PHASE7_SPRITES.ALERT_ZOMBIE) {
        renderedAlertSprite = "ZOMBIE";
      } else if (spriteRows === PHASE7_SPRITES.ALERT_SPIKE) {
        renderedAlertSprite = "SPIKE";
      }
      return origDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // 4a. Both SPIKE and ZOMBIE conditions -> ZOMBIE must be rendered
    renderedAlertSprite = null;
    const dualAlertProj = {
      ...fullPhase7Projects[0],
      alert: "ZOMBIE",
      cost_spike: true,
      is_orphaned: true
    };
    cardRenderer.renderProjectCard(dualAlertProj, { totalPages: 4, pageIndex: 0 }, true);
    assert.strictEqual(renderedAlertSprite, "ZOMBIE", "ZOMBIE alert pip must take precedence over SPIKE");

    // 4b. SPIKE only -> SPIKE rendered
    renderedAlertSprite = null;
    const spikeOnlyProj = { ...fullPhase7Projects[0], alert: "SPIKE" };
    cardRenderer.renderProjectCard(spikeOnlyProj, { totalPages: 4, pageIndex: 0 }, true);
    assert.strictEqual(renderedAlertSprite, "SPIKE", "SPIKE alert pip must be rendered when only spike is active");

    // 4c. NONE -> No alert sprite rendered
    renderedAlertSprite = null;
    const noAlertProj = { ...fullPhase7Projects[0], alert: "NONE", cost_spike: false, is_orphaned: false };
    cardRenderer.renderProjectCard(noAlertProj, { totalPages: 4, pageIndex: 0 }, true);
    assert.strictEqual(renderedAlertSprite, null, "No alert pip should be rendered when alert is NONE");
  });

  // 5. Cost number turns red when over budget
  it("turns the cost number red when over budget and white when under budget", () => {
    const renderer = new PixelRenderer();
    let renderedTexts = [];

    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      renderedTexts.push({ text, color });
      return origDrawText(x, y, text, color, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // 5a. Under budget -> cost text is white
    renderedTexts = [];
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0 }, true);
    const costEntrySafe = renderedTexts.find(t => t.text.startsWith("$78"));
    assert.ok(costEntrySafe, "Cost text must be drawn for project with cost");
    assert.strictEqual(costEntrySafe.color, UI_COLORS.TEXT_WHITE, "Cost number must be white when under budget");

    // 5b. Over budget -> cost text is RED (#ef4444)
    renderedTexts = [];
    cardRenderer.renderProjectCard(fullPhase7Projects[1], { totalPages: 4, pageIndex: 1 }, true);
    const costEntryOver = renderedTexts.find(t => t.text.startsWith("$136") || t.text.startsWith("$135"));
    assert.ok(costEntryOver, "Cost text must be drawn for web-portal");
    assert.strictEqual(costEntryOver.color, UI_COLORS.TEXT_RED, "Cost number must turn RED when over budget");

    // 5c. Zero cost project -> cost text is NOT drawn at all
    renderedTexts = [];
    cardRenderer.renderProjectCard(fullPhase7Projects[2], { totalPages: 4, pageIndex: 2 }, true);
    const costEntryZero = renderedTexts.find(t => t.text.startsWith("$"));
    assert.strictEqual(costEntryZero, undefined, "Zero cost project must NOT draw cost text string");
  });

  // 6. Night palette swap & fixed 8-colour table
  it("swaps to darker palette in night mode and uses ONLY colors from the fixed 8-colour table", () => {
    const nightDrawnColors = new Set();
    const renderer = new PixelRenderer();

    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      if (color) nightDrawnColors.add(color.toLowerCase());
      return origFillRect(x, y, w, h, color);
    };

    const origDrawLine = renderer.drawLine.bind(renderer);
    renderer.drawLine = function(x0, y0, x1, y1, color) {
      if (color) nightDrawnColors.add(color.toLowerCase());
      return origDrawLine(x0, y0, x1, y1, color);
    };

    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      if (color) nightDrawnColors.add(color.toLowerCase());
      return origDrawText(x, y, text, color, scale);
    };

    const origDrawSprite = renderer.drawSprite.bind(renderer);
    renderer.drawSprite = function(x, y, spriteRows, palette, scale) {
      if (palette) {
        for (const [k, val] of Object.entries(palette)) {
          if (val) nightDrawnColors.add(val.toLowerCase());
        }
      }
      return origDrawSprite(x, y, spriteRows, palette, scale);
    };

    const cardRenderer = new CardRenderer(renderer, spritesData);

    // Render cards across states in night mode
    for (const proj of fullPhase7Projects) {
      cardRenderer.renderProjectCard(proj, { totalPages: 4, pageIndex: 0, night: true }, true);
    }

    // Verify fixed 8-colour table contains every single drawn color
    const valid8Table = new Set(NIGHT_PALETTE_8.map(c => c.toLowerCase()));
    assert.strictEqual(valid8Table.size, 8, "NIGHT_PALETTE_8 must contain exactly 8 unique colors");

    for (const drawnColor of nightDrawnColors) {
      assert.ok(
        valid8Table.has(drawnColor),
        `Color ${drawnColor} drawn during night mode is not in the fixed 8-colour table: ${Array.from(valid8Table).join(', ')}`
      );
    }

    // Mascot sleeping behavior:
    // Mascot sleeps when night=true and idle
    let drawnMood = null;
    const origRenderMascot = cardRenderer.renderMascot.bind(cardRenderer);
    cardRenderer.renderMascot = function(mood, animTick, isNight) {
      drawnMood = mood;
      return origRenderMascot(mood, animTick, isNight);
    };

    // Idle at night -> SLEEPING
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0, night: true, recentInput: false }, true);
    assert.strictEqual(drawnMood, "SLEEPING", "Mascot must sleep in night mode when idle");

    // Recent input at night -> WAKES UP (HAPPY)
    cardRenderer.renderProjectCard(fullPhase7Projects[0], { totalPages: 4, pageIndex: 0, night: true, recentInput: true }, true);
    assert.strictEqual(drawnMood, "HAPPY", "Recent input must wake up mascot in night mode");
  });

  // 7. Strictly max 4 text strings per card
  it("strictly enforces max 4 text strings per card across all projects", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    for (const proj of fullPhase7Projects) {
      let drawnTexts = [];
      const origDrawText = renderer.drawText.bind(renderer);
      renderer.drawText = function(x, y, text, color, scale) {
        drawnTexts.push(text);
        return origDrawText(x, y, text, color, scale);
      };

      const stats = cardRenderer.renderProjectCard(proj, { totalPages: 4, pageIndex: 0, timeString: "10:30" }, true);

      assert.ok(
        stats.textStringCount <= 4,
        `Project ${proj.id} has ${stats.textStringCount} text strings, must be <= 4`
      );

      // Verify no action slot text ("PUSH", "DEPLOY") was drawn!
      for (const t of drawnTexts) {
        assert.notStrictEqual(t, "PUSH", "Action slot must NOT draw 'PUSH' text string");
        assert.notStrictEqual(t, "DEPLOY", "Action slot must NOT draw 'DEPLOY' text string");
      }
    }
  });
});

describe("Phase 8: Null Cost and Stale Cost Visuals & Budget Enforcement", () => {
  it("renders grey dash glyph '--' when monthly_cost is null and passes budget (<= 4 strings, <= 48 primitives)", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const nullCostProject = {
      id: "p-null",
      name: "Cloud Service",
      type: "GITHUB_AWS",
      status: "GREEN",
      mascot_mood: "HAPPY",
      monthly_cost: null,
      monthly_budget: 100.0,
      streak: 5
    };

    let drawnTexts = [];
    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      drawnTexts.push({ text, color });
      return origDrawText(x, y, text, color, scale);
    };

    const stats = cardRenderer.renderProjectCard(nullCostProject, { totalPages: 1, pageIndex: 0, timeString: "14:30" }, true);

    // Verify dash glyph was drawn
    const dashText = drawnTexts.find(d => d.text === "--");
    assert.ok(dashText, "Must draw '--' dash glyph in place of cost when monthly_cost is null");
    assert.strictEqual(dashText.color, "#64748b", "Dash glyph must be drawn with grey text color");

    // Strictly enforce <= 4 text strings and <= 48 primitives
    assert.ok(stats.textStringCount <= 4, `Text string count (${stats.textStringCount}) must be <= 4`);
    assert.ok(stats.primitiveCount <= 48, `Primitive count (${stats.primitiveCount}) must be <= 48`);
    assert.strictEqual(stats.exceeded, false, "Must not exceed hardware card budget");
  });

  it("renders small stale mark when cost_stale is true and passes budget", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const staleCostProject = {
      id: "p-stale",
      name: "Billing Core",
      type: "GITHUB_AWS",
      status: "GREEN",
      mascot_mood: "HAPPY",
      monthly_cost: 142.0,
      cost_stale: true,
      monthly_budget: 200.0,
      streak: 12
    };

    let drawnRects = [];
    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      drawnRects.push({ x, y, w, h, color });
      return origFillRect(x, y, w, h, color);
    };

    const stats = cardRenderer.renderProjectCard(staleCostProject, { totalPages: 1, pageIndex: 0, timeString: "14:30" }, true);

    // Verify 2x2 stale mark was drawn
    const staleRect = drawnRects.find(r => r.w === 2 && r.h === 2 && r.y === 123);
    assert.ok(staleRect, "Must draw small 2x2 stale mark when cost is stale");

    assert.ok(stats.textStringCount <= 4, `Text string count (${stats.textStringCount}) must be <= 4`);
    assert.ok(stats.primitiveCount <= 48, `Primitive count (${stats.primitiveCount}) must be <= 48`);
    assert.strictEqual(stats.exceeded, false, "Must not exceed hardware card budget");
  });

  it("renders both dash glyph and stale mark when monthly_cost is null and cost_stale is true", () => {
    const renderer = new PixelRenderer();
    const cardRenderer = new CardRenderer(renderer, spritesData);

    const nullAndStaleProject = {
      id: "p-null-stale",
      name: "Data Sync",
      type: "GITHUB_AWS",
      status: "AMBER",
      mascot_mood: "CAUTIOUS",
      monthly_cost: null,
      cost_stale: true,
      streak: 0
    };

    let drawnTexts = [];
    const origDrawText = renderer.drawText.bind(renderer);
    renderer.drawText = function(x, y, text, color, scale) {
      drawnTexts.push({ text, color });
      return origDrawText(x, y, text, color, scale);
    };

    let drawnRects = [];
    const origFillRect = renderer.fillRect.bind(renderer);
    renderer.fillRect = function(x, y, w, h, color) {
      drawnRects.push({ x, y, w, h, color });
      return origFillRect(x, y, w, h, color);
    };

    const stats = cardRenderer.renderProjectCard(nullAndStaleProject, { totalPages: 1, pageIndex: 0, timeString: "14:30" }, true);

    const dashText = drawnTexts.find(d => d.text === "--");
    assert.ok(dashText, "Must draw '--' dash glyph");
    const staleRect = drawnRects.find(r => r.w === 2 && r.h === 2 && r.y === 123);
    assert.ok(staleRect, "Must draw small 2x2 stale mark");

    assert.ok(stats.textStringCount <= 4, `Text string count (${stats.textStringCount}) must be <= 4`);
    assert.ok(stats.primitiveCount <= 48, `Primitive count (${stats.primitiveCount}) must be <= 48`);
    assert.strictEqual(stats.exceeded, false, "Must not exceed hardware card budget");
  });
});



