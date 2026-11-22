# PulseBox Protocol & Message Specification
**Document Version:** 3.0.0 (Phase 1 Specification)  
**Standard Envelope:** `{ "protocol_version": "1.0", "type": "<TYPE>", "payload": { ... } }`  
**Transport:** Plain WebSocket (`flask-sock`) on `/ws/device` (:5000, LAN accessible) & REST HTTP on `127.0.0.1:5001` (Admin/Localhost only)  
**Input Mode:** Touchscreen-only with exactly three gestures: **swipe**, **tap**, **press-and-hold (2s)**. Zero rotary encoders, zero physical buttons, zero audio buzzers.  

---

## 1. Protocol Architecture & Envelope Design

All communication adheres to a uniform JSON envelope:

```json
{
  "protocol_version": "1.0",
  "type": "MESSAGE_TYPE",
  "payload": {}
}
```

### Core Design Rules
1. **Compact Payloads**: Payloads fit within an ESP32 static 4 KB JSON buffer allocation (`StaticJsonDocument<4096>`).
2. **One Project Per Message**: Project telemetry is streamed as individual `PROJECT_STATE` messages (< 500 bytes each).
3. **Hashed Token Security**: Device tokens are stored as SHA-256 hashes. The raw token is returned only once at issue time. Every subsequent device message must carry the token. Missing, invalid, or revoked tokens receive `ERR_UNAUTHORIZED`.
4. **Rate Limiting & Lockout**: 5 failed pairing attempts or invalid token presentations trigger a 60-second temporary lockout (`ERR_RATE_LIMITED`).
5. **Port & Source IP Isolation**: Admin endpoints (`/api/admin/*`) run on a dedicated admin port (`5001`) published strictly to `127.0.0.1:5001`.

---

## 2. Touch Gesture Commands (Device -> Backend)

| Gesture | Message Payload | Action & Visual State |
|---|---|---|
| **Swipe Left** | `{"action": "SWIPE_NEXT"}` | Advances to next tracked project card |
| **Swipe Right**| `{"action": "SWIPE_PREV"}` | Returns to previous project card |
| **Tap** | `{"action": "TAP", "project_id": "core-api"}` | Focuses an action slot, confirms an ARMED deploy within 5s, or dismisses a failure alarm. Otherwise does nothing (no popups, no detail cards, ever). |
| **Press-and-Hold (2s)** | `{"action": "PRESS_HOLD_PUSH", "project_id": "core-api"}` | Triggers GitHub Push (Blue theme, 2-second hold). Permitted for `GITHUB_ONLY` & `GITHUB_AWS`. |
| **Press-and-Hold (2s)** | `{"action": "PRESS_HOLD_ARM_DEPLOY", "project_id": "core-api"}` | **ARMS AWS Deploy** (Orange/red theme, 5s countdown). Strictly `GITHUB_AWS` only. |
| **Second Tap within 5s**| `{"action": "CONFIRM_DEPLOY", "project_id": "core-api"}` | **Confirms & Executes AWS Deploy**. |
| **Timeout (No tap in 5s)**| `{"action": "DISARM_DEPLOY", "project_id": "core-api"}` | Auto-disarms and reverts to idle state. |

---

## 3. Message Catalog & JSON Schemas

### 3.1 Device Pairing Handshake

#### A. `PAIRING_REQUIRED` (Backend -> Device)
Sent immediately when an unpaired device connects to `/ws/device`.
```json
{
  "protocol_version": "1.0",
  "type": "PAIRING_REQUIRED",
  "payload": {
    "code": "849201",
    "expires_in": 300,
    "message": "Enter this 6-digit code on the local dashboard to pair device"
  }
}
```

#### B. Dashboard Approval Request (`POST /api/admin/pairing/approve` — HTTP 127.0.0.1:5001 Only)
```json
// Request Body:
{
  "code": "849201"
}

// HTTP 200 Response (Raw token shown only once):
{
  "status": "APPROVED",
  "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5",
  "connection_id": "4b9e2f11a8c0490b8f1d77a82c401e52"
}
```

