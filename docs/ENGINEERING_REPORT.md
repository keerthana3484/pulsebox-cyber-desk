# PulseBox Desk — Master System & Project Report
**Project:** PulseBox Desktop IoT Developer Telemetry Appliance  
**Document:** Master Engineering Report & Verification Audit  
**Status:** In Development (Mocks and Simulated Tests Only)  
**Technical Document Reference:** See [docs/architecture_report.md](architecture_report.md) for low-level protocol contracts, hardware register and SPI timings, and state machine specifications.

---

## 1. Verification Evidence Levels

Every feature, subsystem, and milestone in this project is categorized under one of four verification labels:

- **SIMULATED**: Tested and validated exclusively using software mocks, synthetic test fixtures, unit test suites, or the browser-based canvas simulator.
- **INTEGRATION-VERIFIED**: Verified against live external APIs (e.g., real GitHub API or live AWS services), with the date, environment, and method documented. *(No component currently has this status)*.
- **HARDWARE-VERIFIED**: Validated running on the physical ESP32 microcontroller with physical display and touch wiring. *(No component currently has this status)*.
- **NOT VERIFIED**: Architecture drafted, code written, or infrastructure templated, but neither integration-tested nor run on physical hardware.

---

## 2. Project Milestone Sequence & Status

| Phase | Milestone Name | Status | Test Verification | Evidence Level |
|---|---|---|---|---|
| **Phase 1** | Protocol, Auth/Pairing, Mocks & Containerized Backend | Done (tested with mocks or fixtures) | 21 backend pytest tests passing | **SIMULATED** |
| **Phase 2** | 320x240 Touch Hardware Simulator | Done (tested with mocks or fixtures) | 16 simulator node.js tests passing (gestures: 10, budget: 3, action slots: 3) | **SIMULATED** |
| **Phase 3** | Two-Tier Action Engine | Done (tested with mocks or fixtures) | 18 tests passing (13 backend pytest tests + 5 simulator action visuals tests) | **SIMULATED** |
| **Phase 4** | Real Read-Only GitHub Status | Done (tested with mocks or fixtures) | 20 backend pytest tests passing (exercises real `GitHubRealProvider` against recorded HTTP/JSON fixtures; real live GitHub API access was NOT tested) | **SIMULATED** |
| **Phase 5** | Laptop Agent | Done (tested with mocks or fixtures) | 22 tests passing (9 backend pytest tests + 10 agent git ops pytest tests + 3 simulator agent visuals tests) | **SIMULATED** |
| **Phase 6** | Local Web Dashboard | Done (tested with mocks or fixtures) | 11 backend pytest tests passing | **SIMULATED** |
| **Phase 7** | Habits & Financial Telemetry | Done (tested with mocks or fixtures) | 16 tests passing (9 backend pytest tests + 7 simulator habits and layout tests) | **SIMULATED** |
| **Phase 8** | AWS OIDC Deploy & Tagged Cost Explorer | code complete, not verified against real AWS | 12 tests passing (9 backend pytest tests with `unittest.mock` + 3 simulator null/stale cost tests) | **SIMULATED** |
| **Phase 9** | ESP32 Firmware | builds and passes native gesture tests, not verified on hardware | 10 PlatformIO native test cases passing | **SIMULATED** |
| **Phase 10** | Cloud Backend Migration | templates only, never deployed, not reviewed for cost or WebSocket support | 8 backend pytest tests passing | **NOT VERIFIED** |

*Note: No phase is marked Done without explicit review and approval.*

---

## 3. Automated Test Verification Summary

The project test suite is executed across Python pytest, Node.js test runner, and PlatformIO native environments.

