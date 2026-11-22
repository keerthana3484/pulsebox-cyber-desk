/**
 * PulseBox CardRenderer (Phase 7 Strict Layout)
 * Renders individual project cards and system screens (e.g. pairing)
 * within the strict 320x240 pixel-art constraints:
 * - Max 4 text strings per card: HH:MM, project name, streak number, cost (only if cost > 0).
 * - Action slots are icon-only: blue git-branch icon for Push, orange rocket icon for Deploy.
 * - VIEW_ONLY keeps lock icon only. No AWS slot is ever drawn for GITHUB_ONLY or VIEW_ONLY.
 * - Main area: mascot, tree sprite (sapling, grown, wilted), project name, flame sprite with streak,
 *   piggy sprite with cost (normal, cracked, broken), 5-dot deploy history strip.
 * - ONE alert pip in status bar: cost spike (amber), forgotten resource / zombie (red-orange).
 *   Precedence: ZOMBIE > SPIKE.
 * - Night mode: swap to pre-defined 8-color darker palette (zero alpha, zero blur).
 *   Mascot sleeps unless recent input.
 * - Card budget: <= 48 primitives.
 */

const STATUS_COLORS = {
  GREEN: "#166534",   // Deep emerald green
  AMBER: "#854d0e",   // Dark golden amber
  RED: "#991b1b",     // Deep crimson red
  NO_CI: "#334155"    // Flat slate grey
};

const UI_COLORS = {
  BG_STATUSBAR: "#0f172a",
  BG_ACTIONBAR: "#0f172a",
  BORDER_DARK: "#1e293b",
  TEXT_MUTED: "#94a3b8",
  TEXT_WHITE: "#ffffff",
  TEXT_RED: "#ef4444",
  SIGNAL_ACTIVE: "#ffffff",
  SIGNAL_INACTIVE: "#475569",
  PIP_ACTIVE: "#38bdf8",
  PIP_INACTIVE: "#475569",
  STALE_YELLOW: "#f59e0b",
  OFFLINE_ALERT: "#ef4444",

  // Action Slots & Themes
  GIT_BORDER: "#0369a1",
  GIT_FILL: "#075985",
  GIT_FOCUS: "#38bdf8",
  AWS_BORDER: "#c2410c",
  AWS_FILL: "#9a3412",
  AWS_FOCUS: "#fb923c",
  LOCK_COLOR: "#64748b",
  PROGRESS_RING: "#facc15",
  PROGRESS_RING_BLUE: "#38bdf8",

  // Action Engine States
  ARMED_BG: "#7f1d1d",
  ARMED_BORDER: "#f97316",
  ARMED_FLASH: "#ef4444",
  SPINNER_COLOR: "#38bdf8",
  SUCCESS_BG: "#15803d",
  SUCCESS_BORDER: "#22c55e",
  FAILED_BG: "#450a0a",
  FAILED_BORDER: "#ef4444",

  // Deploy History Strip Colors
  DEPLOY_SUCCESS: "#22c55e",
  DEPLOY_FAILURE: "#ef4444",
  DEPLOY_NO_DATA: "#64748b",

  // Alert Pip Colors
  ALERT_SPIKE: "#f59e0b",
  ALERT_ZOMBIE: "#f97316"
};

// Fixed 8-colour palette table for strict Night Mode (no new colours beyond these 8)
const NIGHT_PALETTE_8 = [
  "#000000", // Deep black background (status bar, action bar)
  "#0f172a", // Dark card body / panel fill
  "#1e293b", // Dark borders / dividers
  "#475569", // Dim text / inactive indicators / unlit flame / no_data dot
  "#0284c7", // Dim blue (Push slot, branch icon)
  "#166534", // Dim green (deploy success dot, tree grown/sapling)
  "#b45309", // Dim amber (warning, cracked piggy, cost spike alert, wilted tree)
  "#991b1b"  // Dim red (over budget, broken piggy, zombie alert, deploy failure dot)
];

const ACTION_SPRITES = {
  SPINNER_FRAME0: [
    "00033000",
    "00033000",
    "00033000",
    "33333333",
    "33333333",
    "00033000",
    "00033000",
    "00033000"
  ],
  SPINNER_FRAME1: [
    "33000033",
    "03300330",
    "00333300",
    "00033000",
    "00033000",
    "00333300",
    "03300330",
    "33000033"
  ],
  ERROR_ICON: [
    "55000055",
    "05500550",
    "00555500",
    "00055000",
    "00055000",
    "00555500",
    "05500550",
    "55000055"
  ],
  CHECK_ICON: [
    "00000088",
    "00000880",
    "00008800",
    "88088000",
    "08880000",
    "00800000",
    "00000000",
    "00000000"
  ]
};