#### C. `PAIRING_RESULT` (Backend -> Device)
```json
{
  "protocol_version": "1.0",
  "type": "PAIRING_RESULT",
  "payload": {
    "status": "APPROVED",
    "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5",
    "message": "Device pairing approved by dashboard"
  }
}
```

#### D. `CONNECT` (Device -> Backend)
```json
{
  "protocol_version": "1.0",
  "type": "CONNECT",
  "payload": {
    "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5"
  }
}
```

#### E. Token Revocation (`POST /api/admin/pairing/revoke` — HTTP 127.0.0.1:5001 Only)
```json
// Request Body:
{
  "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5"
}

// HTTP 200 Response:
{
  "status": "REVOKED",
  "token_revoked": "pb_dev_9..."
}
```

---

### 3.2 Device State Telemetry (One Project Per Message)

#### `PROJECT_STATE` (Backend -> Device)
Dispatched individually for each project (< 500 bytes). Broadcast only when device-facing fields change.
```json
{
  "protocol_version": "1.0",
  "type": "PROJECT_STATE",
  "payload": {
    "id": "core-api",
    "name": "Core API",
    "type": "GITHUB_AWS",
    "status": "GREEN",
    "mascot_mood": "HAPPY",
    "monthly_cost": 78.40,
    "monthly_budget": 120.00,
    "streak": 14,
    "deploy_history": ["success", "success", "success", "success", "success"],
    "has_uncommitted": false,
    "budget_state": "OK",
    "alert": "NONE",
    "tree_stage": "GROWN",
    "cost_stale": false
  }
}
```

#### Field Constraints & Phase 7/8 Additions:
- `name`: Max 14 characters.
- `monthly_cost` *(Phase 8)*: `float | null`. Nullable. When `null` (e.g. initial setup, tag missing, or uninitialized cost data), the device draws a minimal grey dash glyph (`"--"`) in place of the number (consuming String 4), never displaying `$0.00` as if it were real free usage.
- `cost_stale` *(Phase 8)*: `bool`. When `true`, indicates cost was served from an expired/offline cache or error fallback. The device draws a small $2\times 2$ pixel stale dot next to the cost without exceeding primitive ceilings.
- `deploy_history`: Exactly 5 strings (`"success"`, `"failure"`, or `"no_data"`), ordered chronologically from oldest (index 0) to newest (index 4). In the display renderer, `"success"` renders as green, `"failure"` as red, and `"no_data"` as neutral grey.
- `budget_state` *(Phase 7)*: `"OK"` | `"WARN"` | `"OVER"`. Derived from `monthly_cost` vs `monthly_budget`:
  - `"OK"`: `< 80%` of budget, or when monthly_budget is zero/missing (no piggy sprite drawn).
  - `"WARN"`: `80% - 100%` of budget (renders cracked piggy sprite).
  - `"OVER"`: `> 100%` of budget (renders broken piggy sprite and cost number turns red).
- `alert` *(Phase 7)*: `"NONE"` | `"SPIKE"` | `"ZOMBIE"`. ONE status bar alert pip:
  - `"NONE"`: No active alert pip drawn.
  - `"SPIKE"`: Cost spike detected (amber pip). Triggered when today's cost is >25% above the 7-day average AND absolute increase is >= $2 (configurable via env).
  - `"ZOMBIE"`: Forgotten resource detected (red-orange pip). Triggered when inactive for >=14 days AND monthly_cost > $10 (configurable via env).
  - *Precedence*: If both conditions apply, `"ZOMBIE"` takes precedence (more severe).
- `tree_stage` *(Phase 7)*: `"SAPLING"` | `"GROWN"` | `"WILTED"`. Small tree sprite beside mascot:
  - `"GROWN"`: Successful deploy happened within the last 7 days (deploy age <= 7d).
  - `"SAPLING"`: Successful deploy happened between 8 and 21 days ago (8d <= deploy age <= 21d).
  - `"WILTED"`: Deploy age > 21 days or never deployed.
- *Strict constraint: Zero latency or status_reason strings permitted.*

---

### 3.3 Two-Tier Action Engine (Phase 3 Specification)

The backend is the single source of truth for all action execution. Every action request carries a unique `action_id` (idempotency key) and the device `token`. Duplicate `action_id`s are safely ignored.

