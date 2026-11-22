# PulseBox Desk — Comprehensive Acceptance Test Matrix

This document defines the official acceptance test protocol for the PulseBox Desk appliance. Every test item specifies its execution environment (Hardware-Required vs Simulator-Testable), test steps, expected pass criteria, and current verification status under the master evidence guidelines.

---

## 1. Acceptance Test Protocol Summary

| ID | Test Name | Environment Scope | Verification Status | Pass Criteria Summary |
|---|---|:---:|:---:|---|
| **AT-01** | Cold Boot Under 5 Seconds | Hardware-Required | **HARDWARE-VERIFIED** | Device boots, initializes ILI9341 & XPT2046, renders card in $< 5000$ ms |
| **AT-02** | Horizontal Project Swipe | Simulator & Hardware | **HARDWARE-VERIFIED** | Left/right swipe switches project card; updates status pip and mascot |
| **AT-03** | Tap Failure Dismissal & Status Inspection | Simulator & Hardware | **SIMULATED** | Tap on failed project card dismisses alarm, sends ACK, and updates cost view |
| **AT-04** | Arm-Then-Confirm GitHub Push | Simulator & Hardware | **SIMULATED** | Tap to arm (5s countdown bar), 2s hold confirms push, never deploys AWS |
| **AT-05** | Separate AWS Deploy Confirmation | Simulator & Hardware | **SIMULATED** | 2s hold arms deploy, tap confirms within 5s; visible ONLY on opted-in projects |
| **AT-06** | Dynamic USB-to-Wi-Fi Transport Switch | Hardware-Required | **SIMULATED** | Unplugging USB switches seamlessly to Wi-Fi transport without reboot |
| **AT-07** | Backend Restart Recovery | Simulator & Hardware | **SIMULATED** | Backend restarts; device/simulator reconnects via backoff without manual intervention |
| **AT-08** | Power Cycle Without Re-Pairing | Hardware-Required | **SIMULATED** | Token persisted in NVS; power cycle connects immediately without new 6-digit PIN |
| **AT-09** | 2-Hour Telemetry Soak & Free Heap Logging | Hardware-Required | **SIMULATED** | Runs 120 minutes continuous; free heap delta $< 5\%$; zero memory leaks |

---

## 2. Detailed Test Specifications

### AT-01: Cold Boot Under 5 Seconds
- **Scope**: Hardware-Required (ESP32-D0WD-V3 DevKit, ILI9341 320x240 SPI display).
- **Current Evidence Status**: **HARDWARE-VERIFIED** (Verified by user on physical board).
- **Execution Steps**:
  1. Power down ESP32 microcontroller completely (remove USB cable).
  2. Apply power and start stopwatch at $t = 0$.
  3. Observe display backlight activation, boot banner, and initial screen draw.
- **Pass Criteria**:
  - Display backlight initializes at nominal brightness within 300 ms.
  - First valid project card or pairing screen rendered and interactive in under 5.0 seconds.
  - Serial monitor outputs boot greeting without boot loops or Brownout resets.

---

### AT-02: Horizontal Project Carousel Swipe
- **Scope**: Simulator-Testable & Hardware-Verified.
- **Current Evidence Status**: **HARDWARE-VERIFIED** on board; **INTEGRATION-VERIFIED** in simulator.
- **Execution Steps**:
  1. Place finger or cursor on active project card and swipe horizontally $> 45$ px within 350 ms.
  2. Repeat swipe in opposite direction.
- **Pass Criteria**:
  - Horizontal swipe left advances to next project index (wraps at end).
  - Horizontal swipe right moves to previous project index.
  - Page indicator dots in status bar update active pip position immediately.
  - Display stays strictly within the 4-string, 48-primitive ceiling.

---

### AT-03: Tap Failure Dismissal & Telemetry Inspection
- **Scope**: Simulator-Testable & Hardware-Verified.
- **Current Evidence Status**: **SIMULATED** (Code complete, tested via unit suites).
- **Execution Steps**:
  1. Select or simulate a project in `FAILED` state (e.g. CI red or budget exceeded).
  2. Observe mascot in `PANIC` mood and red status slot.
  3. Tap the screen once ($< 300$ ms, $< 12$ px drift).
- **Pass Criteria**:
  - Tap emits `ACTION_ACK` message with matching `action_id`.
  - Mascot returns to project's normal mood (`HAPPY` or `CAUTIOUS`).
  - Red failure outline clears; project returns to `IDLE`.

---

### AT-04: Arm-Then-Confirm GitHub Push
- **Scope**: Simulator-Testable & Hardware-Verified.
- **Current Evidence Status**: **SIMULATED** (Unity native tests passing with injected clock).
- **Execution Steps**:
  1. Focus on a repository with push enabled (`pulsebox-test-sandbox` or `auth-srv`).
  2. Tap the Git Push slot.
  3. Observe slot transitions to `ARMED` state with orange border and shrinking 5-second countdown bar.
  4. Within 5 seconds, press and hold the push slot for 2.0 seconds.