const ACTION_PALETTE = {
  "0": null,
  "1": "#000000",
  "2": "#ffffff",
  "3": "#38bdf8",
  "5": "#ef4444",
  "8": "#22c55e"
};

const PHASE7_PALETTE = {
  "0": null,
  "1": "#000000",
  "2": "#ffffff",
  "3": "#38bdf8",
  "4": "#0369a1",
  "5": "#ef4444",
  "6": "#f59e0b",
  "7": "#1e293b",
  "8": "#22c55e",
  "9": "#f97316",
  "A": "#94a3b8"
};

const PHASE7_SPRITES = {
  FLAME_UNLIT: [
    "00070000",
    "00770700",
    "07000070",
    "70000007",
    "70000007",
    "07000070",
    "00777700",
    "00000000"
  ],
  FLAME_LIT: [
    "00060000",
    "00660600",
    "06666600",
    "66626660",
    "66222660",
    "66626660",
    "06666600",
    "00666000"
  ],
  PIGGY_NORMAL: [
    "00666600",
    "06666660",
    "62666666",
    "66666666",
    "06666660",
    "06666660",
    "06000060",
    "00000000"
  ],
  PIGGY_CRACKED: [
    "00661600",
    "06616660",
    "62166666",
    "66616666",
    "06616660",
    "06666660",
    "06000060",
    "00000000"
  ],
  PIGGY_BROKEN: [
    "00611500",
    "06100560",
    "62100555",
    "61000555",
    "06100560",
    "06010060",
    "06000060",
    "00000000"
  ],
  TREE_SAPLING: [
    "00000000",
    "00800800",
    "00080800",
    "00008000",
    "00008000",
    "00008000",
    "00066600",
    "00000000"
  ],
  TREE_GROWN: [
    "00088000",
    "00888800",
    "08888880",
    "08888880",
    "00888800",
    "00066000",
    "00066000",
    "00666600"
  ],
  TREE_WILTED: [
    "00060000",
    "06060600",
    "00666000",
    "00060000",
    "06060600",
    "00060000",
    "00060000",
    "00666600"
  ],
  ICON_BRANCH: [
    "00033000",
    "00333300",
    "00033033",
    "00030330",
    "00033300",
    "00030000",
    "00030000",
    "00000000"
  ],
  ICON_ROCKET: [
    "00009900",
    "00099990",
    "00992290",
    "09999900",
    "99999000",
    "99960000",
    "06650000",
    "00500000"
  ],
  ICON_LOCK: [
    "00077000",
    "00700700",
    "00700700",
    "07777770",
    "07777770",
    "07711770",
    "07777770",
    "00000000"
  ],
  ALERT_SPIKE: [
    "00006000",
    "00066000",
    "00660000",
    "06666600",
    "00066000",
    "00660000",
    "00600000",
    "00000000"
  ],
  ALERT_ZOMBIE: [
    "00555500",
    "05555550",
    "05155150",
    "05555550",
    "00555500",
    "00511500",
    "00555500",
    "00000000"
  ],
  HEARTBEAT: [
    "00000000",
    "00003000",
    "33030333",
    "00300000",
    "00000000",
    "00000000",
    "00000000",
    "00000000"
  ]
};

const BUDGET_BANDS = {
  SAFE: { color: "#22c55e", threshold: 0.80 },
  WARNING: { color: "#f59e0b", threshold: 1.00 },
  EXCEEDED: { color: "#ef4444" }
};

const FLAME_TIERS = {
  DORMANT: 0,
  SPARK: 1,
  ACTIVE: 2,
  BLAZING: 3,
  INFERNO: 4
};

function getStreakFlameTier(streak) {
  const s = Number(streak) || 0;
  if (s <= 0) return 0;
  if (s <= 3) return 1;
  if (s <= 7) return 2;
  if (s <= 14) return 3;
  return 4;
}

function calculateBudgetMeter(cost, budget) {
  const costVal = Math.max(0, Number(cost) || 0);
  const budgetVal = Math.max(0, Number(budget) || 0);
  let ratio = 0;
  let band = "SAFE";
  let color = "#22c55e";

  if (budgetVal <= 0) {
    ratio = costVal > 0 ? 1.0 : 0.0;
    band = "SAFE"; // If budget is zero or missing, budget_state is OK
    color = "#22c55e";
  } else {
    ratio = costVal / budgetVal;
    if (ratio < 0.80) {
      band = "SAFE";
      color = "#22c55e";
    } else if (ratio <= 1.00) {
      band = "WARNING";
      color = "#f59e0b";
    } else {
      band = "EXCEEDED";
      color = "#ef4444";
    }
  }

  return {
    cost: costVal,
    budget: budgetVal,
    ratio: Math.min(1.0, ratio),
    rawRatio: ratio,
    percent: Math.round(ratio * 1000) / 10,
    band: band,
    color: color
  };
}