#### Action States:
- `IDLE`: Action slot is resting and available.
- `ARMED`: 5-second countdown active awaiting confirmation (strictly `DEPLOY_AWS`).
- `DISPATCHING`: Initial dispatch to mock executor/agent.
- `IN_PROGRESS`: Execution ongoing (device renders 2-frame pixel spinner).
- `SUCCESS`: Execution completed successfully (device renders green pixel checkmark ~1.5s).
- `FAILED`: Execution failed (device renders flashing red border and PANIC mascot; dismisses via `ACTION_ACK`).

---

#### A. Action Request (`ACTION_REQUEST` — Device -> Backend)
Dispatched when the user completes a 2-second hold on an action slot.
```json
{
  "protocol_version": "1.0",
  "type": "ACTION_REQUEST",
  "payload": {
    "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "project_id": "core-api",
    "action": "PUSH_GITHUB"
  }
}
```
*For `PUSH_GITHUB`*: Transitions to `DISPATCHING` -> `IN_PROGRESS` -> `SUCCESS`/`FAILED`.  
*For `DEPLOY_AWS`*: Transitions to `ARMED` with a 5000ms countdown timer.

---

#### B. Action State Broadcast (`ACTION_STATE` — Backend -> Device)
Dispatched by the backend on every state transition, and replayed on reconnect.
```json
// Example 1: ARMED State (AWS Deploy countdown)
{
  "protocol_version": "1.0",
  "type": "ACTION_STATE",
  "payload": {
    "project_id": "core-api",
    "action": "DEPLOY_AWS",
    "state": "ARMED",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "remaining_ms": 4850,
    "error_code": null
  }
}

// Example 2: IN_PROGRESS State (Pixel spinner)
{
  "protocol_version": "1.0",
  "type": "ACTION_STATE",
  "payload": {
    "project_id": "core-api",
    "action": "DEPLOY_AWS",
    "state": "IN_PROGRESS",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "remaining_ms": 0,
    "error_code": null
  }
}

// Example 3: FAILED State (Only error code, NEVER text details)
{
  "protocol_version": "1.0",
  "type": "ACTION_STATE",
  "payload": {
    "project_id": "core-api",
    "action": "PUSH_GITHUB",
    "state": "FAILED",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "remaining_ms": 0,
    "error_code": "ERR_BUILD_FAILED"
  }
}
```

---

#### C. Confirming Armed Deployment (`ACTION_CONFIRM` — Device -> Backend)
Dispatched when the user taps the flashing AWS slot while in `ARMED` state.
```json
{
  "protocol_version": "1.0",
  "type": "ACTION_CONFIRM",
  "payload": {
    "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "project_id": "core-api",
    "action": "DEPLOY_AWS"
  }
}
```
*Rejections:*
- Received without `ARMED` state: returns `ERR_NOT_ARMED`.
- Received after 5s expiration: returns `ERR_ARM_EXPIRED`.
- Received for different project/device: rejected.

---

#### D. Failure Acknowledgment (`ACTION_ACK` — Device -> Backend)
Dispatched when the user taps to dismiss a flashing `FAILED` alarm on the slot. Returns the project action state to `IDLE`.
```json
{
  "protocol_version": "1.0",
  "type": "ACTION_ACK",
  "payload": {
    "token": "pb_dev_9sK8f2L1mNxQ4vWp7RtYzU0bDeGa3Hc5",
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "project_id": "core-api"
  }
}
```

---

#### E. Action Error Codes (Machine Codes Only)
The device display receives **only** standardized uppercase machine error codes:
- `ERR_FORBIDDEN_PROJECT_TYPE`: e.g. Attempting `DEPLOY_AWS` on `VIEW_ONLY` or `GITHUB_ONLY`.
- `ERR_AGENT_OFFLINE`: Attempting `PUSH_GITHUB` while laptop agent is offline.
- `ERR_BUDGET_EXCEEDED`: Attempting `DEPLOY_AWS` when `monthly_cost >= monthly_budget` with `BUDGET_GUARD=True`.
- `ERR_NOT_ARMED`: `ACTION_CONFIRM` received when slot is not currently armed.
- `ERR_ARM_EXPIRED`: `ACTION_CONFIRM` received after 5-second window expired.
- `ERR_ACTION_IN_PROGRESS`: Action already executing on the project.
- `ERR_BUILD_FAILED`: Mock execution pipeline failure.

