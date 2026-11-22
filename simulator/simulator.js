/**
 * PulseBox Touchscreen Simulator (Phase 2)
 * Orchestrates:
 * - 320x240 Canvas display with PixelRenderer and CardRenderer
 * - Pure GestureRecognizer for SWIPE, TAP, and HOLD (2.0s completion, 1.8s cancel)
 * - Standalone mode with 4 sample projects (covers all 4 moods, all 4 statuses, all 3 types)
 * - WebSocket live pairing and streaming from ws://localhost:5000/ws/device
 * - Developer panel controls and hardware budget inspection
 */

(function () {
  // 4 Sample Projects as defined in mock providers and spec
  const SAMPLE_PROJECTS = [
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
      tree_stage: "GROWN",
      last_deployed_branch: "main",
      last_deployed_commit: "3f8a1bc",
      last_deployed_time: "2h ago",
      cost_spike: false,
      is_orphaned: false,
      stale: false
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
      tree_stage: "GROWN",
      last_deployed_branch: "main",
      last_deployed_commit: "8e2d4fc",
      last_deployed_time: "1d ago",
      cost_spike: true,
      is_orphaned: false,
      stale: true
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
      tree_stage: "GROWN",
      last_deployed_branch: "staging",
      last_deployed_commit: "1a4c9bc",
      last_deployed_time: "4d ago",
      cost_spike: false,
      is_orphaned: false,
      stale: false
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
      tree_stage: "SAPLING",
      last_deployed_branch: "master",
      last_deployed_commit: "c72f10d",
      last_deployed_time: "18d ago",
      cost_spike: false,
      is_orphaned: true,
      stale: false
    }
  ];

  // Simulator State
  const state = {
    mode: "STANDALONE", // "STANDALONE" or "CONNECTED"
    projects: [...SAMPLE_PROJECTS],
    activeProjectIndex: 0,
    isOnline: true,
    signalLevel: 4,
    animTick: 0, // 0 or 1 at 1 Hz
    timeString: "12:00",
    night: false,
    focusedSlot: null, // "PUSH" or "DEPLOY" or null
    holdSlot: null,
    holdProgress: 0.0,

    // Pairing & Connection
    isPaired: true,
    pairingCode: "000000",
    ws: null,
    wsUrl: "ws://localhost:5000/ws/device",
    token: localStorage.getItem("pulsebox_device_token") || null,

    // Dev overrides
    overrides: {
      type: "AUTO",
      status: "AUTO",
      mood: "AUTO",
      cost: "",
      offline: false,
      stale: false
    },

    // Phase 3: Action Engine states per project
    projectActionStates: {}
  };

  let renderer = null;
  let cardRenderer = null;
  let recognizer = null;
  let canvas = null;
  let spritesData = null;

  // DOM elements cache
  const ui = {};

  async function init() {
    canvas = document.getElementById("screen");
    renderer = new PixelRenderer(canvas);
    cardRenderer = new CardRenderer(renderer);

    // Cache UI elements
    ui.modeSelect = document.getElementById("mode-select");
    ui.statusBadge = document.getElementById("conn-status-badge");
    ui.projectSelect = document.getElementById("project-select");
    ui.overrideType = document.getElementById("override-type");
    ui.overrideStatus = document.getElementById("override-status");
    ui.overrideMood = document.getElementById("override-mood");
    ui.overrideCost = document.getElementById("override-cost");
    ui.toggleOffline = document.getElementById("toggle-offline");
    ui.toggleStale = document.getElementById("toggle-stale");
    ui.btnPrev = document.getElementById("btn-prev");
    ui.btnNext = document.getElementById("btn-next");
    ui.btnApprove = document.getElementById("btn-approve");
    ui.btnClearToken = document.getElementById("btn-clear-token");
    ui.wsUrlInput = document.getElementById("ws-url");
    ui.btnConnectWs = document.getElementById("btn-connect-ws");
    ui.budgetTexts = document.getElementById("budget-texts");
    ui.budgetPrimitives = document.getElementById("budget-primitives");
    ui.logStream = document.getElementById("log-stream");
    ui.pairingInfo = document.getElementById("pairing-info");
    ui.pairingCodeDisplay = document.getElementById("pairing-code-display");

    // Load sprites data
    if (typeof PULSEBOX_SPRITES !== "undefined" && PULSEBOX_SPRITES) {
      spritesData = PULSEBOX_SPRITES;
      cardRenderer.setSpritesData(spritesData);
      logEntry("Sprites loaded from sprites.js (16x16, 4 moods, 2 frames)", "ws");
    } else {
      try {
        const resp = await fetch("sprites.json");
        spritesData = await resp.json();
        cardRenderer.setSpritesData(spritesData);
        logEntry("Sprites loaded from sprites.json", "ws");
      } catch (e) {
        logEntry(`Failed to load sprites: ${e.message}`, "error");
      }
    }

    // Initialize pure GestureRecognizer
    recognizer = new GestureRecognizer({
      onSwipe: handleSwipe,
      onTap: handleTap,
      onHoldStart: handleHoldStart,
      onHoldProgress: handleHoldProgress,
      onHoldComplete: handleHoldComplete,
      onHoldCancel: handleHoldCancel
    });

    bindCanvasTouchEvents();
    bindDevPanelEvents();

    // 1 Hz animation tick for mascot & 1-minute time clock
    setInterval(() => {
      state.animTick = (state.animTick + 1) % 2;
      updateClock();
    }, 1000);
    updateClock();

    // Start render loop
    requestAnimationFrame(renderLoop);

    // Set initial mode
    setMode("STANDALONE");
    logEntry("Simulator initialized in STANDALONE mode.", "ws");
  }

  function updateClock() {
    const d = new Date();
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    state.timeString = `${hh}:${mm}`;
  }

  function getCanvasCoords(e) {
    const rect = canvas.getBoundingClientRect();
    const scaleX = 320 / rect.width;
    const scaleY = 240 / rect.height;
    return {
      x: (e.clientX - rect.left) * scaleX,
      y: (e.clientY - rect.top) * scaleY
    };
  }

  function bindCanvasTouchEvents() {
    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      state.lastInputTime = Date.now();
      const { x, y } = getCanvasCoords(e);
      recognizer.touchStart(x, y, performance.now());
    });

    window.addEventListener("pointermove", (e) => {
      const { x, y } = getCanvasCoords(e);
      recognizer.touchMove(x, y, performance.now());
    });

    window.addEventListener("pointerup", (e) => {
      const { x, y } = getCanvasCoords(e);
      recognizer.touchEnd(x, y, performance.now());
    });

    window.addEventListener("pointercancel", (e) => {
      const { x, y } = getCanvasCoords(e);
      recognizer.touchEnd(x, y, performance.now());
    });
  }

  // Gesture Handlers
  function handleSwipe(direction, dx, duration) {
    logEntry(`[SWIPE] ${direction} (${Math.round(dx)}px in ${Math.round(duration)}ms) -> Project switched`, "gesture");
    if (direction === "LEFT") {
      nextProject();
    } else if (direction === "RIGHT") {
      prevProject();
    }
  }

  function getSlotAt(x, y, project) {
    if (y < 196) return null;
    const type = getEffectiveProject(project).type;

    if (type === "GITHUB_ONLY") {
      // Centered slot: x=[70, 250], y=[202, 234]
      if (x >= 70 && x <= 250 && y >= 202 && y <= 234) {
        return "PUSH";
      }
    } else if (type === "GITHUB_AWS") {
      // Slot 1: PUSH: x=[16, 152], y=[202, 234]
      if (x >= 16 && x <= 152 && y >= 202 && y <= 234) {
        return "PUSH";
      }
      // Slot 2: DEPLOY: x=[168, 304], y=[202, 234]
      if (x >= 168 && x <= 304 && y >= 202 && y <= 234) {
        return "DEPLOY";
      }
    }
    return null;
  }

  function getProjectActionState(projectId) {
    if (!state.projectActionStates[projectId]) {
      state.projectActionStates[projectId] = {
        action: null,
        state: "IDLE",
        remaining_ms: 0,
        error_code: null,
        action_id: null,
        armExpiresAt: null,
        armTimer: null
      };
    }
    return state.projectActionStates[projectId];
  }

  function handleTap(x, y) {
    const curProject = getCurrentProject();
    const actionState = getProjectActionState(curProject.id);

    // 1. If currently in ARMED state: tap confirms deploy!
    if (actionState.state === "ARMED") {
      logEntry(`[TAP] Deploy CONFIRMED for project '${curProject.name}'!`, "event");
      if (state.mode === "CONNECTED" && state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          protocol_version: "1.0",
          type: "ACTION_CONFIRM",
          payload: {
            token: state.token,
            action_id: actionState.action_id,
            project_id: curProject.id,
            action: "DEPLOY_AWS"
          }
        }));
      } else {
        // Standalone deploy execution
        executeStandaloneDeployConfirm(curProject.id, actionState.action_id);
      }
      return;
    }

    // 2. If currently in FAILED state: tap dismisses failure alarm!
    if (actionState.state === "FAILED") {
      logEntry(`[TAP] Failure alarm DISMISSED for project '${curProject.name}'`, "event");
      if (state.mode === "CONNECTED" && state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          protocol_version: "1.0",
          type: "ACTION_ACK",
          payload: {
            token: state.token,
            action_id: actionState.action_id,
            project_id: curProject.id
          }
        }));
      }
      actionState.state = "IDLE";
      actionState.error_code = null;
      return;
    }

    // 3. Otherwise standard slot focus or Stage 2 Tap-to-Arm on PUSH
    const effectiveProj = getEffectiveProject(curProject);
    const hitSlot = getSlotAt(x, y, curProject);
    if (hitSlot === "PUSH") {
      if (effectiveProj.type === "VIEW_ONLY") {
        actionState.state = "FAILED";
        actionState.error_code = "ERR_FORBIDDEN_PROJECT_TYPE";
        logEntry(`[REJECTED] PUSH_GITHUB not allowed for VIEW_ONLY project`, "error");
        return;
      }
      if (actionState.state === "IDLE") {
        actionState.state = "ARMED";
        actionState.action = "PUSH_GITHUB";
        actionState.action_id = "act_" + Math.random().toString(36).substr(2, 9);
        actionState.remaining_ms = 5000;
        actionState.armExpiresAt = Date.now() + 5000;
        if (actionState.armTimer) clearTimeout(actionState.armTimer);
        actionState.armTimer = setTimeout(() => {
          if (actionState.state === "ARMED" && actionState.action === "PUSH_GITHUB") {
            actionState.state = "IDLE";
            actionState.action = null;
            actionState.action_id = null;
            actionState.remaining_ms = 0;
            logEntry(`[ARM_TIMEOUT] Push 5s window expired without hold -> Auto-disarmed to IDLE`, "event");
          }
        }, 5000);
        state.focusedSlot = "PUSH";
        logEntry(`[TAP] Push ARMED for project '${curProject.name}' (5s timeout)`, "event");
        return;
      }
    }

    if (hitSlot) {
      state.focusedSlot = (state.focusedSlot === hitSlot) ? null : hitSlot;
      logEntry(`[TAP] (${Math.round(x)}, ${Math.round(y)}) -> Focused slot: ${state.focusedSlot || "NONE"}`, "gesture");
    } else {
      state.focusedSlot = null;
      logEntry(`[TAP] (${Math.round(x)}, ${Math.round(y)}) -> Cleared focus`, "gesture");
    }
  }

  function handleHoldStart(x, y) {
    const curProject = getCurrentProject();
    const hitSlot = getSlotAt(x, y, curProject);
    if (hitSlot) {
      state.holdSlot = hitSlot;
      state.focusedSlot = hitSlot;
      state.holdProgress = 0.0;
      logEntry(`[HOLD_START] Touch began on slot: ${hitSlot}`, "gesture");
    } else {
      state.holdSlot = null;
      state.holdProgress = 0.0;
    }
  }

  function handleHoldProgress(progress, elapsed, startX, startY) {
    if (state.holdSlot) {
      state.holdProgress = progress;
    }
  }

  function handleHoldComplete(startX, startY) {
    const curProject = getCurrentProject();
    const effectiveProj = getEffectiveProject(curProject);
    const completedSlot = state.holdSlot;
    state.holdSlot = null;
    state.holdProgress = 0.0;

    if (!completedSlot) return;

    const actionId = "act_" + Math.random().toString(36).substr(2, 9);

    if (completedSlot === "PUSH") {
      // Permission check: VIEW_ONLY rejected
      if (effectiveProj.type === "VIEW_ONLY") {
        logEntry(`[REJECTED] PUSH_GITHUB not allowed for VIEW_ONLY project`, "error");
        const st = getProjectActionState(curProject.id);
        st.action = "PUSH_GITHUB";
        st.state = "FAILED";
        st.error_code = "ERR_FORBIDDEN_PROJECT_TYPE";
        return;
      }

      const actionState = getProjectActionState(curProject.id);
      if (actionState.state === "ARMED" && actionState.action === "PUSH_GITHUB") {
        if (actionState.armTimer) clearTimeout(actionState.armTimer);
        const actId = actionState.action_id;
        logEntry(`[HOLD_COMPLETE] 2.0s hold on ARMED PUSH -> Triggering PUSH_GITHUB for '${curProject.name}'`, "event");
        actionState.state = "DISPATCHING";

        if (state.mode === "CONNECTED" && state.ws && state.ws.readyState === WebSocket.OPEN) {
          state.ws.send(JSON.stringify({
            protocol_version: "1.0",
            type: "ACTION_REQUEST",
            payload: {
              token: state.token,
              action_id: actId,
              project_id: curProject.id,
              action: "PUSH_GITHUB"
            }
          }));
        } else {
          executeStandalonePush(curProject.id, actId);
        }
      } else {
        logEntry(`[HOLD] Push ignored: tap to ARM first before 2s confirm hold`, "event");
      }
      return;

    } else if (completedSlot === "DEPLOY") {
      logEntry(`[HOLD_COMPLETE] 2.0s hold on DEPLOY -> Triggering DEPLOY_AWS (ARM) for '${curProject.name}'`, "event");

      // Permission check: strictly GITHUB_AWS
      if (effectiveProj.type !== "GITHUB_AWS") {
        logEntry(`[REJECTED] DEPLOY_AWS not allowed for project type ${effectiveProj.type}`, "error");
        const st = getProjectActionState(curProject.id);
        st.action = "DEPLOY_AWS";
        st.state = "FAILED";
        st.error_code = "ERR_FORBIDDEN_PROJECT_TYPE";
        return;
      }

      // Budget check
      if (effectiveProj.monthly_budget > 0 && effectiveProj.monthly_cost >= effectiveProj.monthly_budget) {
        logEntry(`[REJECTED] DEPLOY blocked by budget guard ($${effectiveProj.monthly_cost} >= $${effectiveProj.monthly_budget})`, "error");
        const st = getProjectActionState(curProject.id);
        st.action = "DEPLOY_AWS";
        st.state = "FAILED";
        st.error_code = "ERR_BUDGET_EXCEEDED";
        return;
      }

      if (state.mode === "CONNECTED" && state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.send(JSON.stringify({
          protocol_version: "1.0",
          type: "ACTION_REQUEST",
          payload: {
            token: state.token,
            action_id: actionId,
            project_id: curProject.id,
            action: "DEPLOY_AWS"
          }
        }));
      } else {
        executeStandaloneArmDeploy(curProject.id, actionId);
      }
    }
  }

  // Standalone simulation engines
  function executeStandalonePush(projectId, actionId) {
    const st = getProjectActionState(projectId);
    st.action = "PUSH_GITHUB";
    st.action_id = actionId;
    st.state = "DISPATCHING";
    logEntry(`[PUSH] Dispatching git push for '${projectId}'...`, "event");

    setTimeout(() => {
      if (st.action_id === actionId && st.state === "DISPATCHING") {
        st.state = "IN_PROGRESS";
        logEntry(`[PUSH] In progress (local git push via agent)...`, "event");

        setTimeout(() => {
          if (st.action_id === actionId && st.state === "IN_PROGRESS") {
            st.state = "SUCCESS";
            logEntry(`[PUSH] PUSH_GITHUB SUCCESS for '${projectId}'!`, "event");
            setTimeout(() => {
              if (st.action_id === actionId && st.state === "SUCCESS") {
                st.state = "IDLE";
              }
            }, 1500);
          }
        }, 1200);
      }
    }, 400);
  }

  function executeStandaloneArmDeploy(projectId, actionId) {
    const st = getProjectActionState(projectId);
    st.action = "DEPLOY_AWS";
    st.action_id = actionId;
    st.state = "ARMED";
    st.remaining_ms = 5000;
    st.armExpiresAt = Date.now() + 5000;
    logEntry(`[ARMED] Deploy ARMED for '${projectId}'! Tap within 5 seconds to confirm.`, "event");

    if (st.armTimer) clearTimeout(st.armTimer);
    st.armTimer = setTimeout(() => {
      if (st.action_id === actionId && st.state === "ARMED") {
        st.state = "IDLE";
        st.armExpiresAt = null;
        logEntry(`[ARM_EXPIRED] Deploy timed out for '${projectId}'. Reverted to IDLE.`, "event");
      }
    }, 5000);
  }

  function executeStandaloneDeployConfirm(projectId, actionId) {
    const st = getProjectActionState(projectId);
    if (st.armTimer) {
      clearTimeout(st.armTimer);
      st.armTimer = null;
    }
    st.armExpiresAt = null;
    st.state = "DISPATCHING";
    logEntry(`[DEPLOY] Dispatching AWS deployment for '${projectId}'...`, "event");

    setTimeout(() => {
      if (st.action_id === actionId && st.state === "DISPATCHING") {
        st.state = "IN_PROGRESS";
        logEntry(`[DEPLOY] Deployment in progress on AWS...`, "event");

        setTimeout(() => {
          if (st.action_id === actionId && st.state === "IN_PROGRESS") {
            st.state = "SUCCESS";
            logEntry(`[DEPLOY] DEPLOY_AWS SUCCESS for '${projectId}'!`, "event");
            setTimeout(() => {
              if (st.action_id === actionId && st.state === "SUCCESS") {
                st.state = "IDLE";
              }
            }, 1500);
          }
        }, 1500);
      }
    }, 400);
  }

  function handleHoldCancel(reason, duration) {
    if (state.holdSlot) {
      logEntry(`[HOLD_CANCEL] Hold on ${state.holdSlot} cancelled: ${reason} after ${Math.round(duration)}ms`, "gesture");
      state.holdSlot = null;
      state.holdProgress = 0.0;
    }
  }

  function nextProject() {
    state.activeProjectIndex = (state.activeProjectIndex + 1) % state.projects.length;
    state.focusedSlot = null;
    state.holdSlot = null;
    state.holdProgress = 0.0;
    syncProjectSelect();
  }

  function prevProject() {
    state.activeProjectIndex = (state.activeProjectIndex - 1 + state.projects.length) % state.projects.length;
    state.focusedSlot = null;
    state.holdSlot = null;
    state.holdProgress = 0.0;
    syncProjectSelect();
  }

  function getCurrentProject() {
    if (!state.projects || state.projects.length === 0) {
      return SAMPLE_PROJECTS[0];
    }
    const idx = Math.min(state.activeProjectIndex, state.projects.length - 1);
    return state.projects[idx] || SAMPLE_PROJECTS[0];
  }

  function getEffectiveProject(baseProject) {
    const p = { ...baseProject };
    if (state.overrides.type !== "AUTO") p.type = state.overrides.type;
    if (state.overrides.status !== "AUTO") p.status = state.overrides.status;
    if (state.overrides.mood !== "AUTO") p.mascot_mood = state.overrides.mood;
    if (state.overrides.cost !== "") p.monthly_cost = parseFloat(state.overrides.cost) || 0;
    if (state.overrides.stale) p.stale = true;
    return p;
  }

  // Main Render Loop
  function renderLoop(timestamp) {
    if (recognizer) {
      recognizer.tick(timestamp);
    }

    try {
      if (!state.isPaired && state.mode === "CONNECTED") {
        // Draw 6-digit pairing code screen
        cardRenderer.renderPairingScreen(state.pairingCode, {
          animTick: state.animTick
        });
        updateBudgetStats(renderer.textStringCount, renderer.primitiveCount);
      } else {
        const curProj = getCurrentProject();
        const effectiveProj = getEffectiveProject(curProj);

        const isOnline = (state.mode === "STANDALONE") ? !state.overrides.offline : (state.isOnline && !state.overrides.offline);

        // Update ARMED countdown if active
        const curActionState = getProjectActionState(effectiveProj.id);
        if (curActionState.state === "ARMED" && curActionState.armExpiresAt) {
          const rem = Math.max(0, curActionState.armExpiresAt - Date.now());
          curActionState.remaining_ms = rem;
        }

        const cardState = {
          pageIndex: state.activeProjectIndex,
          totalPages: state.projects.length,
          signalLevel: state.signalLevel,
          isOnline: isOnline,
          timeString: state.timeString,
          animTick: state.animTick,
          focusedSlot: state.focusedSlot,
          holdSlot: state.holdSlot,
          holdProgress: state.holdProgress,
          actionState: curActionState,
          night: state.night,
          lastInputTime: state.lastInputTime,
          now: Date.now()
        };

        const stats = cardRenderer.renderProjectCard(effectiveProj, cardState, false);
        updateBudgetStats(stats.textStringCount, stats.primitiveCount, stats.exceeded);
      }
    } catch (err) {
      // Do not crash the UI
      console.error("Render loop error:", err);
    }

    requestAnimationFrame(renderLoop);
  }

  function updateBudgetStats(texts, primitives, exceeded) {
    if (ui.budgetTexts) {
      ui.budgetTexts.textContent = `${texts} / 4`;
      ui.budgetTexts.className = `budget-val ${texts > 4 ? "fail" : ""}`;
    }
    if (ui.budgetPrimitives) {
      ui.budgetPrimitives.textContent = `${primitives} / 48`;
      ui.budgetPrimitives.className = `budget-val ${primitives > 48 ? "fail" : ""}`;
    }
  }

  function logEntry(msg, category = "normal") {
    if (!ui.logStream) return;
    const time = new Date().toLocaleTimeString().split(" ")[0];
    const div = document.createElement("div");
    div.className = `log-entry ${category}`;
    div.textContent = `[${time}] ${msg}`;
    ui.logStream.prepend(div);

    // Keep log trim
    while (ui.logStream.children.length > 50) {
      ui.logStream.removeChild(ui.logStream.lastChild);
    }
  }

  // Developer Panel & Controls Binding
  function bindDevPanelEvents() {
    ui.modeSelect.addEventListener("change", (e) => setMode(e.target.value));

    ui.projectSelect.addEventListener("change", (e) => {
      state.activeProjectIndex = parseInt(e.target.value, 10);
      state.focusedSlot = null;
    });

    ui.btnPrev.addEventListener("click", prevProject);
    ui.btnNext.addEventListener("click", nextProject);

    ui.overrideType.addEventListener("change", (e) => {
      state.overrides.type = e.target.value;
    });

    ui.overrideStatus.addEventListener("change", (e) => {
      state.overrides.status = e.target.value;
    });

    ui.overrideMood.addEventListener("change", (e) => {
      state.overrides.mood = e.target.value;
    });

    ui.overrideCost.addEventListener("input", (e) => {
      state.overrides.cost = e.target.value;
    });

    ui.toggleOffline.addEventListener("change", (e) => {
      state.overrides.offline = e.target.checked;
      logEntry(`Offline override set to: ${e.target.checked}`, "ws");
    });

    ui.toggleStale.addEventListener("change", (e) => {
      state.overrides.stale = e.target.checked;
      logEntry(`Stale override set to: ${e.target.checked}`, "ws");
    });

    ui.btnConnectWs.addEventListener("click", () => {
      if (state.mode === "CONNECTED") {
        if (state.ws) {
          state.ws.close();
        } else {
          connectWebSocket();
        }
      }
    });

    ui.btnClearToken.addEventListener("click", () => {
      localStorage.removeItem("pulsebox_device_token");
      state.token = null;
      state.isPaired = false;
      logEntry("Cleared stored device token.", "ws");
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        state.ws.close();
      }
    });

    ui.btnApprove.addEventListener("click", async () => {
      if (!state.pairingCode) return;
      try {
        logEntry(`Approving pairing code ${state.pairingCode} via http://127.0.0.1:5001/api/admin/pairing/approve...`, "ws");
        const resp = await fetch("http://127.0.0.1:5001/api/admin/pairing/approve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: state.pairingCode })
        });
        const data = await resp.json();
        if (resp.ok && data.status === "APPROVED") {
          logEntry(`Pairing approved! Token: ${data.token.slice(0, 10)}...`, "event");
          localStorage.setItem("pulsebox_device_token", data.token);
          state.token = data.token;
          state.isPaired = true;
        } else {
          logEntry(`Approval failed: ${JSON.stringify(data)}`, "error");
        }
      } catch (err) {
        logEntry(`Could not connect to admin endpoint on 127.0.0.1:5001 (${err.message}). Is backend running?`, "error");
      }
    });
  }

  function syncProjectSelect() {
    if (!ui.projectSelect) return;
    ui.projectSelect.value = state.activeProjectIndex;
  }

  function setMode(mode) {
    state.mode = mode;
    if (mode === "STANDALONE") {
      state.projects = [...SAMPLE_PROJECTS];
      state.isPaired = true;
      state.isOnline = true;
      ui.statusBadge.className = "status-badge standalone";
      ui.statusBadge.innerHTML = `<span class="dot"></span> Standalone`;
      ui.btnConnectWs.disabled = true;
      if (state.ws) {
        state.ws.close();
        state.ws = null;
      }
      populateProjectSelect();
      logEntry("Switched to STANDALONE mode with 4 sample projects.", "ws");
    } else {
      ui.btnConnectWs.disabled = false;
      state.projects = [];
      connectWebSocket();
    }
  }

  function populateProjectSelect() {
    if (!ui.projectSelect) return;
    ui.projectSelect.innerHTML = "";
    state.projects.forEach((p, idx) => {
      const opt = document.createElement("option");
      opt.value = idx;
      opt.textContent = `${idx + 1}. ${p.name} (${p.type})`;
      ui.projectSelect.appendChild(opt);
    });
    syncProjectSelect();
  }

  // WebSocket Client
  function connectWebSocket() {
    const url = (ui.wsUrlInput && ui.wsUrlInput.value) ? ui.wsUrlInput.value : state.wsUrl;
    logEntry(`Connecting to WebSocket: ${url}...`, "ws");

    try {
      state.ws = new WebSocket(url);
    } catch (err) {
      logEntry(`WebSocket creation failed: ${err.message}`, "error");
      handleWsDisconnect();
      return;
    }

    ui.btnConnectWs.textContent = "Disconnect";
    ui.btnConnectWs.className = "btn danger";

    state.ws.onopen = () => {
      state.isOnline = true;
      ui.statusBadge.className = "status-badge online";
      ui.statusBadge.innerHTML = `<span class="dot"></span> WS Connected`;
      logEntry("WebSocket connection established.", "ws");

      if (state.token) {
        logEntry(`Sending CONNECT with stored token: ${state.token.slice(0, 10)}...`, "ws");
        state.ws.send(JSON.stringify({
          protocol_version: "1.0",
          type: "CONNECT",
          payload: { token: state.token }
        }));
      }
    };

    state.ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        handleWsMessage(msg);
      } catch (err) {
        logEntry(`Invalid JSON message received: ${event.data}`, "error");
      }
    };

    state.ws.onclose = () => {
      logEntry("WebSocket disconnected.", "ws");
      handleWsDisconnect();
    };

    state.ws.onerror = (e) => {
      // Do not crash, display offline state
      logEntry("WebSocket connection error / unavailable.", "ws");
      handleWsDisconnect();
    };
  }

  function handleWsDisconnect() {
    state.isOnline = false;
    ui.statusBadge.className = "status-badge offline";
    ui.statusBadge.innerHTML = `<span class="dot"></span> Offline`;
    ui.btnConnectWs.textContent = "Connect";
    ui.btnConnectWs.className = "btn primary";
    state.ws = null;
  }

  function handleWsMessage(msg) {
    const type = msg.type;
    const payload = msg.payload || {};

    if (type === "PAIRING_REQUIRED") {
      state.pairingCode = payload.code;
      if (ui.pairingCodeDisplay) {
        ui.pairingCodeDisplay.textContent = payload.code;
      }
      if (!state.token) {
        state.isPaired = false;
        if (ui.pairingInfo) {
          ui.pairingInfo.classList.add("visible");
        }
      }
      logEntry(`[PAIRING_REQUIRED] 6-digit code: ${payload.code} (Expires in ${payload.expires_in}s)`, "event");
    } else if (type === "PAIRING_RESULT") {
      if (payload.status === "APPROVED") {
        logEntry(`[PAIRING_RESULT] Approved! Token: ${payload.token.slice(0, 10)}...`, "event");
        state.token = payload.token;
        localStorage.setItem("pulsebox_device_token", payload.token);
        state.isPaired = true;
        if (ui.pairingInfo) {
          ui.pairingInfo.classList.remove("visible");
        }
      }
    } else if (type === "PROJECT_STATE") {
      state.isPaired = true;
      if (ui.pairingInfo) {
        ui.pairingInfo.classList.remove("visible");
      }

      // Upsert project
      const existingIdx = state.projects.findIndex(p => p.id === payload.id);
      if (existingIdx >= 0) {
        state.projects[existingIdx] = payload;
      } else {
        state.projects.push(payload);
        populateProjectSelect();
      }
      logEntry(`[PROJECT_STATE] Received '${payload.name}' (${payload.type}, ${payload.status})`, "ws");
    } else if (type === "SYSTEM_STATUS") {
      logEntry(`[SYSTEM_STATUS] is_stale=${payload.is_stale}, project_count=${payload.project_count}, night=${payload.night}`, "ws");
      state.projects.forEach(p => { p.stale = payload.is_stale; });
      if (payload.night !== undefined) {
        state.night = Boolean(payload.night);
      }
    } else if (type === "ACTION_STATE") {
      const p = payload;
      const st = getProjectActionState(p.project_id);
      st.action = p.action;
      st.state = p.state;
      st.action_id = p.action_id;
      st.remaining_ms = p.remaining_ms || 0;
      st.error_code = p.error_code;
      if (st.state === "ARMED") {
        st.armExpiresAt = Date.now() + (p.remaining_ms || 5000);
      } else {
        st.armExpiresAt = null;
      }
      logEntry(`[ACTION_STATE] Project '${p.project_id}': ${p.action} -> ${p.state} ${p.error_code ? '(' + p.error_code + ')' : ''}`, "event");

      // Auto clear SUCCESS state after 1.5s
      if (p.state === "SUCCESS") {
        setTimeout(() => {
          if (st.action_id === p.action_id && st.state === "SUCCESS") {
            st.state = "IDLE";
          }
        }, 1500);
      }
    } else if (type === "ERROR") {
      logEntry(`[ERROR] ${payload.code}: ${payload.message}`, "error");
      if (payload.code === "ERR_UNAUTHORIZED") {
        localStorage.removeItem("pulsebox_device_token");
        state.token = null;
        state.isPaired = false;
      }
    }
  }

  // Expose simulator instance for automated headless testing and screenshots
  window.pulseboxSimulator = {
    state,
    getProjectActionState,
    executeStandalonePush,
    executeStandaloneArmDeploy,
    executeStandaloneDeployConfirm,
    handleHoldComplete,
    handleTap
  };

  window.addEventListener("DOMContentLoaded", init);
})();