function formatLastDeployed(branch, commit, timeAgo) {
  const b = branch || "main";
  const c = commit ? String(commit).slice(0, 7) : "head";
  const t = timeAgo || "recently";
  return `${b}@${c} · ${t}`;
}

function isLateNightTime(timeStr) {
  if (!timeStr || typeof timeStr !== "string") return false;
  const parts = timeStr.split(":");
  if (parts.length < 2) return false;
  const h = parseInt(parts[0], 10);
  if (isNaN(h)) return false;
  return h >= 22 || h < 6;
}

class CardRenderer {
  constructor(renderer, spritesData) {
    this.renderer = renderer;
    this.spritesData = spritesData || null;
  }

  setSpritesData(spritesData) {
    this.spritesData = spritesData;
  }

  /**
   * Render a complete project carousel card
   * @param {Object} project - Project state data
   * @param {Object} state - Carousel and device state
   * @param {boolean} enforceBudget - Whether to throw on budget exceed
   */
  renderProjectCard(project, state = {}, enforceBudget = true) {
    const r = this.renderer;
    r.startFrame();

    const actionState = state.actionState || { state: "IDLE" };
    const isFailed = (actionState.state === "FAILED");
    const animTick = state.animTick || 0;

    // Check Night Mode
    const isNight = Boolean(
      project.night ||
      project.late_night_dim ||
      state.night ||
      state.isNight ||
      (state.timeString && isLateNightTime(state.timeString))
    );

    // Active colors based on day vs night palette swap
    let statusBg;
    if (isNight) {
      statusBg = "#0f172a";
    } else {
      const status = project.status || "NO_CI";
      statusBg = STATUS_COLORS[status] || STATUS_COLORS.NO_CI;
    }

    // 1. Full Main Background
    r.fillRect(0, 20, 320, 176, statusBg);

    // If FAILED: flashing red border
    if (isFailed && (animTick === 0)) {
      const failBorder = isNight ? "#991b1b" : UI_COLORS.FAILED_BORDER;
      r.fillRect(0, 20, 320, 2, failBorder);
      r.fillRect(0, 194, 320, 2, failBorder);
      r.fillRect(0, 20, 2, 176, failBorder);
      r.fillRect(318, 20, 2, 176, failBorder);
    }

    // 2. Status Bar Area (0, 0, 320, 20) with ONE Alert Pip
    this.renderStatusBar(state, project, isNight);

    // 3. Center Mascot & Tree Sprite Beside Mascot
    let mascotMood = project.mascot_mood || "HAPPY";
    const recentInput = Boolean(
      state.recentInput ||
      (state.lastInputTime && ((state.now || Date.now()) - state.lastInputTime < 5000))
    );

    if (isFailed) {
      mascotMood = "PANIC";
    } else if (isNight) {
      // Mascot sleeps unless there was recent input
      mascotMood = recentInput ? mascotMood : "SLEEPING";
    }
    this.renderMascot(mascotMood, animTick, isNight);

    // Tree Sprite beside Mascot (3 states: GROWN, SAPLING, WILTED)
    this.renderTreeSprite(project.tree_stage, isNight);

    // 4. Project Name (max 14 chars, single line, centered) — Text String 2
    const rawName = String(project.name || "Untitled").slice(0, 14);
    const nameWidth = rawName.length * 12; // 5x7 scaled 2x: width = 12px
    const nameX = Math.max(20, Math.round((320 - nameWidth) / 2));
    const nameColor = isNight ? "#475569" : UI_COLORS.TEXT_WHITE;
    r.drawText(nameX, 96, rawName, nameColor, 2);

    // 4b. Uncommitted indicator dot
    if (project.has_uncommitted) {
      const dotX = Math.min(310, nameX + nameWidth + 6);
      const dotColor = isNight ? "#b45309" : UI_COLORS.STALE_YELLOW;
      r.fillRect(dotX, 101, 4, 4, dotColor);
    }

    // 5. Habits & Financial Row: Flame + Streak on left, Piggy + Cost on right
    this.renderHabitsAndFinancialRow(project, isNight);

    // 6. 5-Dot Deploy History Strip (above action bar at y=172)
    this.renderDeployHistory(project.deploy_history, 172, isNight);

    // 7. Action Bar (bottom 44px: y=196 to 240) — ICON ONLY, ZERO text strings
    this.renderActionBar(project, state, isNight);

    // Check budget
    return r.endFrame(enforceBudget);
  }