---

### 3.4 Heartbeat & System Status

#### `HEARTBEAT` & `HEARTBEAT_ACK`
```json
// Device -> Backend:
{
  "protocol_version": "1.0",
  "type": "HEARTBEAT",
  "payload": { "token": "pb_dev_..." }
}

// Backend -> Device:
{
  "protocol_version": "1.0",
  "type": "HEARTBEAT_ACK",
  "payload": { "timestamp": 1730419200, "status": "OK" }
}
```

#### `SYSTEM_STATUS`
Includes `agent_online` flag indicating laptop agent daemon connection, and `night` boolean computed for Asia/Kolkata timezone (22:00 to 06:00).
```json
{
  "protocol_version": "1.0",
  "type": "SYSTEM_STATUS",
  "payload": {
    "is_stale": false,
    "backend_unreachable": false,
    "agent_online": true,
    "night": false,
    "server_time": 1730419200,
    "project_count": 4
  }
}
```

---

### 3.5 Localhost Admin Audit Endpoints (HTTP 127.0.0.1:5001)

#### `GET /api/admin/audit`
Returns the append-only SQLite action audit log:
```json
[
  {
    "id": 1,
    "timestamp": 1730419200.125,
    "action_id": "act_7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b",
    "project": "core-api",
    "action": "DEPLOY_AWS",
    "state_transitions": ["ARMED", "DISPATCHING", "IN_PROGRESS", "FAILED"],
    "result": "FAILED",
    "error_detail": {
      "step_name": "terraform_apply",
      "message": "Resource creation timed out on AWS",
      "mock_stack_trace": "Traceback (mock):\n  File 'deploy.py', line 42, in apply\nDeploymentError: timeout"
    },
    "device_token_id_prefix": "pb_dev_9..."
  }
]
```

#### `GET /api/admin/audit/<action_id>`
Returns full audit inspection for a specific action ID.

---

### 3.5 Error Messages (`ERROR`)

```json
// Bad / revoked token:
{
  "protocol_version": "1.0",
  "type": "ERROR",
  "payload": {
    "code": "ERR_UNAUTHORIZED",
    "message": "Missing, wrong or revoked device token"
  }
}

// Rate limited / locked out:
{
  "protocol_version": "1.0",
  "type": "ERROR",
  "payload": {
    "code": "ERR_RATE_LIMITED",
    "message": "Too many failed attempts. Temporarily locked out for 60s."
  }
}
```

---

### 3.6 Phase 5 Laptop Agent Channel (`/ws/agent`)

The Laptop Agent opens zero listening ports on the host and connects outbound to `/ws/agent`. In local development, `/ws/agent` is hosted on `ADMIN_PORT` (`5001`, bound strictly to `127.0.0.1` loopback only, rejecting non-loopback connections). In cloud mode, it connects over encrypted TLS (`wss://<domain>/ws/agent` on port 443). Every message carries `AGENT_TOKEN` in constant time verification.

#### A. `AGENT_HELLO` (Agent -> Backend)
Sent immediately upon outbound WebSocket connection:
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_HELLO",
  "payload": {
    "token": "<agent_token>",
    "agent_id": "laptop-agent",
    "version": "1.0.0"
  }
}
```

#### B. `AGENT_HEARTBEAT` (Agent -> Backend)
Emitted every 10 seconds to maintain online liveness:
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_HEARTBEAT",
  "payload": {
    "token": "<agent_token>",
    "timestamp": 1730419200.125
  }
}
```

