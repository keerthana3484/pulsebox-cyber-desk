# PulseBox Desk — Phase 3: Two-Tier Action Engine

**Status:** Done  
**Specification:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md) §3.3 & §3.5  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 3  

---

## ⚡ Overview of Phase 3 Deliverables

Phase 3 establishes the **Two-Tier Action Engine** for PulseBox Desk, enforcing strict physical gesture semantics, cloud safety boundaries, and hardware budget constraints:
1. **Tier 1 (Instant Local Gestures)**:
   - **Horizontal Swipe**: Carousel switching between projects.
   - **Single Tap**: Action slot focus, deploy confirmation (within 5s countdown), or alarm dismissal (`ACTION_ACK`).
2. **Tier 2 (Destructive Action Confirmation & Dispatch)**:
   - **Push to GitHub (`PUSH_GITHUB`)**: Initiated by a deliberate **2-second press-and-hold** with a **neon blue perimeter progress ring** (`#38bdf8`). Permitted on `GITHUB_ONLY` and `GITHUB_AWS` projects; rejected on `VIEW_ONLY`.
   - **Deploy to AWS (`DEPLOY_AWS`)**: Strict **Two-Step Confirmation Engine**:
     - **Step 1 (ARM)**: Continuous **2-second press-and-hold** ARMS the deployment with an orange perimeter progress ring (`#eab308`).
     - **Visual Feedback**: Screen shifts to high-visibility **orange/red theme** (`#7f1d1d` background, `#f97316` / `#ef4444` border) with a **shrinking pixel bar** tracking the 5-second countdown.
     - **Step 2 (CONFIRM)**: A **single tap** within the 5-second countdown confirms and executes deployment (`ACTION_CONFIRM`).
     - **Auto-Disarm**: If 5 seconds elapse without confirmation or if the device connection drops, the action auto-disarms back to `IDLE` and logs a `DISARMED` or `EXPIRED` audit record.
   - **Budget Guard**: Automatically blocks `DEPLOY_AWS` if `monthly_cost >= monthly_budget` when `BUDGET_GUARD=True`, returning machine code `ERR_BUDGET_EXCEEDED`.
   - **Permission Boundaries**: Rejects actions incompatible with project types using machine code `ERR_FORBIDDEN_PROJECT_TYPE`.
   - **Agent Online Check**: Rejects `PUSH_GITHUB` with `ERR_AGENT_OFFLINE` when laptop daemon is disconnected.
   - **Audit Trail**: Every action execution, state transition, and outcome is recorded to an append-only SQLite audit log (`ActionAuditLog`), queryable via admin endpoints (`/api/admin/audit`).

---

## 🖥️ Minimal Screen: Zero Redundant Text & Strict Budget

To preserve glanceability on the 320x240 SPI TFT display, redundant status text has been eliminated from the device screen:
- **No `"ARM 5s"` text**: The ARMED countdown is conveyed purely via a 2px horizontal pixel bar that shrinks across the button slot over the 5-second window.
- **No `"+ WAIT"` or `"x WAIT"` text**: In-progress actions display a centered 2-frame 8x8 pixel spinner sprite alternating each tick.
- **No `"BUILD_FAIL"` text**: Failed actions display a centered 8x8 error icon sprite (`x`), trigger a flashing red perimeter border, and override the mascot mood to `PANIC`.
- **Machine Code Protocol Delivery**: The device receives machine error codes (e.g. `ERR_BUDGET_EXCEEDED`, `ERR_FORBIDDEN_PROJECT_TYPE`) for state management, but never displays raw error text on screen. Full failure details (stack traces, cost comparisons) are routed strictly to the SQLite audit log and dashboard failure inspector.
- **Hardware Budget Guarantee**: Every screen state fits within the **$\le 5$ text strings** and **$\le 48$ primitives** budget:
  - Text strings: Status bar time (1), project name (1), monthly cost (1), action slot labels (0 to 2) $\le 5$ total.
  - Primitives: Baseline card uses ~25-35 primitives, well below the 48-primitive ceiling.

---

## 🖼️ Simulator Runtime Screenshots

Captured directly from the live hardware simulator in headless Chrome:

