# PulseBox Desk 📟⚡ — Master Engineering Roadmap
**Project:** Ambient IoT Desktop Appliance for Real-Time Developer Signals  
**Target Hardware:** ESP32 (ESP32-D0WD-V3, 320x240 ILI9341 SPI TFT + XPT2046 Resistive Touch) + Host Agent & Backend  
**Document Version:** 4.0.0  
**Status:** Approved Master Roadmap Specification  

---

## 🧭 Executive Overview & Core Guardrails

PulseBox Desk provides glanceable engineering telemetry on a dedicated peripheral display. The physical hardware is **touchscreen-only** with exactly three gestures (swipe, tap, press-and-hold), zero physical buttons, zero rotary encoders, and zero audio buzzers.

### 🛡️ Architectural Principles
1. **Touchscreen Gestures Only**:
   - **Swipe**: Horizontal navigation between projects and screen views.
   - **Tap**: Focus an action slot, confirm an ARMED deploy (within 5s), or dismiss a failure alarm. Otherwise does nothing (no popups, no detail cards, ever).
   - **Press-and-Hold (2s)**: 2-second hold to push to GitHub (blue theme) or 2-second hold to ARM an AWS deployment (orange/red theme with 5-second countdown).
2. **Dual Network Isolation & Source-Address Enforcement**:
   - Device WebSocket (`/ws/device`) runs on `PORT` (`5000`), exposed to the LAN (`0.0.0.0`) for ESP32 WiFi connectivity.
   - Dashboard & admin routes run on a separate `ADMIN_PORT` (`5001`), published strictly to `127.0.0.1:5001` in Docker.
   - Middleware enforces source-address checks: natively requires `127.0.0.1` / `::1`; inside Docker accepts strictly the Docker gateway address of the published admin port (configurable via `DOCKER_GATEWAY_IP`, defaulting to `172.17.0.1`), rejecting all other external traffic with `403 Forbidden`.
3. **Token Hashing & Rate Limiting**:
   - Device tokens are stored strictly as **SHA-256 hashes**, never raw. The raw token is returned only once at issue time.
   - Failed pairing attempts and bad token presentations are rate-limited, triggering a temporary lockout after 5 consecutive failures.
4. **Outbound-Only Laptop Agent with Inverted Command Channel**:
   - Laptop agent opens an outbound WebSocket to the backend (`/ws/agent`) with **no listening ports**.
   - Carries telemetry upstream and backend commands downstream (e.g. `"push project X"`).
   - Agent executes git push using the developer's **existing local git login**; backend deploy token is never shared with the agent.
5. **Display & Partial Redraw Architecture**:
   - Status bar: Signal bars (4-tier glyphs) and optional `HH:MM` only. **No seconds, no dBm numbers, no battery icon**.
   - Max **5 text strings** per project card.
   - Partial redraws only (dirty-rectangle tracking and sprite blitting); no full-frame redraw assumptions.
   - JSON feeds stream **one project per message** or fit a **4 KB static buffer** (`StaticJsonDocument<4096>`).

---

## 🗺️ Master Phase Sequence (Phases 1–10)