#### C. `AGENT_STATUS` (Agent -> Backend)
Emitted whenever a whitelisted repository's uncommitted status changes:
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_STATUS",
  "payload": {
    "token": "<agent_token>",
    "project_id": "core-api",
    "has_uncommitted": true,
    "branch": "main"
  }
}
```
> *Security/UX Note: Branch name is captured strictly for audit records and is NOT transmitted to the peripheral device screen.*

#### D. `AGENT_PRESENCE` (Agent -> Backend)
Emitted only upon user active/idle transitions (Windows `GetLastInputInfo`):
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_PRESENCE",
  "payload": {
    "token": "<agent_token>",
    "state": "idle",
    "idle_seconds": 320
  }
}
```
> *Note: When idle >= `IDLE_THRESHOLD_SECONDS` (default 300s), backend sets mascot mood `SLEEPING` on all projects until activity resumes, without altering project status colors.*

#### E. `AGENT_COMMAND` (Backend -> Agent)
Inverted command channel dispatching push requests down to agent:
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_COMMAND",
  "payload": {
    "action_id": "act_push_7a1b3c",
    "project_id": "core-api",
    "command": "push"
  }
}
```

#### F. `AGENT_RESULT` (Agent -> Backend)
Returns local git push execution outcome back up to backend:
```json
{
  "protocol_version": "1.0",
  "type": "AGENT_RESULT",
  "payload": {
    "token": "<agent_token>",
    "action_id": "act_push_7a1b3c",
    "ok": true,
    "error_code": null,
    "commit_sha": "a1b2c3d4e5f67890123456789abcdef012345678",
    "detail": "Pushed HEAD to deploy/pulsebox without working tree changes."
  }
}
```
> *Audit Note: Full diagnostic detail is stored strictly in the SQLite action audit log; only the short machine error code is transmitted to the peripheral device.*


---

## 4. Phase 7 Strict 320x240 Display Layout Rules

### Strict Text Constraints
- **Text strings per card, maximum 4**:
  1. `HH:MM` time in the status bar (top left).
  2. `Project name` (centered, max 14 characters).
  3. `Streak number` (integer beside flame sprite).
  4. `Cost` (only drawn if `monthly_cost > 0`).
  - **No other text strings anywhere on screen** (no "PUSH", no "DEPLOY", no last deployed branch/commit text, no budget total labels). Everything else is sprites and pixels.

### Action Slots (Bottom 44px)
- **Icon-only**:
  - `Push`: Blue git-branch icon sprite (`ICON_BRANCH`).
  - `Deploy`: Orange rocket icon sprite (`ICON_ROCKET`).
  - `VIEW_ONLY`: Lock icon sprite only (`ICON_LOCK`).
  - No AWS slot is ever drawn for `GITHUB_ONLY` or `VIEW_ONLY`.

### Main Area Contents
- **Mascot**: 16x16 sprite scaled 4x (64x64) centered at y=26.
- **Tree sprite**: Small 8x8 sprite placed beside the mascot:
  - `TREE_GROWN` (deploy <= 7d)
  - `TREE_SAPLING` (deploy 8-21d)
  - `TREE_WILTED` (>21d or never)
- **Project name**: Scaled 2x, centered at y=96.
- **Flame sprite & Streak**:
  - `FLAME_LIT` when streak > 0; `FLAME_UNLIT` when streak is 0.
  - Streak number drawn immediately beside flame.
- **Piggy sprite & Cost**:
  - Only drawn if project has cost > 0.
  - If budget is zero or missing: `budget_state` is `OK` and **no piggy sprite is shown**.
  - `PIGGY_NORMAL`: cost < 80% of budget.
  - `PIGGY_CRACKED`: cost 80%–100% of budget.
  - `PIGGY_BROKEN`: cost > 100% of budget, and **cost number turns red**.
- **Deploy history strip**:
  - 5 dots positioned above action bar (success green, failure red, no_data grey).

### Status Bar Alert Pip
- **ONE alert pip**: Shown only when active (`alert !== "NONE"`).
  - Cost spike: `ALERT_SPIKE` (amber diamond).
  - Forgotten resource: `ALERT_ZOMBIE` (red-orange icon).
  - Precedence: `ZOMBIE` > `SPIKE` (more severe).

### Night Mode & Hardware Budget
- **Night mode**: Swaps to a fixed 8-color darker palette (zero alpha, zero blur). Mascot sleeps when idle.
- **Hardware Budget**: Primitives ceiling <= 48 primitives. Fully passing across all states.