### Per-File & Suite Test Breakdown
| Test Suite / File | Framework | Count | Phase | Scope & Verification Coverage |
|---|---|:---:|:---:|---|
| `backend/tests/test_models.py` | pytest | 5 | Phase 1 | Protocol models, envelope packaging, budget validation |
| `backend/tests/test_pairing.py` | pytest | 9 | Phase 1 | 6-digit PIN state machine, SHA-256 token hashing, lockout limiter |
| `backend/tests/test_websocket.py` | pytest | 5 | Phase 1 | Device WebSocket gateway (`/ws/device`), token presentation |
| `backend/tests/test_mdns.py` | pytest | 2 | Phase 1 | mDNS advertiser lifecycle (`pulsebox.local:5000`) |
| `simulator/tests/test_simulator.js` (Gestures, Budget & Slots) | node --test | 16 | Phase 2 | Pure gesture recognition (swipe, tap, 2s hold), card budget and slot visibility |
| `backend/tests/test_actions.py` | pytest | 13 | Phase 3 | Action engine permissions, arm-then-confirm, 5s timeout expiration |
| `simulator/tests/test_simulator.js` (Action Visuals) | node --test | 5 | Phase 3 | ARMED countdown bar, spinner frames, success check, failed panic state |
| `backend/tests/test_github_provider.py` | pytest | 20 | Phase 4 | Exercises `GitHubRealProvider` against recorded HTTP/JSON fixtures; streak rollover in Asia/Kolkata |
| `backend/tests/test_agent_channel.py` | pytest | 9 | Phase 5 | Inverted agent WebSocket, loopback source restriction, rate-limited auth |
| `agent/tests/test_git_ops.py` | pytest | 10 | Phase 5 | Local git push, repo whitelist checks, refspec isolation, no-shell exec |
| `simulator/tests/test_simulator.js` (Agent Visuals) | node --test | 3 | Phase 5 | Uncommitted dot, sleeping mascot mood on idle, push slot agent online/offline |
| `backend/tests/test_dashboard_admin.py` | pytest | 11 | Phase 6 | PBKDF2 password auth, session cookies, CSRF defense, project CRUD |
| `backend/tests/test_habits_and_financial.py` | pytest | 9 | Phase 7 | Budget thresholds, cost spike/zombie detection, SQLite cost store |
| `simulator/tests/test_simulator.js` (Habits & Layout) | node --test | 7 | Phase 7 | 8-colour night palette, alert pip precedence, flame/piggy/tree sprites, max 4 strings |
| `backend/tests/test_phase8_aws_oidc.py` | pytest | 9 | Phase 8 | OIDC workflow dispatch shape, Cost Explorer tag caching (`unittest.mock`) |
| `simulator/tests/test_simulator.js` (Null & Stale Cost) | node --test | 3 | Phase 8 | Dash glyph `--` on null cost, stale indicator mark, budget compliance |
| `firmware/test/test_gestures/test_main.cpp` | pio native | 10 | Phase 9 | C++ gesture recognizer: swipe travel, tap bounds, 2s hold and drift cancel |
| `backend/tests/test_phase10_cloud_migration.py` | pytest | 8 | Phase 10 | Consolidated single-port routing, health check, CloudFormation templates |

**Total Automated Tests:** 154 tests across all environments (110 pytest + 34 node + 10 PlatformIO).  
**Mock Library Note:** No tests use `moto`. Phase 8 tests use Python standard library `unittest.mock` (`MagicMock` and `patch`) in `backend/tests/test_phase8_aws_oidc.py`.

---

## 4. Screen Layout Budget & Geometry

The display renderer (`simulator/card_renderer.js`) operates on a fixed resolution of **320x240 pixels** in 16-bit RGB565 color.

### Layout Limits
- **Maximum Text Strings**: 4 per card (1: HH:MM time string, 2: Project name, 3: Streak count, 4: Cost string or `--`).
- **Maximum Primitives**: 48 draw operations per frame (rectangles, lines, text strings, sprites).
- **Display Scope**: Status indicators only. The device interface does not render PR titles, author names, branch names, commit hashes, emoji, or dock navigation tabs.

### Visual Layout Diagram
```
+-------------------------------------------------------------------+ (Y: 0)
| 12:00                  *  o  o  o                [!]     |i|l|█   | <- Status Bar (Y: 0-20)
| [HH:MM]               [Page Pips]            [Alert Pip] [Signal] |
+-------------------------------------------------------------------+ (Y: 20)
|                                                                   |
|                      [TREE]    +---------+                        |
|                                |         |                        |
|                                | MASCOT  |                        |
|                                |         |                        |
|                                +---------+                        |
|                                                                   |
|                            core-api  *                            | <- Project Name (Y: 96)
|                                                                   |
|             [FLAME] 14                     [PIGGY] $78            | <- Streak & Cost (Y: 122)
|                                                                   |
|                     (o)   (o)   (x)   (o)   (-)                   | <- 5-Dot Deploy Strip (Y: 172)
|                                                                   |
+-------------------------------------------------------------------+ (Y: 196)
|     +--------------------+            +--------------------+      | <- Action Bar (Y: 196-240)
|     |     [ BRANCH ]     |            |     [ ROCKET ]     |      |    Icon-only slots
|     +--------------------+            +--------------------+      |    (No text strings)
+-------------------------------------------------------------------+ (Y: 240)
```