  /**
   * Render Small Tree Sprite Beside Mascot (8x8 scaled 2x = 16x16 at x=98, y=52)
   */
  renderTreeSprite(treeStage = "SAPLING", isNight = false) {
    const r = this.renderer;
    const stage = String(treeStage || "SAPLING").toUpperCase();
    let spriteRows = PHASE7_SPRITES.TREE_SAPLING;
    if (stage === "GROWN") {
      spriteRows = PHASE7_SPRITES.TREE_GROWN;
    } else if (stage === "WILTED") {
      spriteRows = PHASE7_SPRITES.TREE_WILTED;
    }

    const palette = (isNight && this.spritesData && this.spritesData.night_palette)
      ? this.spritesData.night_palette
      : ((this.spritesData && this.spritesData.palette) ? this.spritesData.palette : PHASE7_PALETTE);

    r.drawSprite(98, 52, spriteRows, palette, 2);
  }

  /**
   * Render Habits & Financial Row:
   * - Left: Flame sprite (unlit if streak 0, lit if > 0) + Streak number
   * - Right (only if cost > 0): Piggy sprite (normal/cracked/broken, hidden if budget 0) + Cost number
   *   Cost number turns red when over budget.
   */
  renderHabitsAndFinancialRow(project, isNight = false) {
    const r = this.renderer;
    const palette = (isNight && this.spritesData && this.spritesData.night_palette)
      ? this.spritesData.night_palette
      : ((this.spritesData && this.spritesData.palette) ? this.spritesData.palette : PHASE7_PALETTE);

    // --- Left: Flame + Streak ---
    const streakVal = Number(project.streak !== undefined ? project.streak : 0);
    const flameSprite = (streakVal > 0) ? PHASE7_SPRITES.FLAME_LIT : PHASE7_SPRITES.FLAME_UNLIT;
    r.drawSprite(76, 122, flameSprite, palette, 1);

    // Text String 3: Streak number
    const streakStr = String(streakVal);
    const streakColor = isNight ? "#475569" : UI_COLORS.TEXT_WHITE;
    r.drawText(88, 123, streakStr, streakColor, 1);

    // --- Right: Piggy + Cost (only if project has cost; grey dash glyph if null) ---
    const hasCostValue = (project.monthly_cost !== null && project.monthly_cost !== undefined);
    const isCostStale = Boolean(project.cost_stale || project.stale);

    if (!hasCostValue) {
      // Draw grey dash glyph in place of cost (Text String 4)
      const dashColor = isNight ? "#475569" : "#64748b";
      r.drawText(186, 123, "--", dashColor, 1);
      if (isCostStale) {
        // Small stale mark (2x2 pixel dot)
        const staleColor = isNight ? "#b45309" : "#f59e0b";
        r.fillRect(202, 123, 2, 2, staleColor);
      }
    } else {
      const monthlyCost = Number(project.monthly_cost);
      if (monthlyCost > 0) {
        const monthlyBudget = Number(project.monthly_budget || 0);
        const budgetState = project.budget_state
          ? String(project.budget_state).toUpperCase()
          : (monthlyBudget > 0
              ? (monthlyCost > monthlyBudget ? "OVER" : (monthlyCost >= monthlyBudget * 0.8 ? "WARN" : "OK"))
              : "OK");

        // Piggy sprite shown ONLY if budget > 0
        if (monthlyBudget > 0) {
          let piggySprite = PHASE7_SPRITES.PIGGY_NORMAL;
          if (budgetState === "OVER") {
            piggySprite = PHASE7_SPRITES.PIGGY_BROKEN;
          } else if (budgetState === "WARN") {
            piggySprite = PHASE7_SPRITES.PIGGY_CRACKED;
          }
          r.drawSprite(186, 122, piggySprite, palette, 1);
        }

        // Text String 4: Cost number (turns red when over budget)
        const costNum = Math.round(monthlyCost);
        const costStr = `$${costNum}`;
        let costColor;
        if (budgetState === "OVER") {
          costColor = isNight ? "#991b1b" : UI_COLORS.TEXT_RED;
        } else {
          costColor = isNight ? "#475569" : UI_COLORS.TEXT_WHITE;
        }
        const costX = (monthlyBudget > 0) ? 198 : 186;
        r.drawText(costX, 123, costStr, costColor, 1);

        if (isCostStale) {
          // Small stale mark (2x2 pixel dot)
          const staleX = costX + costStr.length * 6 + 2;
          const staleColor = isNight ? "#b45309" : "#f59e0b";
          r.fillRect(staleX, 123, 2, 2, staleColor);
        }
      }
    }
  }

