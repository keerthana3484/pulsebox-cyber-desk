# PulseBox Desk — Real-World Verification Audit Log

This document records all verified hardware, live API, and real-world execution results for the PulseBox Desk appliance. Entries are added chronologically with the date, exact command executed, sanitized output, and evidence level status.

---

## Verification Evidence Level Guidelines

- **SIMULATED**: Tested exclusively with mocks, fixtures, or in-memory unit tests.
- **INTEGRATION-VERIFIED**: Validated against live external APIs (e.g., real GitHub API or live AWS) with timestamp, repo/account scope, and sanitized output recorded.
- **HARDWARE-VERIFIED**: Validated running on the physical ESP32 microcontroller with real display/touch hardware.
- **NOT VERIFIED**: Code complete, awaiting live physical or external execution.

---

## Stage 0 & Hardware Baseline Confirmations

### Entry 0.1: Display & Touch Hardware Bringup
- **Date**: 2026-11-13
- **Hardware Component**: ESP32 DevKit, 320x240 ILI9341 SPI Display, XPT2046 Resistive Touch
- **Status**: **HARDWARE-VERIFIED** (Confirmed by user on physical board)
- **Verified Capabilities**:
  - ILI9341 display initialization, color palette rendering, and partial screen updates.
  - XPT2046 touch SPI communication, coordinate calibration, tap/swipe gestures.

### Entry 0.2: USB Serial Transport & Live Protocol Exchange
- **Status**: **SIMULATED** (Code complete, unit tested in software; unverified on physical hardware until user reports results)
- **Scope**: Bi-directional JSON framing over USB serial (COM3), device handshake, pairing approval, and live state stream.

---

## Stage 1: Real GitHub & Agent Push Verification Log

### Entry 1.1: Live GitHub Read-Only API & Asia/Kolkata Streak
- **Date**: 2026-11-18
- **Command**: `$env:USE_MOCKS="false"; python scripts/verify_github_live.py`
- **Scope**: Repository `keerthana3484/pulsebox-cyber-desk`, Author `keerthana3484`, Timezone `Asia/Kolkata`
- **Status**: **INTEGRATION-VERIFIED** (Confirmed by user on 2026-11-18)
- **Observed Results**:
  - Live GitHub API authenticated with fine-grained personal access token (token masked).
  - Fetched 10 recent workflow runs: Slot 1-4 `success`, Slot 5 `failure` -> Status `RED`, Mood `PANIC`.
  - Fetched 13 commits on branch `main`. Mapped to IST calendar dates.
  - Calculated Streak: `0` days (last commit was 2026-10-20; no commits in last 14 days).
  - Author identity verified: `keerthana3484` matched author login, committer login, and commit author name.
  - Zero secrets or token values leaked in logs or output.

### Entry 1.2: Agent Whitelisted Git Push & Dry-Run Mode
- **Date**: Pending User Execution
- **Command**: `python agent/agent.py --dry-run`
- **Proposed Evidence Level**: `INTEGRATION-VERIFIED` (pending user paste of real output)
- **Verification Criteria**:
  - Agent starts in `--dry-run` mode with whitelisted project configurations.
  - Pre-push check refuses non-whitelisted repos before executing git commands.
  - Push command tests remote connectivity and fast-forward status without modifying remote refs.
  - Zero working tree changes or uncommitted file modifications.

---

## Stage 2: Physical Device Push & Arm-Then-Confirm Action Engine

### Entry 2.1: Physical ESP32 Touch Arm-Then-Confirm Push to Throwaway Sandbox Repo
- **Date**: Pending User Execution
- **Hardware Component**: ESP32 DevKit on COM3, 320x240 ILI9341 display, XPT2046 touch
- **Transport**: USB Serial Bridge (COM3, 115200 baud)
- **Sandbox Repository**: `keerthana3484/pulsebox-test-sandbox` (local path: `C:\Users\ASUS\Desktop\pulsebox-test-sandbox`)
- **Push Refspec**: `refs/heads/deploy/pulsebox` (main branch untouched)
- **Proposed Evidence Level**: **HARDWARE-VERIFIED** (Pending user physical execution and log verification)
- **Verification Checklist**:
  - [ ] Tap Push slot on device -> ARMED state (shrinking countdown bar, 5000ms window).
  - [ ] Hold Push slot for 2s while ARMED -> Dispatches PUSH_GITHUB to backend.
  - [ ] Backend routes ACTION_REQUEST to laptop agent over WebSocket (`ws://127.0.0.1:5001/ws/agent`).
  - [ ] Laptop agent pushes using local Git credentials (GITHUB_READ_TOKEN strictly unused).
  - [ ] Commit appears on GitHub branch `refs/heads/deploy/pulsebox` on `pulsebox-test-sandbox`.
  - [ ] 5s Timeout Test: Tap to arm, wait 6s without hold -> auto-disarms to IDLE, action_id cleared.
  - [ ] Disconnect Isolation Test: Arm push, unplug USB -> immediately returns to IDLE, action_id purged (no stale confirm).
  - [ ] Zero AWS deploy triggered: Push action strictly mapped to `PUSH_GITHUB`, never `DEPLOY_AWS`.