| Phase | Milestone Name | Status | Primary Focus | Key Deliverables & Boundaries |
|---|---|---|---|---|
| **Phase 1** | **Protocol, Auth/Pairing, Mocks & Containerized Backend** | **Done (tested with mocks or fixtures)** | Core schemas, 6-digit pairing PIN, SHA-256 hashed tokens, rate limiter, `USE_MOCKS`, separate admin port + Docker gateway check, Dockerfile & compose | Device: `:5000` (LAN); Admin: `127.0.0.1:5001` |
| **Phase 2** | **320x240 Touch Hardware Simulator** | **Done (tested with mocks or fixtures)** | Browser stand-in, touch gesture engine (swipe, tap, 2s hold), signal bars, HH:MM, dirty-rect canvas blitting | Touch gestures, pairing PIN display |
| **Phase 3** | **Two-Tier Action Engine** | **Done (tested with mocks or fixtures)** | Tier 1 (instant local UI gestures) vs Tier 2 (push to GitHub with 2s hold; deploy to AWS with 2s hold arm + 5s tap confirm) | Blue push theme; Orange/red arm countdown |
| **Phase 4** | **Real Read-Only GitHub Status** | **Done (tested with mocks or fixtures)** | PR review radar, neutral `no_ci` status badge, author-filtered streak in `Asia/Kolkata` time (tested against recorded fixtures; real live GitHub API access was not tested) | Scoped Read-Only Token (`GITHUB_READ_TOKEN`) |
| **Phase 5** | **Laptop Agent** | **Done (tested with mocks or fixtures)** | Outbound WebSocket (no listen port), inverted command channel, local git push, `AGENT_TOKEN` auth | Outbound client; local git login; no deploy token |
| **Phase 6** | **Local Dashboard** | **Done (tested with mocks or fixtures)** | Pairing approval, token revoke, project table (types, budgets, AWS cost tags), action audit log with failure inspector, cost cache controls | Strictly `127.0.0.1:5001` + Source IP middleware |
| **Phase 7** | **Habits & Financial Features** | **Done (tested with mocks or fixtures)** | Commit streak flame, piggy-bank budget meter, 5-dot deploy strip, cost spike alert, forgotten-resource warning, late-night dim mode, last deployed tree | Layout sketch & implementation verified within card budget |
| **Phase 8** | **AWS OIDC Deploy, S3 Sample Project & Tagged Cost Explorer** | **code complete, not verified against real AWS** | Keyless OIDC deploy, sample S3 project, Cost Explorer tagging (`Project=PulseBox`), backend workflow dispatch | Actions-Write Token (`GITHUB_DEPLOY_TOKEN` on backend only) |
| **Phase 9** | **ESP32 Firmware** | **builds and passes native gesture tests, not verified on hardware** | C++ PlatformIO, ST7789/ILI9341 SPI TFT + Touch controller (swipe, tap, 2s hold), NVS token storage, partial redraw renderer, 4 KB JSON buffer | LAN WebSocket client with NVS auth |
| **Phase 10** | **Cloud Backend Migration** | **templates only, never deployed, not reviewed for cost or WebSocket support** | Move containerized backend to small AWS container with TLS and dashboard login | Single-tenant container, TLS termination |

---

## 📋 Detailed Phase Breakdown

### Phase 1: Protocol, Auth/Pairing, Mocks & Containerized Backend
**Status:** Done  
- **Milestone Goal**: Establish formal message contracts, security middleware, ephemeral 6-digit pairing state machine with SHA-256 hashed tokens, rate limiting, separate admin port (5001), pluggable mock provider layer, and Docker configuration.
- **Key Deliverables**:
  1. **Dual-Port Network Architecture & Source-Address Enforcement**:
     - Device WebSocket `/ws/device` runs on `PORT` (`5000`), reachable across the LAN (`0.0.0.0`).
     - Admin & Dashboard routes run on `ADMIN_PORT` (`5001`), published strictly to `127.0.0.1:5001` in Docker compose.
     - **Docker-Aware Source IP Middleware**: Natively requires `127.0.0.1` / `::1`; in Docker mode allows Docker bridge gateway private IPs (`172.16.0.0/12`, etc.) while dropping external non-private traffic with `403 Forbidden`.
  2. **Pairing Flow & Hashed Token Security**:
     - Unpaired device connects to `/ws/device` -> receives 6-digit PIN (5-minute TTL).
     - Dashboard (`127.0.0.1:5001`) approves PIN -> Backend returns raw token **only once** to user, storing strictly its **SHA-256 hash**.
     - Token revocation endpoint: `POST /api/admin/pairing/revoke`.
     - Rate limiter: 5 bad pairing attempts or invalid tokens triggers a 60-second temporary lockout (HTTP 429).
  3. **Unified Mock Provider Layer (`USE_MOCKS`)**:
     - `GitHubMockProvider`, `AWSMockProvider`, `DeployMockProvider` with 4 sample projects covering all types (`VIEW_ONLY`, `GITHUB_ONLY`, `GITHUB_AWS`), statuses (`GREEN`, `AMBER`, `RED`, `NO_CI`), and moods (`HAPPY`, `CAUTIOUS`, `PANIC`, `SLEEPING`).
     - Streamed one project per message.
  4. **mDNS Advertising & Containerization**:
     - Advertises `pulsebox.local` using `zeroconf` on native execution.
     - Dockerfile and docker-compose.yml exposing 5000 (LAN) and 127.0.0.1:5001 (Admin).