  /**
   * Render 5-dot deploy history strip (success=green, failure=red, no_data=grey)
   */
  renderDeployHistory(history, startY = 172, isNight = false) {
    const r = this.renderer;
    const slots = (Array.isArray(history) && history.length === 5)
      ? history
      : ["no_data", "no_data", "no_data", "no_data", "no_data"];

    const dotSize = 4;
    const gap = 4;
    const totalWidth = 5 * dotSize + 4 * gap;
    const startX = Math.round((320 - totalWidth) / 2);

    for (let i = 0; i < 5; i++) {
      const val = slots[i];
      let color = isNight ? "#475569" : UI_COLORS.DEPLOY_NO_DATA;
      if (val === "success" || val === true) {
        color = isNight ? "#166534" : UI_COLORS.DEPLOY_SUCCESS;
      } else if (val === "failure" || val === false) {
        color = isNight ? "#991b1b" : UI_COLORS.DEPLOY_FAILURE;
      }
      r.fillRect(startX + i * (dotSize + gap), startY, dotSize, dotSize, color);
    }
  }

  /**
   * Render Status Bar (~20px top) with ONE alert pip
   * Text String 1: HH:MM time
   */
  renderStatusBar(state, project = {}, isNight = false) {
    const r = this.renderer;
    const bgBar = isNight ? "#000000" : UI_COLORS.BG_STATUSBAR;
    const borderDark = isNight ? "#1e293b" : UI_COLORS.BORDER_DARK;

    r.fillRect(0, 0, 320, 20, bgBar);
    r.drawLine(0, 20, 319, 20, borderDark);

    // Text String 1: HH:MM
    const timeStr = state.timeString || "12:00";
    const timeColor = isNight ? "#475569" : UI_COLORS.TEXT_MUTED;
    r.drawText(8, 6, timeStr, timeColor, 1);

    // Voxel Heartbeat Pulse Line (--/\_--)
    const hbPalette = (isNight && this.spritesData && this.spritesData.night_palette)
      ? this.spritesData.night_palette
      : ((this.spritesData && this.spritesData.palette) ? this.spritesData.palette : PHASE7_PALETTE);
    r.drawSprite(56, 6, PHASE7_SPRITES.HEARTBEAT, hbPalette, 1);

    // Carousel Page Pips (centered at x=160)
    const totalPages = Math.max(1, state.totalPages || 1);
    const pageIndex = Math.min(totalPages - 1, Math.max(0, state.pageIndex || 0));
    const pipSize = 4;
    const pipGap = 6;
    const totalPipsWidth = totalPages * pipSize + (totalPages - 1) * pipGap;
    const pipsStartX = Math.round((320 - totalPipsWidth) / 2);

    for (let i = 0; i < totalPages; i++) {
      let pipColor;
      if (isNight) {
        pipColor = (i === pageIndex) ? "#475569" : "#1e293b";
      } else {
        pipColor = (i === pageIndex) ? UI_COLORS.PIP_ACTIVE : UI_COLORS.PIP_INACTIVE;
      }
      r.fillRect(pipsStartX + i * (pipSize + pipGap), 8, pipSize, pipSize, pipColor);
    }

    // ONE Alert Pip: Shown ONLY when active (ZOMBIE > SPIKE precedence)
    const rawAlert = project.alert ? String(project.alert).toUpperCase() : "NONE";
    const isZombie = (rawAlert === "ZOMBIE") || Boolean(project.is_orphaned);
    const isSpike = (rawAlert === "SPIKE") || Boolean(project.cost_spike);

    const palette = (isNight && this.spritesData && this.spritesData.night_palette)
      ? this.spritesData.night_palette
      : ((this.spritesData && this.spritesData.palette) ? this.spritesData.palette : PHASE7_PALETTE);

    if (isZombie) {
      // More severe alert: Forgotten Resource (red-orange)
      r.drawSprite(270, 6, PHASE7_SPRITES.ALERT_ZOMBIE, palette, 1);
    } else if (isSpike) {
      // Cost Spike (amber)
      r.drawSprite(270, 6, PHASE7_SPRITES.ALERT_SPIKE, palette, 1);
    }

    // Signal bars or offline indicator
    const isOnline = state.isOnline !== false;
    if (!isOnline) {
      const flash = (state.animTick % 2 === 0);
      if (flash) {
        const offColor = isNight ? "#991b1b" : UI_COLORS.OFFLINE_ALERT;
        r.fillRect(296, 4, 14, 12, offColor);
        r.drawGlyph(301, 6, "!", isNight ? "#475569" : UI_COLORS.TEXT_WHITE, 1);
      }
    } else {
      const signalLevel = state.signalLevel !== undefined ? state.signalLevel : 4;
      const barWidth = 3;
      const barGap = 2;
      const barHeights = [3, 5, 8, 11];
      const startX = 296;

      for (let i = 0; i < 4; i++) {
        let barColor;
        if (isNight) {
          barColor = (i < signalLevel) ? "#475569" : "#1e293b";
        } else {
          barColor = (i < signalLevel) ? UI_COLORS.SIGNAL_ACTIVE : UI_COLORS.SIGNAL_INACTIVE;
        }
        const h = barHeights[i];
        r.fillRect(startX + i * (barWidth + barGap), 15 - h, barWidth, h, barColor);
      }
    }
  }