### Layout Elements (simulator/card_renderer.js)
1. **Status Bar (Y: 0–20)**:
   - `HH:MM` time string (Text String 1, optional) at x=8.
   - Carousel page indicator pips centered at x=160.
   - Single alert pip at x=270, shown only when an alert is active (precedence: `ZOMBIE` red-orange > `SPIKE` amber).
   - 4-bar signal level glyph at x=296 (or flashing offline indicator).
2. **Main Area (Y: 20–196)**:
   - Center mascot (64x64 at x=128, y=26) representing project state (`HAPPY`, `CAUTIOUS`, `PANIC`, `SLEEPING`).
   - Tree sprite beside mascot (16x16 at x=98, y=52) indicating deploy age (`SAPLING`, `GROWN`, `WILTED`).
   - Project name (Text String 2, centered at y=96, max 14 characters) with optional uncommitted changes indicator dot.
   - Flame sprite at x=76 with commit streak number (Text String 3) at x=88, y=123.
   - Piggy bank sprite at x=186 with monthly cost number (Text String 4, turns red if over budget, or `--` dash glyph if null) at x=198, y=123.
   - 5-dot deploy history strip centered at y=172 (green for success, red for failure, grey for no data).
3. **Action Bar (Y: 196–240)**:
   - Icon-only touch targets with zero text strings.
   - `VIEW_ONLY`: Centered lock icon.
   - `GITHUB_ONLY`: Centered Git push target with branch icon.
   - `GITHUB_AWS`: Git push target with branch icon (x=16) and AWS deploy target with rocket icon (x=168).

---

## 5. Hardware Configuration & Wiring Verification

> [!WARNING]
> **UNVERIFIED against physical wiring**: The pin mappings and driver assumptions below are extracted from legacy configuration files and have not been validated against physical bench hardware. The touch configuration that worked on my earlier build is NOT in `_old/firmware` and must be taken from the build that actually runs on the device before flashing the new firmware.

### Driver & Controller Assumptions
- **Display Controller**: ILI9341 (**ASSUMED, not confirmed** — source: `_old/firmware/platformio.ini` line 16: `-D ILI9341_DRIVER=1` and `_old/firmware/README.md` lines 9 and 55. ST7789 is mentioned as an alternative in `_old/firmware/README.md` line 9).
- **Touch Controller**: XPT2046 / CST816 (**ASSUMED, not confirmed**; completely absent from `_old/firmware`).

### Pin Mapping Analysis
| Signal / Function | ESP32 GPIO | Provenance & Source Evidence | Hardware Advisory |
|---|---|---|---|
| **TFT MOSI** | `GPIO 23` | sourced from `_old/firmware/platformio.ini`, line 20: `-D TFT_MOSI=23` (also `README.md` line 17: `\| **MOSI / SDA**\| \`GPIO 23\` \| SPI MOSI Data \|`) | Shared hardware SPI MOSI |
| **TFT MISO** | `GPIO 19` | sourced from `_old/firmware/platformio.ini`, line 19: `-D TFT_MISO=19` | Shared hardware SPI MISO |
| **TFT SCLK** | `GPIO 18` | sourced from `_old/firmware/platformio.ini`, line 21: `-D TFT_SCLK=18` (also `README.md` line 18: `\| **SCK / SCL** \| \`GPIO 18\` \| SPI SCLK Clock \|`) | 40 MHz SPI Clock |
| **TFT CS** | `GPIO 5` | sourced from `_old/firmware/platformio.ini`, line 22: `-D TFT_CS=5` (also `README.md` line 14: `\| **CS** \| \`GPIO 5\` \| Chip Select \|`) | **Strapping pin**: Outputs PWM at boot; timing strapping pin |
| **TFT DC** | `GPIO 2` | sourced from `_old/firmware/platformio.ini`, line 23: `-D TFT_DC=2` (also `README.md` line 16: `\| **DC / A0** \| \`GPIO 2\` \| Data / Command \|`) | **Strapping pin**: Must be floating or LOW during flashing/boot |
| **TFT RESET** | `GPIO 4` | sourced from `_old/firmware/platformio.ini`, line 24: `-D TFT_RST=4` (also `README.md` line 15: `\| **RESET** \| \`GPIO 4\` \| Hardware Reset \|`) | Dedicated active-low reset |
| **TFT Backlight** | `GPIO 15` | sourced from `_old/firmware/README.md`, line 19: `\| **LED / BLK** \| \`3.3V\` or \`GPIO 15\` \| Backlight \|` | **Strapping pin**: MTDO; controls boot debug log output on UART0 |
| **Touch MOSI** | `GPIO 23` | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; absent from `_old/firmware`) | Assumes shared hardware SPI bus |
| **Touch MISO** | `GPIO 19` | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; absent from `_old/firmware`) | Assumes shared hardware SPI bus |
| **Touch SCLK** | `GPIO 18` | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; absent from `_old/firmware`) | Assumes shared hardware SPI bus |
| **Touch CS** | `GPIO 21` | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; defined in `firmware/platformio.ini` line 27) | Unconfirmed |
| **Touch IRQ** | `GPIO 22` | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; absent from both firmware trees) | Unconfirmed |