### Entry 2.2: Backend + Agent + Real Git Push to Sandbox via Scripted Device Client
- **Date**: 2026-11-20
- **Status**: **INTEGRATION-VERIFIED**
- **Hardware / UI Status**: The simulator UI and physical touchscreen remain **SIMULATED** (pending user testing on physical ESP32 board and browser UI).
- **Scope**:
  - Target Repository: `keerthana3484/pulsebox-test-sandbox`
  - Local Path: `C:\Users\ASUS\Desktop\pulsebox-test-sandbox`
  - Push Target: `refs/heads/deploy/pulsebox` (`refs/heads/main` strictly untouched)
  - Backend Mode: `USE_MOCKS=true`, `SERIAL_ENABLED=false`
  - Agent Mode: Outbound connection to `ws://127.0.0.1:5001/ws/agent`, whitelisting only `pulsebox-test-sandbox`
  - Device Protocol Client: `scripts/protocol_push_test.py`
- **Observed Results**:
  - Mock device client connected to `ws://127.0.0.1:5000/ws/device` and received `PAIRING_REQUIRED`.
  - Admin login (`http://127.0.0.1:5001/api/admin/login`) and pairing approval (`/api/admin/pairing/approve`) completed using `.env` credentials with zero secrets logged.
  - Agent connected outbound to `/ws/agent` and authenticated via `AGENT_HELLO`.
  - **Positive Test (Real Push)**: `ACTION_REQUEST` with `action="PUSH_GITHUB"` on `pulsebox-test-sandbox` transitioned through `DISPATCHING` -> `IN_PROGRESS` -> `SUCCESS`.
  - Laptop agent executed real Git push of commit `6d610cb` to `refs/heads/deploy/pulsebox` on `origin` (`keerthana3484/pulsebox-test-sandbox`).
  - Remote verification confirmed: `git ls-remote origin refs/heads/deploy/pulsebox` returned `6d610cb2c50f7af07556b6df0f25273092d38fb4 refs/heads/deploy/pulsebox`. `refs/heads/main` remained unchanged at `ba41b565...`.
  - **Negative Test 1 (Arm Timeout Expiration)**: `ACTION_REQUEST` for `core-api` with `DEPLOY_AWS` armed the action (5000ms countdown). After waiting 5.2s, `ACTION_CONFIRM` was sent and correctly rejected with `state="FAILED"` and machine code `ERR_ARM_EXPIRED`.
  - **Negative Test 2 (Unwhitelisted Project Refusal)**: `ACTION_REQUEST` for `auth-srv` with `PUSH_GITHUB` was dispatched and refused by the agent with `state="FAILED"` and machine code `ERR_NOT_WHITELISTED`.
  - No secrets, tokens, or passwords logged or leaked.

### Entry 2.3: Voxel Desk Pet Aesthetic Overhaul & Display Renderer
- **Date**: 2026-11-20
- **Status**: **SIMULATED** (Firmware compiled cleanly via PlatformIO `esp32dev` environment; 29 PlatformIO native tests and 34 Node.js simulator tests pass; verified in software simulation and pending visual confirmation on the physical ILI9341 display board)
- **Scope**:
  - Voxel / Minecraft-inspired dev's desk pet aesthetic across all 11 screens (pairing, healthy/failing/over-budget/stale-cost projects, armed, in-progress, success, failed, offline, Wi-Fi setup).
  - Strict 8-color RGB565-safe palette table (`0x0882`, `0x1926`, `0x262B`, `0x3DFF`, `0xF4E1`, `0xEA28`, `0xFFDF`, `0x63B1`).
  - Strict display constraints: max 4 text strings per screen, <= 48 primitives ceiling.
  - Cheap ESP32 motion: 1-pixel idle bob on odd animTick, 12px status bar voxel heartbeat line (`--/\_--`), animated mascot expressions.
  - Zero full-frame 153 KB framebuffers (direct partial rect and sprite redraw, partial redraw latency estimated at < 1.5 ms until measured; worst-case primitives estimated at <= 44 until hardware measured).