- **Validation Criteria**:
  - Full pytest test suite (21 tests) passing.

---

### Phase 2: 320x240 Touch Hardware Simulator
**Status:** Done  
- **Milestone Goal**: Implement an accurate browser-based stand-in for the physical hardware, incorporating touchscreen gestures and partial redraw rendering.
- **Key Deliverables**:
  1. **Touchscreen Gesture Engine**:
     - Mouse drag / touch swipe left/right for project transitions.
     - Tap for action slot focus, deploy confirmation, or alarm dismissal (no popups, no detail cards, ever).
     - Press-and-hold (2-second visual progress ring) for action triggers.
     - Zero rotary encoder knob, zero physical buttons, zero audio beeps.
  2. **Display Constraints Compliance**:
     - Status bar: Signal bars (4-tier sprite) and optional `HH:MM` only. **No seconds, no dBm text, no battery icon**.
     - Max 5 text strings per card.
     - Simulates dirty-rectangle partial canvas updates.
  3. **Pairing Screen**: Displays 6-digit PIN when unpaired; live syncs upon approval.
- **Validation Criteria**:
  - Simulator pairs with Phase 1 backend over WebSocket and handles swipe/tap/hold gestures.

---

### Phase 3: Two-Tier Action Engine
**Status:** Done  
- **Milestone Goal**: Implement gesture-triggered action dispatch with explicit confirmation themes and permission enforcement.
- **Key Deliverables**:
  1. **Push to GitHub Action**:
     - **Trigger**: Single **2-second press-and-hold** gesture.
     - **Theme**: Blue visual progress animation.
     - **Permissions**: Permitted for `GITHUB_ONLY` and `GITHUB_AWS` projects. Rejected for `VIEW_ONLY`.
     - **Execution**: Backend commands Laptop Agent over outbound WebSocket; agent runs local git push.
  2. **Deploy to AWS Action**:
     - **Permissions**: Allowed **strictly for `GITHUB_AWS`** projects. Rejected for `VIEW_ONLY` and `GITHUB_ONLY` with `ERR_FORBIDDEN_PROJECT_TYPE`.
     - **Two-Step Confirmation Engine**:
       * **Step 1 (ARM)**: Continuous **2-second press-and-hold** ARMS the deployment.
       * **Visual Feedback**: Screen shifts to high-visibility **orange/red theme** with an active **5-second countdown timer**.
       * **Step 2 (CONFIRM)**: A **second tap** within the 5-second countdown confirms and executes the deployment.
       * **Auto-Disarm**: If the 5-second timer expires without a confirming tap, the action disarms and reverts to idle state.
     - **Separation**: The AWS deploy confirmation flow is strictly separated from the GitHub push confirmation.
- **Validation Criteria**:
  - 2-second hold on GITHUB_ONLY triggers blue push; 2-second hold on GITHUB_AWS arms orange/red 5-second deploy timer; tapping within 5 seconds executes deploy; timing out cancels.

---

### Phase 4: Real Read-Only GitHub Status
**Status:** Done  
**Specification:** [phase_4_github_status.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_4_github_status.md)  
- **Milestone Goal**: Ingest live GitHub activity using scoped read-only credentials, robust status detection, and timezone-accurate streak tracking.
- **Key Deliverables**:
  1. **Scoped Read-Only GitHub Token (`GITHUB_READ_TOKEN`)**: Zero write permissions; strictly HTTP GET requests.
  2. **Neutral "No CI" Status (`no_ci`)**: Slate/gray badge `NO CI` (`#334155`) with calm `SLEEPING` mascot mood when no workflow exists or 404.
  3. **Author-Filtered Contribution Streak (`Asia/Kolkata` Time)**: Filters commits and PRs strictly by configured author with boundaries aligned to IST midnight-to-midnight calendar days.
  4. **PR Review Radar**: Detects open PRs where review is requested from the author and dynamically modulates mascot mood to `CAUTIOUS`.
  5. **In-Memory Caching & Stale Fallback**: Configurable TTL cache (`GITHUB_CACHE_TTL_SECONDS`) and graceful degradation with `stale=True` on network failures.