### ESP32 Strapping Pin Warning
GPIO 2, GPIO 5, and GPIO 15 serve as hardware strapping pins on ESP32 development boards:
- GPIO 0 and GPIO 2 configure the boot mode (GPIO 2 must remain LOW or floating to enter flashing mode).
- GPIO 5 outputs PWM at boot and sets SDIO timing.
- GPIO 15 controls UART0 boot log output.
Connecting display control lines directly to strapping pins can prevent the board from booting or flashing if external pull-ups/pull-downs are present.

### Physical Hardware Wiring Verification Checklist
Fill in this checklist against your physical board wiring before powering on or flashing:

| Module Pin Label | Display / Touch Board Marking | Connected ESP32 GPIO / Pin | Verified Working? (Yes/No) |
|---|---|---|---|
| **VCC** | | | [ ] |
| **GND** | | | [ ] |
| **CS** | | | [ ] |
| **RESET / RST** | | | [ ] |
| **DC / A0** | | | [ ] |
| **MOSI / SDI / SDA** | | | [ ] |
| **SCK / SCL / CLK** | | | [ ] |
| **LED / BLK** | | | [ ] |
| **MISO / SDO** | | | [ ] |
| **T_CLK** | | | [ ] |
| **T_CS** | | | [ ] |
| **T_DIN / T_MOSI** | | | [ ] |
| **T_DO / T_MISO** | | | [ ] |
| **T_IRQ** | | | [ ] |

---

## 6. Network Architecture & Security Boundaries

```mermaid
flowchart LR
    subgraph Workstation["Developer Workstation"]
        Agent["Laptop Agent Daemon\n(No listening ports)"]
        Dashboard["Admin Dashboard\n(127.0.0.1:5001)"]
    end

    subgraph Host["Backend Gateway"]
        DeviceWS["Device WS Gateway\n(Port 5000 /ws/device\nLAN Exposed)"]
        AdminAPI["Admin & Agent Gateway\n(Port 5001 :5001\nLoopback Only)"]
    end

    subgraph Hardware["Device"]
        ESP32["ESP32 Touch Display\n(or Simulator)"]
    end

    ESP32 <-->|WS /ws/device| DeviceWS
    Agent <-->|Outbound WS /ws/agent| AdminAPI
    Dashboard <-->|HTTP localhost| AdminAPI
```

### Security & Credential Isolation
1. **Network Segregation & Agent Channel**:
   - In local development, the device WebSocket endpoint (`/ws/device`) is hosted on port 5000 (accessible across the LAN for ESP32 WiFi connectivity).
   - Inbound Windows Firewall access must strictly be scoped to the **Private** network profile:
     ```powershell
     New-NetFirewallRule -DisplayName "PulseBox Device Port" -Direction Inbound -LocalPort 5000 -Protocol TCP -Action Allow -Profile Private
     ```
   - The laptop agent WebSocket channel (`/ws/agent`), administrative API (`/api/admin/*`), and web dashboard are hosted on `ADMIN_PORT` (port 5001), restricted strictly to loopback addresses (`127.0.0.1` / `::1`). Non-loopback requests are rejected with HTTP 403 (`ERR_FORBIDDEN_SOURCE_IP`) and `ERR_FORBIDDEN_SOURCE`.
   - In cloud mode, all endpoints are served over a single TLS port (443) where `/ws/agent` connects over encrypted `wss://` and is protected by `AGENT_TOKEN`.