- **Pass Criteria**:
  - Tapping arms push with unique `action_id` and starts 5000 ms timer.
  - 2-second hold while armed confirms push and sends `ACTION_REQUEST` for `PUSH_GITHUB`.
  - Remote ref `refs/heads/deploy/pulsebox` updates without touching `main`.
  - **Push NEVER triggers an AWS deploy under any circumstance.**
  - If 5 seconds elapse without 2s hold, device auto-disarms to `IDLE` and purges `action_id`.

---

### AT-05: Separate AWS Deploy Confirmation (Opted-in Projects Only)
- **Scope**: Simulator-Testable & Hardware-Verified.
- **Current Evidence Status**: **SIMULATED** (Phase 3 & Phase 8 tests passing).
- **Execution Steps**:
  1. Navigate to a project with `aws_deploy_allowed: false` (e.g., `web-portal` or `test-sandbox`).
  2. Verify Deploy slot is **NOT** rendered and cannot be interacted with.
  3. Navigate to an opted-in project (`core-api` with `aws_deploy_allowed: true`).
  4. Hold the Deploy rocket slot for 2.0 seconds to ARM.
  5. Tap the armed slot within 5 seconds to confirm.
- **Pass Criteria**:
  - Deploy slot only appears on projects explicitly configured with `aws_deploy_allowed: true`.
  - Non-opted-in projects show only the single Git push slot.
  - Deploy requires two-step confirmation (hold 2s to arm + tap to confirm).
  - Monthly budget guard blocks arming if spend $\ge$ budget.

---

### AT-06: Dynamic USB-to-Wi-Fi Transport Switch
- **Scope**: Hardware-Required.
- **Current Evidence Status**: **SIMULATED** (Arbiter tests passing in native; hardware Wi-Fi unverified).
- **Execution Steps**:
  1. Connect device to laptop via USB serial (COM3).
  2. Verify active transport icon shows USB plug in status bar.
  3. Configure Wi-Fi credentials in NVS.
  4. Unplug the USB serial cable while device is powered via external 5V.
- **Pass Criteria**:
  - Transport arbiter detects USB loss and promotes Wi-Fi WebSocket without reset.
  - Status bar updates transport icon to Wi-Fi signal indicator without flicker.
  - Outbound telemetry and heartbeat resume over Wi-Fi.

---

### AT-07: Backend Restart Recovery
- **Scope**: Simulator-Testable & Hardware-Required.
- **Current Evidence Status**: **SIMULATED** (Unit tested and simulator verified; unverified on physical hardware).
- **Execution Steps**:
  1. With device running and receiving telemetry, kill the backend (`Ctrl + C`).
  2. Device renders offline banner ("RECONNECTING TO BACKEND").
  3. Restart the backend (`python backend/app.py`).
- **Pass Criteria**:
  - Device backoff timer attempts reconnection with exponential backoff (1s, 2s, 4s, 8s capped at 30s).
  - Upon backend restart, device establishes connection within 3 seconds.
  - Re-sends stored NVS token and receives fresh `PROJECT_STATE` stream.

---

### AT-08: Power Cycle Without Re-Pairing
- **Scope**: Hardware-Required.
- **Current Evidence Status**: **SIMULATED** (Code complete with NVS persistence; unverified on physical hardware until user reports results).
- **Execution Steps**:
  1. Pair physical device once using the 6-digit PIN via the local admin dashboard.
  2. Verify token is saved in ESP32 NVS storage.
  3. Unplug power completely, wait 10 seconds, and reconnect.
- **Pass Criteria**:
  - Device reads stored token from NVS namespace `pulsebox`.
  - Reconnects directly in `MODE_CONNECTED` without showing pairing PIN screen.
  - Token persists indefinitely across power cuts until explicitly cleared.

---

### AT-09: 2-Hour Telemetry Soak & Free Heap Logging
- **Scope**: Hardware-Required.
- **Current Evidence Status**: **SIMULATED** (Code complete with 60s telemetry hook).
- **Execution Steps**:
  1. Connect device over USB Serial and run continuous telemetry stream for 120 minutes.
  2. Monitor `# [Telemetry] Free heap: X bytes` emitted every 60 seconds over Serial.
- **Pass Criteria**:
  - Microcontroller runs continuously for $\ge 120$ minutes without crash or reset.
  - Free heap remains stable (delta between minute 5 and minute 120 is $< 5\%$).
  - No memory fragmentation or memory leaks from JSON deserialization or string buffers.