  /**
   * Render Mascot centered
   */
  renderMascot(mood = "HAPPY", animTick = 0, isNight = false) {
    if (!this.spritesData || !this.spritesData.sprites) return;

    const moodData = this.spritesData.sprites[mood] || this.spritesData.sprites.HAPPY;
    const frameKey = (animTick % 2 === 0) ? "frame0" : "frame1";
    const spriteRows = moodData ? moodData[frameKey] : null;

    if (spriteRows) {
      const palette = (isNight && this.spritesData.night_palette)
        ? this.spritesData.night_palette
        : (this.spritesData.palette || PHASE7_PALETTE);
      // Cheap ESP32 Idle Bob: 1px bob on odd animTick
      const bobY = (animTick % 2 === 1) ? 25 : 26;
      this.renderer.drawSprite(128, bobY, spriteRows, palette, 4);
    }
  }

  /**
   * Render Action Bar (~44px bottom)
   * Hard constraints:
   * - ZERO text strings anywhere in action slots!
   * - VIEW_ONLY: centered lock icon only. No Git, no AWS slot.
   * - GITHUB_ONLY: Git push slot only (blue branch icon). AWS slot MUST NOT exist at all!
   * - GITHUB_AWS: Git push slot (blue branch icon) and AWS deploy slot (orange rocket icon).
   */
  renderActionBar(project, state, isNight = false) {
    const r = this.renderer;
    const type = project.type || "VIEW_ONLY";
    const focusedSlot = state.focusedSlot || null;
    const holdSlot = state.holdSlot || null;
    const holdProgress = state.holdProgress || 0;
    const actionState = state.actionState || { state: "IDLE" };
    const animTick = state.animTick || 0;
    const isAgentOnline = (state.agentOnline !== false);

    const bgAction = isNight ? "#000000" : UI_COLORS.BG_ACTIONBAR;
    const borderDark = isNight ? "#1e293b" : UI_COLORS.BORDER_DARK;

    r.fillRect(0, 196, 320, 44, bgAction);
    r.drawLine(0, 196, 319, 196, borderDark);

    if (type === "VIEW_ONLY") {
      // Centered lock icon only
      const lockColor = isNight ? "#475569" : UI_COLORS.LOCK_COLOR;
      this.renderLockIcon(152, 210, lockColor);
      return;
    }

    const allowDeploy = (type === "GITHUB_AWS" && project.aws_deploy_allowed !== false);

    if (type === "GITHUB_ONLY" || (type === "GITHUB_AWS" && !allowDeploy)) {
      // Single Git push slot centered: ICON ONLY
      const slotX = 70;
      const slotY = 202;
      const slotW = 180;
      const slotH = 32;
      const isFocused = (focusedSlot === "PUSH");
      const isHolding = (holdSlot === "PUSH" && holdProgress > 0);
      const slotAction = (actionState.action === "PUSH_GITHUB" || actionState.action === "PUSH") ? actionState : null;

      this.renderActionSlot(slotX, slotY, slotW, slotH, "GIT", isFocused, isHolding, holdProgress, slotAction, animTick, isAgentOnline, isNight);
      return;
    }

    if (type === "GITHUB_AWS" && allowDeploy) {
      // Two slots: Push (blue branch) and Deploy (orange rocket): ICON ONLY
      const slotW = 136;
      const slotH = 32;
      const slotY = 202;

      // Slot 1: Push
      const pushX = 16;
      const isPushFocused = (focusedSlot === "PUSH");
      const isPushHolding = (holdSlot === "PUSH" && holdProgress > 0);
      const pushAction = (actionState.action === "PUSH_GITHUB" || actionState.action === "PUSH") ? actionState : null;
      this.renderActionSlot(pushX, slotY, slotW, slotH, "GIT", isPushFocused, isPushHolding, holdProgress, pushAction, animTick, isAgentOnline, isNight);

      // Slot 2: Deploy
      const deployX = 168;
      const isDeployFocused = (focusedSlot === "DEPLOY");
      const isDeployHolding = (holdSlot === "DEPLOY" && holdProgress > 0);
      const deployAction = (actionState.action === "DEPLOY_AWS" || actionState.action === "DEPLOY") ? actionState : null;
      this.renderActionSlot(deployX, slotY, slotW, slotH, "AWS", isDeployFocused, isDeployHolding, holdProgress, deployAction, animTick, true, isNight);
    }
  }