2. **Device Authentication**:
   - Unpaired devices display an ephemeral 6-digit PIN.
   - Pairing approval issues a token that is stored on the backend exclusively as a **SHA-256 hash**.
   - 5 consecutive failed attempts trigger an automatic 60-second rate-limiting lockout (`ERR_RATE_LIMITED`).
3. **Credential Handling**:
   - The laptop agent executes `git push` using the developer's pre-existing local credentials (SSH keys or git credential helper) and **never receives** `GITHUB_DEPLOY_TOKEN`.
   - The backend uses `GITHUB_DEPLOY_TOKEN` strictly to dispatch the deploy workflow via GitHub Actions (`workflow_dispatch`). This token is stored on the backend and is never transmitted to the agent or the device.

---

## 7. Known Limitations and Risks

1. **Unverified on Real AWS or Hardware**: No features have been validated on physical ESP32 hardware or live AWS accounts.
2. **Backend Availability Dependency**: The desktop display contains no autonomous telemetry fetch logic; it functions only while connected to an active backend. When running locally, the developer's laptop must remain powered on and connected to the LAN.
3. **Unreviewed Cloud Idle Costs**: The CloudFormation templates (`infra/cloud-apprunner.yml` and `infra/cloud-ecs-fargate.yml`) have not been reviewed for recurring or idle infrastructure costs (such as Application Load Balancer minimum hourly fees, NAT gateways, or container idle hours).
4. **Unconfirmed App Runner WebSocket Support**: The viability of AWS App Runner for continuous, long-lived bidirectional WebSocket connections with low connection drop rates has not been verified.
5. **ESP32 TLS Certificate Verification**: In cloud deployments utilizing WSS, TLS certificate authority validation, chain checking, and memory footprint in ESP32 SRAM have not been verified on hardware.
6. **AWS Cost Explorer Latency**: AWS Cost Explorer data updates with a 24- to 48-hour delay; displayed costs cannot provide real-time budget exhaustion alerts for intraday spikes.
7. **Cost Allocation Tag Activation**: Newly tagged resources (`Project=PulseBox`) require up to 24 hours to activate in AWS Billing before data appears in Cost Explorer queries.

---

## 8. Quick Start & Execution Guide

### First-Time Setup Instructions

