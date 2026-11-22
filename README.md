# PulseBox Desk 📟⚡
> **Ambient IoT Desktop Appliance for Real-Time Developer Signals**

PulseBox displays critical engineering telemetry—GitHub PR reviews, CI workflow health, AWS spend vs budget, and workstation status—on a dedicated 320x240 peripheral display. The physical hardware is **touchscreen-only** with minimal text, strict pixel-art budgets ($\le 4$ strings, $\le 48$ primitives), and zero focus timers or noisy notifications.

---

## 🌐 Try it in Your Browser

Experience the full interactive hardware simulator live in your browser without flashing an ESP32 or installing local dependencies:  
👉 **[Launch PulseBox Cyber Desk Browser Simulator](https://keerthana3484.github.io/pulsebox-cyber-desk/)**

- **Live 320×240 Screen & Tin-Box Enclosure**: Simulated touch interactions, carousel card navigation, and pixel-art mascot animations.
- **Arm-Then-Confirm Protocol**: Tap to arm a push slot, hold 2.0s to confirm, and 5-second auto-disarm countdown.
- **Zero Local Setup Required**: Hosted statically on GitHub Pages via automated GitHub Actions CI/CD.

---

## 🏗️ System Architecture

```mermaid
graph TD
    subgraph "Desktop Appliance (ESP32)"
        ESP32["ESP32 DevKit<br/>(ESP32-D0WD-V3 / WROOM-32)"]
        TFT["320x240 ILI9341<br/>SPI Display"]
        TOUCH["XPT2046<br/>Resistive Touch"]
        FSM["Action State Machine<br/>(Arm-Then-Confirm)"]
        ESP32 --> TFT
        TOUCH --> ESP32
        ESP32 --> FSM
    end

    subgraph "Physical Transports"
        USB["USB Serial (COM3)<br/>115200 baud / JSON Lines"]
        WIFI["Wi-Fi 802.11 b/g/n<br/>mDNS: pulsebox.local"]
    end

    subgraph "Laptop Host Services"
        BRIDGE["Serial Bridge Daemon<br/>(backend/serial_bridge.py)"]
        GATEWAY["Device Gateway WS<br/>(Port 5000: /ws/device)"]
        ADMIN["Admin Console & API<br/>(Port 5001: 127.0.0.1 only)"]
        SIM["Browser Simulator<br/>(:5001/simulator)"]
        ENGINE["Action Engine<br/>(Two-Tier Validation)"]
        AGENT["Laptop Agent Daemon<br/>(Local GitOps PUSH)"]
    end

    subgraph "External Cloud & Remotes"
        GH_API["GitHub REST API<br/>(Read-Only Token)"]
        GH_REPO["Remote Git Repo<br/>(refs/heads/deploy/pulsebox)"]
    end

    ESP32 <-->|USB Cable| USB <--> BRIDGE <--> GATEWAY
    ESP32 -.->|Wi-Fi WS| WIFI -.-> GATEWAY
    GATEWAY <--> ENGINE
    ENGINE <--> ADMIN
    ADMIN --- SIM
    GATEWAY --> GH_API
    ENGINE <-->|Inverted WS :5001| AGENT
    AGENT -->|Local Git Login| GH_REPO
```

---

## 🔌 Hardware Pinout & Wiring Diagram

The display and resistive touch interface communicate with the ESP32 via standard Hardware VSPI pins, operating at **40 MHz SPI**:

| ESP32 GPIO | Component Pin | Function / Description | Hardware Status |
|:---:|:---:|---|:---:|
| **GPIO 23** | `TFT_MOSI` / `T_DIN` | SPI Master Out Slave In (Display & Touch Data) | **HARDWARE-VERIFIED** |
| **GPIO 19** | `TFT_MISO` / `T_DO` | SPI Master In Slave Out (Touch Return Data) | **HARDWARE-VERIFIED** |
| **GPIO 18** | `TFT_SCLK` / `T_CLK` | SPI Shared Clock Line | **HARDWARE-VERIFIED** |
| **GPIO 5**  | `TFT_CS` | Display Chip Select (Active Low) | **HARDWARE-VERIFIED** |
| **GPIO 2**  | `TFT_DC` | Data / Command Selection | **HARDWARE-VERIFIED** |
| **GPIO 4**  | `TFT_RST` | Display Hardware Reset | **HARDWARE-VERIFIED** |
| **GPIO 15** | `TFT_BL` | Backlight LED (PWM Dimming: Day 100%, Night 25%) | **HARDWARE-VERIFIED** |
| **GPIO 21** | `TOUCH_CS` | XPT2046 Touch Chip Select (Active Low) | **HARDWARE-VERIFIED** |
| **GPIO 22** | `TOUCH_IRQ` | Touch Pen Interrupt (Low on touch press) | **HARDWARE-VERIFIED** |
| **3V3 / 5V**| `VCC` | Power Supply (Display module with 3.3V regulator) | **HARDWARE-VERIFIED** |
| **GND**     | `GND` | Common Ground Reference | **HARDWARE-VERIFIED** |

```
    ESP32 DevKit (30-pin)                 ILI9341 + XPT2046 2.8" SPI TFT
    +-------------------+                 +----------------------------+
    |               3V3 |---------------->| VCC                        |
    |               GND |---------------->| GND                        |
    |          (D5)  G5 |---------------->| CS (TFT_CS)                |
    |          (D4)  G4 |---------------->| RESET (TFT_RST)            |
    |          (D2)  G2 |---------------->| DC/RS (TFT_DC)             |
    |         (D23) G23 |----+----------->| MOSI / SDI (Shared SPI)    |
    |         (D18) G18 |----+----------->| SCK / CLK (Shared SPI)     |
    |         (D15) G15 |---------------->| LED / BL (Backlight PWM)   |
    |         (D19) G19 |<---+------------| MISO / SDO (Shared SPI)    |
    |         (D21) G21 |---------------->| T_CS (Touch CS)            |
    |                   |                 | T_CLK ------------(to SCK) |
    |                   |                 | T_DIN ------------(to MOSI)|
    |                   |                 | T_DO  ------------(to MISO)|
    |         (D22) G22 |<----------------| T_IRQ (Touch Interrupt)    |
    +-------------------+                 +----------------------------+
```

---

## 🛒 Bill of Materials (BOM)

| Item | Component | Specification | Estimated Cost |
|:---:|---|---|:---:|
| 1 | Microcontroller | ESP32 DevKit V1 (ESP32-D0WD-V3 / ESP-WROOM-32, Dual-Core 240 MHz, 4MB Flash) | \$4.50 |
| 2 | Display Module | 2.8" or 3.2" ILI9341 SPI TFT (320x240 RGB565) with XPT2046 Touch | \$8.50 |
| 3 | USB Cable | Micro-USB to USB-A data cable (high quality data lines) | \$2.00 |
| 4 | Breadboard / Wires | Solderless 400-point breadboard + 12x Dupont jumper wires | \$2.00 |
| **Total** | | **Complete Desktop Hardware Appliance** | **~\$17.00** |

---

## 🚀 Quick Start Guide

### Option A: One-Command Startup (PowerShell)
Launch all local services (backend, agent, simulator, and admin console) in one command:
```powershell
# Default local mock mode:
.\start_pulsebox.ps1 -OpenBrowser

# With physical ESP32 connected over USB Serial (COM3):
.\start_pulsebox.ps1 -EnableSerial -SerialPort COM3 -OpenBrowser
```

### Option B: Manual Service Launch
```powershell
# 1. Install Backend Dependencies
pip install -r backend/requirements.txt

# 2. Start Backend Gateway
$env:USE_MOCKS = "true"
python backend/app.py

# 3. Start Laptop Agent (Separate Terminal)
python agent/agent.py --config agent/config.json
```

- **Device WebSocket Gateway**: `ws://127.0.0.1:5000/ws/device` (LAN mDNS: `pulsebox.local:5000`)
- **Admin & Control Console**: `http://127.0.0.1:5001/` (Loopback 127.0.0.1 only)
- **Interactive Browser Simulator**: `http://127.0.0.1:5001/simulator/`

---

## 📱 Interactive Touch Gestures

All appliance controls operate through three touch gestures:
1. **Swipe Left / Right ($> 45$ px)**: Carousel transition across project cards.
2. **Tap ($< 300$ ms, $< 12$ px drift)**:
   - **On IDLE Push slot**: Arms `PUSH_GITHUB` and initiates a 5-second countdown timer.
   - **On ARMED Deploy slot**: Confirms destructive AWS deployment within the 5-second window.
   - **On FAILED screen**: Dismisses failure alarm and sends `ACTION_ACK`.
3. **Press-and-Hold (2.0s)**:
   - **On ARMED Push slot**: Confirms local Git push (strictly dispatches `PUSH_GITHUB`).
   - **On IDLE Deploy slot**: Arms AWS deployment (strictly on projects with `aws_deploy_allowed: true`).

---

## 🧪 Automated Test Verification

| Test Suite / Target | Command | Count | Verification Scope |
|---|---|:---:|---|
| **PlatformIO Native** | `cd firmware; pio test -e native` | 29 | Action FSM (injected clock), gesture engine, transport arbiter |
| **Node.js Test Runner** | `node --test simulator/tests/test_simulator.js` | 34 | Pixel renderer, budget ceiling ($\le 4$ strings, $\le 48$ primitives) |
| **Pytest Backend & Agent**| `python -m pytest backend/tests agent/tests -q` | 130 | Action engine, models, OIDC dispatch, git ops, serial bridge |
| **ESP32 Firmware Build** | `cd firmware; pio run -e esp32dev` | 1 | Production firmware compilation (RAM: 16.9%, Flash: 79.3%) |

**Total Automated Coverage:** 194 passing tests across all execution environments.

---

## 🛡️ Security & Credential Boundary

- **Read-Only GitHub Isolation**: PulseBox backend uses fine-grained read-only tokens (`GITHUB_READ_TOKEN`). This token cannot push code, modify branches, or delete resources.
- **Local Laptop Agent Boundary**: Git pushes are executed by the local laptop daemon using the developer's existing local Git login (SSH key or Git Credential Manager). Credentials never touch the backend or the appliance.
- **Loopback Admin Restriction**: The Admin Gateway (`5001`) and Agent WebSocket (`/ws/agent`) strictly enforce `127.0.0.1` source IP binding, preventing unauthorized network access.

---

## ⚖️ Verification Evidence & Hardware Status

Current verification levels strictly follow [`docs/VERIFICATION_LOG.md`](docs/VERIFICATION_LOG.md):

| Feature / Subsystem | Verification Level | Verification Scope & Conditions |
|---|:---:|---|
| **Display and Touch Hardware Baseline** | **`HARDWARE-VERIFIED`** | Confirmed on physical ESP32 with 320x240 ILI9341 display and XPT2046 touch module (Stage 0). |
| **Read-Only GitHub Status & Kolkata Streak** | **`INTEGRATION-VERIFIED`** | Validated against live GitHub API on real repo (`keerthana3484/pulsebox-cyber-desk`) with timezone mapping. |
| **GitHub Pages Simulator Deployment** | **`INTEGRATION-VERIFIED`** | Deployed live via GitHub Actions workflow (`https://keerthana3484.github.io/pulsebox-cyber-desk/`). |
| **Backend + Agent + Real Git Push (Sandbox)** | **`INTEGRATION-VERIFIED`** | Validated via scripted device client; commit landed on `refs/heads/deploy/pulsebox` on `pulsebox-test-sandbox`. |
| **Touchscreen Push on Physical Device** | **`SIMULATED`** | Awaiting testing of 2s confirm gesture directly on the physical ESP32 touchscreen. |
| **USB Pairing & Live Data over Serial** | **`SIMULATED`** | Code complete and unit tested in software; pending live verification on physical COM port. |
| **Wi-Fi Provisioning & mDNS** | **`SIMULATED`** | Software complete; carried as simulated open item. |

---

## ⚠️ Honest Known Limitations

1. **Local Network WebSocket (Plaintext `ws://`)**:  
   The device gateway operates plain `ws://` on port 5000 without TLS encryption to keep firmware memory usage minimal on the ESP32. It is intended for private LAN / home desk environments, not hostile public networks.
2. **Admin IP Allowlist Loopback Default**:  
   Port 5001 rejects any incoming connection from non-loopback IPs (`127.0.0.1`). Administrative pairing and project editing cannot be managed remotely without reverse-proxying.
3. **Local Ephemeral Storage**:  
   Telemetry history and audit logs are maintained in a local SQLite file (`data/audit.db`). There is no multi-tenant or managed cloud database in default standalone mode.