  /**
   * Render an action slot button (ICON ONLY — NO TEXT)
   */
  renderActionSlot(x, y, w, h, theme, isFocused, isHolding, holdProgress, actionInfo, animTick = 0, isAgentOnline = true, isNight = false) {
    const r = this.renderer;
    const isGit = (theme === "GIT");

    let fillColor, borderColor;
    if (isNight) {
      fillColor = "#0f172a";
      borderColor = isGit ? "#0284c7" : "#b45309";
    } else {
      fillColor = isGit ? (isAgentOnline ? UI_COLORS.GIT_FILL : "#334155") : UI_COLORS.AWS_FILL;
      borderColor = isFocused
        ? (isGit ? (isAgentOnline ? UI_COLORS.GIT_FOCUS : "#64748b") : UI_COLORS.AWS_FOCUS)
        : (isGit ? (isAgentOnline ? UI_COLORS.GIT_BORDER : "#475569") : UI_COLORS.AWS_BORDER);
    }

    const actionState = actionInfo ? actionInfo.state : "IDLE";
    let iconSprite = isGit ? PHASE7_SPRITES.ICON_BRANCH : PHASE7_SPRITES.ICON_ROCKET;
    let spriteScale = 2;

    if (actionState === "ARMED") {
      fillColor = isNight ? "#0f172a" : UI_COLORS.ARMED_BG;
      borderColor = isNight ? "#b45309" : ((animTick === 0) ? UI_COLORS.ARMED_BORDER : UI_COLORS.ARMED_FLASH);
      iconSprite = PHASE7_SPRITES.ICON_ROCKET;
    } else if (actionState === "DISPATCHING" || actionState === "IN_PROGRESS") {
      fillColor = isNight ? "#0f172a" : (isGit ? UI_COLORS.GIT_BORDER : UI_COLORS.AWS_BORDER);
      borderColor = isNight ? "#0284c7" : UI_COLORS.SPINNER_COLOR;
      iconSprite = (animTick === 0) ? ACTION_SPRITES.SPINNER_FRAME0 : ACTION_SPRITES.SPINNER_FRAME1;
      spriteScale = 1;
    } else if (actionState === "SUCCESS") {
      fillColor = isNight ? "#0f172a" : UI_COLORS.SUCCESS_BG;
      borderColor = isNight ? "#166534" : UI_COLORS.SUCCESS_BORDER;
      iconSprite = ACTION_SPRITES.CHECK_ICON;
      spriteScale = 1;
    } else if (actionState === "FAILED") {
      fillColor = isNight ? "#0f172a" : UI_COLORS.FAILED_BG;
      borderColor = isNight ? "#991b1b" : ((animTick === 0) ? UI_COLORS.FAILED_BORDER : "#7f1d1d");
      iconSprite = ACTION_SPRITES.ERROR_ICON;
      spriteScale = 1;
    }

    // Slot background & border (flat rectangular primitives)
    r.fillRect(x, y, w, h, fillColor);
    r.fillRect(x, y, w, 2, borderColor);
    r.fillRect(x, y + h - 2, w, 2, borderColor);
    r.fillRect(x, y, 2, h, borderColor);
    r.fillRect(x + w - 2, y, 2, h, borderColor);

    // Shrinking pixel bar for ARMED countdown (strictly no text)
    if (actionState === "ARMED") {
      const remainingMs = actionInfo.remaining_ms !== undefined ? actionInfo.remaining_ms : 5000;
      const ratio = Math.max(0, Math.min(1.0, remainingMs / 5000));
      const trackW = w - 8;
      const barW = Math.round(trackW * ratio);
      const trackColor = isNight ? "#1e293b" : "#450a0a";
      const barColor = isNight ? "#b45309" : UI_COLORS.ARMED_BORDER;
      r.fillRect(x + 4, y + h - 5, trackW, 2, trackColor);
      if (barW > 0) {
        r.fillRect(x + 4, y + h - 5, barW, 2, barColor);
      }
    }

    // Centered icon sprite (NO TEXT STRING IS EVER DRAWN)
    const iconW = 8 * spriteScale;
    const iconH = 8 * spriteScale;
    const iconX = Math.round(x + (w - iconW) / 2);
    const iconY = Math.round(y + (h - iconH) / 2) + ((actionState === "ARMED") ? -2 : 0);
    const palette = (isNight && this.spritesData && this.spritesData.night_palette)
      ? this.spritesData.night_palette
      : ((this.spritesData && this.spritesData.palette) ? this.spritesData.palette : PHASE7_PALETTE);
    r.drawSprite(iconX, iconY, iconSprite, palette, spriteScale);

    // Progress border when holding
    if (isHolding && holdProgress > 0) {
      let ringColor;
      if (isNight) {
        ringColor = isGit ? "#0284c7" : "#b45309";
      } else {
        ringColor = isGit ? UI_COLORS.PROGRESS_RING_BLUE : UI_COLORS.PROGRESS_RING;
      }
      this.renderProgressBorder(x, y, w, h, holdProgress, ringColor);
    }
  }