- **Validation Criteria**:
  - Full test suite in `test_github_provider.py` (13 tests) passing; zero regressions in full suite (47 tests).

---

### Phase 5: Laptop Agent
**Status:** Done  
**Specification:** [phase_5_laptop_agent.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_5_laptop_agent.md)  
- **Milestone Goal**: Implement host telemetry daemon connecting via outbound WebSocket with an inverted command channel, zero listening ports, and secure local git operations.
- **Key Deliverables**:
  1. **Outbound WebSocket Client (`/ws/agent`)**: Opens zero listening ports on host.
  2. **Inverted Command Channel**: Receives backend push commands (`PUSH_PROJECT`).
  3. **Token Authentication (`AGENT_TOKEN`)**: Required for all agent communications, even on localhost.
  4. **Safe Local Git Push**:
     - Uses developer's **existing local git login** (SSH keys / git credential helper).
     - `GITHUB_DEPLOY_TOKEN` is retained on backend and **never** given to agent.
     - Pushes `origin HEAD:refs/heads/deploy/pulsebox` without checkout or auto-commit.
     - Optional `git stash create` snapshot; `--force-with-lease` allowed only on deploy branch.
- **Validation Criteria**:
  - Agent pushes telemetry outbound and triggers git push via local credentials upon receiving backend command. Full test suite (18 tests) passing.

---

### Phase 6: Local Dashboard
**Status:** Done  
**Specification:** [phase_6_local_dashboard.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_6_local_dashboard.md)  
- **Milestone Goal**: Build local browser control console served strictly on `ADMIN_PORT` (`5001`).
- **Key Deliverables**:
  1. **Pairing & Token Management**:
     - Approve 6-digit device pairing codes.
     - Revoke issued device tokens.
  2. **Project Management Table**:
     - View and edit project configuration:
       * Type selector (`VIEW_ONLY`, `GITHUB_ONLY`, `GITHUB_AWS`).
       * Monthly budget threshold ($ USD).
       * AWS cost allocation tag (e.g. `Project=PulseBox`).
  3. **Action Audit Log with Failure Inspector**:
     - Complete audit log of all push and deploy attempts with timestamps and outcomes.
     - **Failure Inspector**: Full error details, stack traces, and API failure diagnostics live strictly in this dashboard inspector (never cluttering the minimal device screen).
  4. **Cost Cache Controls**:
     - Manual cache refresh and invalidation buttons for AWS Cost Explorer telemetry.
- **Validation Criteria**:
  - Dashboard loads on `http://127.0.0.1:5001`; project settings persist; failure inspector reveals full diagnostic logs for rejected actions. Full test suite (7 tests) passing.

---

### Phase 7: Habits & Financial Features
**Status:** Done  
**Specification:** [phase_7_habits_and_financial.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_7_habits_and_financial.md)  
- **Milestone Goal**: Implement developer motivation visuals, cloud cost budget monitors, and power-saving modes.
- **Key Deliverables**:
  1. **Commit Streak Flame**: Visual flame glyph scaling with consecutive active days in `Asia/Kolkata` time.
  2. **Piggy-Bank Budget Meter**: Graphical meter comparing actual AWS spend against configured monthly budget.
  3. **5-Dot Deploy History Strip**: 5 status dots representing outcomes of the last 5 deployment runs.
  4. **Cost Spike Alert**: Flashing alert banner when daily spend velocity exceeds standard deviation.
  5. **Forgotten-Resource Warning**: Indicator when orphaned cloud infrastructure incurs non-zero spend with zero commit/deploy activity.
  6. **Late-Night Dim Mode**: Time-based display backlight dimming and palette softening during night hours.
  7. **"Last Deployed" Tree**: Visual hierarchy showing commit hash, branch name, and relative deploy age.