#### Step 1: Configure Environment Variables
Copy the merged canonical environment template:
```bash
cp .env.example .env
```
*(Note: The project uses a single root `.env.example` file. The backend's `python-dotenv` configuration automatically discovers and reads `.env` from the project root).*

Open `.env` and set:
1. `ADMIN_PASSWORD`:
   ```env
   ADMIN_PASSWORD=<choose a password of at least 12 characters>
   ```
2. Generate an `AGENT_TOKEN` (at least 32 characters) using the token generator tool:
   ```bash
   python tools/generate_token.py
   ```
   Paste the generated token into `.env`:
   ```env
   AGENT_TOKEN=<run tools/generate_token.py and paste the result>
   ```
3. Confirm mock mode is enabled for the first run:
   ```env
   USE_MOCKS=true
   ```

#### Step 2: Configure Projects and Agent Repositories
1. Create the project registry from the example:
   ```bash
   cp projects.example.json projects.json
   ```
2. Create and configure the laptop agent configuration file:
   ```bash
   cp agent/config.example.json agent/config.json
   ```
   Open `agent/config.json` and ensure:
   - `"backend_url"` is set to `"ws://127.0.0.1:5001/ws/agent"`
   - `"agent_token"` is set to `<run tools/generate_token.py and paste the result>` (matching the value in `.env`)
   - `"projects"` specifies your local git repository paths and remote names:
     ```json
     {
       "backend_url": "ws://127.0.0.1:5001/ws/agent",
       "agent_token": "<run tools/generate_token.py and paste the result>",
       "projects": {
         "core-api": {
           "path": "C:/repos/core-api",
           "expected_remote": "pulsebox/core-api"
         }
       }
     }
     ```

#### Step 3: Start the Backend Gateway
```bash
python backend/app.py
```
*Actual Captured Output:*
```text
[2026-11-05 11:43:42,737] [INFO] [pulsebox] ==================================================
[2026-11-05 11:43:42,737] [INFO] [pulsebox] ⚡ Starting PulseBox Dual-Port Backend
[2026-11-05 11:43:42,737] [INFO] [pulsebox]    Device Port: 5000 (LAN /ws/device)
[2026-11-05 11:43:42,737] [INFO] [pulsebox]    Admin Port:  5001 (Localhost only /api/admin)
[2026-11-05 11:43:42,738] [INFO] [pulsebox]    mDNS Host:   pulsebox.local
[2026-11-05 11:43:42,738] [INFO] [pulsebox]    In Docker:   False
[2026-11-05 11:43:42,738] [INFO] [pulsebox] ==================================================
[2026-11-05 11:43:44,715] [INFO] [mdns] [mDNS] Successfully advertising pulsebox.local. (192.168.29.217:5000)
[2026-11-05 11:43:44,716] [INFO] [pulsebox] [Admin] Listening on 127.0.0.1:5001
[2026-11-05 11:43:44,716] [INFO] [pulsebox] [Device] Listening on 0.0.0.0:5000
 * Running on http://127.0.0.1:5001
 * Running on all addresses (0.0.0.0)
 * Running on http://127.0.0.1:5000
```

#### Step 4: Run the Touchscreen Hardware Simulator
```bash
python -m http.server 8080 --directory simulator
```
Open `http://localhost:8080` in a web browser. The simulator connects to `ws://127.0.0.1:5000/ws/device`.

#### Step 5: Start the Laptop Agent
```bash
python agent/agent.py --config agent/config.json
```
*Actual Captured Output:*
```text
[2026-11-05 11:44:00,400] [INFO] [pulsebox.agent]    Backend: ws://127.0.0.1:5001/ws/agent
[2026-11-05 11:44:00,400] [INFO] [pulsebox.agent]    Projects: ['core-api', 'web-portal', 'auth-srv']
[2026-11-05 11:44:00,401] [INFO] [pulsebox.agent]    Snapshot Uncommitted: False
[2026-11-05 11:44:00,401] [INFO] [pulsebox.agent]    Idle Threshold: 300s
[2026-11-05 11:44:00,401] [INFO] [pulsebox.agent] ==================================================
[2026-11-05 11:44:00,424] [INFO] [client] [AgentClient] Connecting outbound to ws://127.0.0.1:5001/ws/agent...
[2026-11-05 11:44:00,426] [INFO] [client] [AgentClient] Started background daemon threads.
```

#### How to Stop Everything
- Press `Ctrl+C` in each terminal running the backend, simulator, or agent.
- If running under Docker:
  ```bash
  docker compose down
  ```

#### What Changes When `USE_MOCKS=false`
When switching to live telemetry (`USE_MOCKS=false` in `.env`):
1. **GitHub Access**: You must provide a valid `GITHUB_READ_TOKEN` in `.env`. The backend checks this at startup and halts with `RuntimeError` if missing.
2. **Commit Streak**: Set `GITHUB_AUTHOR` to your GitHub username so streak statistics count author commits in `Asia/Kolkata` time.
3. **AWS Deployment**: Provide AWS credentials via environment variables or AWS CLI profile if deploying to AWS or querying Cost Explorer.
4. **Deploy Token**: If using GitHub Actions deploy dispatch, configure `GITHUB_DEPLOY_TOKEN` in `.env` (backend only).

---

### Cloud Deployment (Phase 10)
See [docs/phase_10_cloud_migration.md](phase_10_cloud_migration.md).  
*Warning: Nothing in Phase 10 has been deployed, tested, or priced on AWS.*

---

## 9. Screen Visuals

Relative links to regenerated simulator test screenshots in `docs/screenshots/`:

| Visual Telemetry State | Screenshot |
|---|---|
| **Normal Project Card** | ![Normal Card](screenshots/normal_card.png) |
| **Armed AWS Deployment** | ![Armed Deploy](screenshots/action_armed_deploy.png) |
| **Push Hold Progress** | ![Push Progress](screenshots/action_push_progress.png) |
| **Failed Action Alarm** | ![Failed Action](screenshots/action_failed_alarm.png) |
| **Night Mode Palette** | ![Night Mode](screenshots/night_mode.png) |
| **Pairing Screen** | ![Pairing Screen](screenshots/screen_pairing.png) |
| **Near Budget Alert** | ![Near Budget](screenshots/near_budget.png) |
| **Over Budget Alert** | ![Over Budget](screenshots/over_budget.png) |
| **Cost Spike Warning** | ![Spike Alert](screenshots/spike_alert.png) |
| **Zombie Resource Warning** | ![Zombie Alert](screenshots/zombie_alert.png) |
| **Null Cost State** | ![Null Cost](screenshots/cost_null.png) |
| **Stale Cost Indicator** | ![Stale Cost](screenshots/cost_stale.png) |