| State | Screenshot | Description |
|---|---|---|
| **Blue Hold Ring** | ![Push Hold Ring](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_push_hold_blue.png) | 2.0s hold on Git Push displaying neon blue perimeter progress ring |
| **Orange Hold Ring** | ![Deploy Hold Ring](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_deploy_hold_orange.png) | 2.0s hold on AWS Deploy displaying yellow/orange perimeter progress ring |
| **ARMED** | ![ARMED Countdown](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_armed_deploy.png) | High-visibility theme with 2px pixel bar shrinking over 5s (no "ARM 5s" text) |
| **In Progress** | ![In Progress Spinner](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_in_progress.png) | Centered 2-frame pixel spinner sprite (no "+ WAIT" text) |
| **Success** | ![Success Checkmark](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_success.png) | Green action slot with centered checkmark icon sprite (no text) |
| **Failed Alarm** | ![Failed Alarm Panic](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/screenshots/action_failed_alarm.png) | Centered error icon sprite, red alarm border, PANIC mascot (no error text) |

---

## 🧪 Phase 3 Requirement to Test Mapping

Every single Phase 3 requirement maps directly to an automated test in [test_actions.py](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/tests/test_actions.py):

| Phase 3 Requirement | Automated Test Name | Coverage & Assertion Details |
|---|---|---|
| **Permission matrix for all 3 project types and both actions** | `test_permission_matrix_push_and_deploy` | Tests 6 combinations: `VIEW_ONLY` blocks both push & deploy; `GITHUB_ONLY` allows push & blocks deploy; `GITHUB_AWS` allows push & arms deploy. |
| **Arm then confirm in time** | `test_deploy_arm_then_confirm_in_time` | Step 1 sends `ACTION_REQUEST` -> enters `ARMED`. Step 2 sends `ACTION_CONFIRM` -> transitions `DISPATCHING` -> `IN_PROGRESS` -> `SUCCESS`. |
| **Confirm after 5s rejected** | `test_deploy_confirm_after_5s_rejected` | After countdown expiration, `ACTION_CONFIRM` is rejected with `ERR_ARM_EXPIRED` or `ERR_NOT_ARMED`. |
| **Confirm without arm rejected** | `test_deploy_confirm_without_arm_rejected` | Sending `ACTION_CONFIRM` on an idle/unarmed project is rejected with `ERR_NOT_ARMED`. |
| **Duplicate action_id ignored** | `test_duplicate_action_id_ignored` | Re-submitting an already processed `action_id` returns the cached state without re-dispatching. |
| **Disconnect while ARMED disarms** | `test_disconnect_while_armed_disarms` | If client drops WebSocket while ARMED, project disarms to `IDLE`, broadcasts `IDLE`, and writes `DISARMED` to audit log. |
| **Bad or revoked token rejected** | `test_bad_or_revoked_token_rejected` | Unknown tokens and tokens revoked via `/api/admin/pairing/revoke` receive `ERR_UNAUTHORIZED`. |
| **Failure sends only code to device, full detail to audit log** | `test_failure_code_to_device_detail_to_audit_log` | Device receives machine code `ERR_BUDGET_EXCEEDED` (no stack/message); SQLite audit log stores full dictionary (`monthly_cost`, `monthly_budget`, message). |
| **Agent offline** | `test_agent_offline_rejection` | When `agent_online=False`, `PUSH_GITHUB` is rejected with `ERR_AGENT_OFFLINE`. |
| **Budget guard on and off** | `test_budget_guard_on_and_off` | `web-portal` deploy rejected when `BUDGET_GUARD=True`; permitted when `BUDGET_GUARD=False`. |
| **Reconnect resumes state** | `test_reconnect_resumes_state` | Reconnecting client during active ARMED deploy receives `ACTION_STATE` replay with remaining time. |
| **End-to-end scripted-device test** | `test_scripted_device_e2e` | Full physical lifecycle: connect -> pair PIN -> stream projects -> 2s hold deploy -> 5s tap confirm -> progress spinner -> success checkmark -> tap acknowledge -> audit verify. |
| **Injectable clock verification** | `test_action_engine_fake_clock_injection` | Validates `FakeClock` instant time manipulation with zero real sleeps. |

---

## ⏱️ Time & Injectable Clock Architecture

1. **Injectable Interface**: Defined [BaseClock](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/clock.py), [SystemClock](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/clock.py), and [FakeClock](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/clock.py) in `backend/clock.py`.
2. **ActionEngine Integration**: Accepts optional `clock: BaseClock`. Exposes `advance_clock(seconds)` and `check_timeouts()` for instant time advancement without blocking threads.
3. **Zero `time.sleep` in Tests**:
   - Live WebSocket test configuration uses `ARM_TIMEOUT_SECONDS = 0.05` on `TestConfig`.
   - Unit tests use `FakeClock` with `engine.advance_clock(5.1)` executing in 0.00s.
4. **Test Duration Benchmark**:
   - **Before Fix (29 tests)**: **14.29 seconds** (blocked by 5.0s real timer sleep).
   - **After Fix (34 tests)**: **12.03 seconds** (5 additional comprehensive integration suites, **zero real sleeps**).