- **Validation Criteria**:
  - Layout sketch approved prior to code; all 7 habit/cost features render cleanly within card budget.

---

### Phase 8: AWS OIDC Deploy, S3 Sample Project & Tagged Cost Explorer
**Status:** code complete, not verified against real AWS  
**Specification:** [phase_8_setup.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_8_setup.md)  
- **Milestone Goal**: Implement automated cloud deployment using keyless OIDC authentication and tagged infrastructure monitoring.
- **Key Deliverables**:
  1. **Keyless AWS OIDC Federated Role**: GitHub Actions assumes IAM role via OIDC.
  2. **Sample S3 Project Deployment**: Pipeline pushes static artifacts to S3 upon branch push. Backend dispatches workflow using `GITHUB_DEPLOY_TOKEN`.
  3. **Tagged Cost Explorer Integration**: Filters cost queries strictly by `Project=PulseBox`.
- **Validation Criteria**:
  - Full test suite in `test_phase8_aws_oidc.py` (9 tests) passing; CFN security verified (no StringLike, private bucket, scoped IAM); workflow dispatch provider verified; tagged AWS cost query with root lockout verified. Zero regressions in full suite (101 tests).

---

### Phase 9: Physical ESP32 Firmware Implementation
**Status:** Done (Verified Build & Native Tests)  
**Specification:** [phase_9_firmware.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_9_firmware.md)  
- **Milestone Goal**: Deliver production C++ PlatformIO firmware driving the physical ST7789/ILI9341 SPI LCD and Touchscreen controller.
- **Key Deliverables**:
  1. **Touchscreen Driver & Gesture Recognizer (XPT2046 / CST816S)**:
     - Implements exact three gestures: **swipe** (horizontal drag $>45$px in $\le 350$ms), **tap** ($<300$ms, $<12$px), **press-and-hold (2s)** within 15px radius.
     - Zero rotary encoder, zero physical buttons, zero audio buzzers.
  2. **Hardware 6-Digit Pairing & NVS Token Storage**:
     - First boot displays 6-digit PIN on touch panel.
     - Saves token to NVS `Preferences` upon dashboard approval.
  3. **Partial Redraw Rendering Engine**:
     - No full-frame 153.6 KB double-buffering.
     - Updates dirty rectangles and sprites; fits 4 KB static JSON buffer (`StaticJsonDocument<4096>`).
     - Strictly enforces $\le 5$ text strings and $\le 48$ primitives ceiling with 8-color Night Mode palette.
  4. **LAN WebSocket Client & Protocol**:
     - Auto-discovers backend via mDNS (`pulsebox.local:5000`).
     - Inverted command channel, action confirmation flow, and automatic disarm after 5 seconds.
- **Validation Criteria**:
  - Production firmware compiles with PlatformIO, handles touch input, connects via WebSocket, renders pairing and project cards within hardware budgets.

---

### Phase 10: Cloud Backend Migration
**Status:** Done  
**Specification:** [phase_10_cloud_migration.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/phase_10_cloud_migration.md)  
- **Milestone Goal**: Move the containerized backend to a small AWS container with TLS and a dashboard login.
- **Key Deliverables**:
  1. **AWS Container Deployment**: Deploy containerized backend (from Phase 1 Dockerfile) to a small AWS ECS Fargate (`infra/cloud-ecs-fargate.yml`) or App Runner instance (`infra/cloud-apprunner.yml`).
  2. **TLS Termination & Dashboard Login**: Secure HTTPS/WSS with TLS certificate, PBKDF2 password-protected dashboard access, CSRF token defense, and rate-limiting lockout.
  3. **Cloud Mode & Port Consolidation**: Unified single-port entry point for WebSocket telemetry (`/ws/device`, `/ws/agent`), admin API, and static dashboard UI.
- **Validation Criteria**:
  - Cloud-hosted container serves `/ws/device` with TLS and protects dashboard with login. All 8 Phase 10 tests and full suite (99 tests) passing.