  /**
   * Pixel-segmented perimeter progress indicator
   */
  renderProgressBorder(x, y, w, h, progress, color = UI_COLORS.PROGRESS_RING) {
    const r = this.renderer;
    const perimeter = 2 * (w + h);
    const activeLength = Math.round(perimeter * Math.min(1.0, progress));
    const thickness = 2;

    const topLen = Math.min(w, activeLength);
    if (topLen > 0) {
      r.fillRect(x, y, topLen, thickness, color);
    }
    if (activeLength > w) {
      const rightLen = Math.min(h, activeLength - w);
      r.fillRect(x + w - thickness, y, thickness, rightLen, color);
    }
    if (activeLength > w + h) {
      const botLen = Math.min(w, activeLength - (w + h));
      r.fillRect(x + w - botLen, y + h - thickness, botLen, thickness, color);
    }
    if (activeLength > 2 * w + h) {
      const leftLen = Math.min(h, activeLength - (2 * w + h));
      r.fillRect(x, y + h - leftLen, thickness, leftLen, color);
    }
  }

  /**
   * Small pixel-art lock icon for VIEW_ONLY
   */
  renderLockIcon(x, y, color = UI_COLORS.LOCK_COLOR) {
    const r = this.renderer;
    const palette = {
      "0": null,
      "7": color,
      "1": color
    };
    r.drawSprite(x, y, PHASE7_SPRITES.ICON_LOCK, palette, 2);
  }

  /**
   * Render Pairing Screen
   */
  renderPairingScreen(code = "000000", state = {}) {
    const r = this.renderer;
    r.startFrame();

    r.fillRect(0, 0, 320, 240, UI_COLORS.BG_STATUSBAR);
    r.drawText(88, 24, "PAIRING REQUIRED", UI_COLORS.TEXT_WHITE, 1);
    r.drawLine(40, 38, 280, 38, UI_COLORS.BORDER_DARK);

    this.renderMascot("CAUTIOUS", state.animTick || 0, false);

    r.drawText(64, 120, "ENTER CODE ON DASHBOARD", UI_COLORS.TEXT_MUTED, 1);

    const digitScale = 3;
    const digitW = 8 * digitScale;
    const gap = 8;
    const totalW = 6 * digitW + 5 * gap;
    const startX = Math.round((320 - totalW) / 2);
    const codeStr = String(code).padStart(6, "0");

    for (let i = 0; i < 6; i++) {
      const char = codeStr[i];
      const dx = startX + i * (digitW + gap);
      r.fillRect(dx - 2, 142, digitW + 4, 30, UI_COLORS.BORDER_DARK);
      r.drawLargeDigit(dx, 145, char, UI_COLORS.PIP_ACTIVE, digitScale);
    }

    r.drawText(80, 206, "pulsebox.local:5000", UI_COLORS.PIP_ACTIVE, 1);

    return r.endFrame(false);
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    CardRenderer,
    STATUS_COLORS,
    UI_COLORS,
    NIGHT_PALETTE_8,
    getStreakFlameTier,
    calculateBudgetMeter,
    formatLastDeployed,
    isLateNightTime,
    PHASE7_SPRITES,
    PHASE7_PALETTE,
    BUDGET_BANDS,
    FLAME_TIERS
  };
}
