# PulseBox Desk — System Architecture & Technical Specification
**Project:** PulseBox Desktop IoT Developer Telemetry Appliance  
**Document:** Low-Level Technical Architecture Specification  
**Master Report Reference:** See [docs/PROJECT_REPORT.md](PROJECT_REPORT.md) for verification evidence levels, test tables, first-time quick start setup, and risk audit.

---

## 1. Executive Summary & Hardware Scope

PulseBox is an ambient desktop IoT peripheral that displays glanceable developer telemetry on a 320x240 LCD display. The physical hardware is **touchscreen-only** with exactly three interaction gestures:
- **Swipe (Horizontal)**: Velocity-tracked horizontal finger drag transitions instantly between loaded project cards.
- **Tap**: Focuses an action slot, confirms an ARMED deploy within 5 seconds, or dismisses a failure alarm. Otherwise does nothing (no popups, no detail cards, ever).
- **Press-and-Hold (2 Seconds)**:
  - **Push to GitHub**: 2-second hold initiates git push via the laptop agent (blue visual progress ring).
  - **Deploy to AWS**: 2-second hold **ARMS** an AWS deployment (orange/red theme, 5-second countdown timer), requiring a follow-up tap within 5 seconds to execute; otherwise auto-disarms.

---

## 2. Hardware Architecture & Pinout Analysis

> [!WARNING]
> **UNVERIFIED against physical wiring**: The pin mapping and peripheral drivers below are extracted from legacy configuration files and have not been validated against physical bench hardware.

### Driver & Controller Assumptions
- **Display Controller**: ILI9341 (Unconfirmed — source: `_old/firmware/platformio.ini` line 16: `-D ILI9341_DRIVER=1` and `_old/firmware/README.md` lines 9 and 55. ST7789 is mentioned as an alternative in `_old/firmware/README.md` line 9).
- **Touch Controller**: XPT2046 / CST816 (**ASSUMED, not confirmed**; completely absent from `_old/firmware`).

### Pin Mapping Table
| Signal | ESP32 GPIO | Function | Source Reference | Hardware Advisory |
|---|---|---|---|---|
| **TFT MOSI** | `GPIO 23` | SPI MOSI | sourced from `_old/firmware/platformio.ini`, line 20: `-D TFT_MOSI=23` (also `README.md` line 17) | Shared hardware SPI bus |
| **TFT MISO** | `GPIO 19` | SPI MISO | sourced from `_old/firmware/platformio.ini`, line 19: `-D TFT_MISO=19` | Shared hardware SPI bus |
| **TFT SCLK** | `GPIO 18` | SPI Clock | sourced from `_old/firmware/platformio.ini`, line 21: `-D TFT_SCLK=18` (also `README.md` line 18) | 40 MHz SPI Clock |
| **TFT CS** | `GPIO 5` | Display Chip Select | sourced from `_old/firmware/platformio.ini`, line 22: `-D TFT_CS=5` (also `README.md` line 14) | **Strapping pin**: Outputs PWM at boot; timing strapping pin |
| **TFT DC** | `GPIO 2` | Data / Command | sourced from `_old/firmware/platformio.ini`, line 23: `-D TFT_DC=2` (also `README.md` line 16) | **Strapping pin**: Must be floating or LOW during flashing/boot |
| **TFT RESET** | `GPIO 4` | Hardware Reset | sourced from `_old/firmware/platformio.ini`, line 24: `-D TFT_RST=4` (also `README.md` line 15) | Dedicated active-low reset |
| **TFT Backlight** | `GPIO 15` | Backlight PWM | sourced from `_old/firmware/README.md`, line 19: `\| **LED / BLK** \| \`3.3V\` or \`GPIO 15\` \| Backlight \|` | **Strapping pin**: MTDO; controls boot debug log output on UART0 |
| **Touch MOSI** | `GPIO 23` | Touch SPI MOSI | NEW firmware only, UNSOURCED (Absent from `_old/firmware`) | Assumes shared hardware SPI bus |
| **Touch MISO** | `GPIO 19` | Touch SPI MISO | NEW firmware only, UNSOURCED (Absent from `_old/firmware`) | Assumes shared hardware SPI bus |
| **Touch SCLK** | `GPIO 18` | Touch SPI Clock | NEW firmware only, UNSOURCED (Absent from `_old/firmware`) | Assumes shared hardware SPI bus (2.5 MHz) |
| **Touch CS** | `GPIO 21` | Touch Chip Select | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; defined in `firmware/platformio.ini` line 27) | Unconfirmed |
| **Touch IRQ** | `GPIO 22` | Touch Interrupt | NEW firmware only, UNSOURCED (ASSUMED, not confirmed; absent from both firmware trees) | Unconfirmed falling-edge interrupt |

### ESP32 Strapping Pin Advisory
GPIO 2, GPIO 5, and GPIO 15 serve as hardware strapping pins on ESP32 development boards. If display or touch controllers pull these pins to unintended logic levels during power-up or reset, the ESP32 may fail to boot normal firmware or fail to enter serial flash download mode.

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

## 3. Screen Layout Budget & Geometry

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

---

## 4. Network Architecture & Security Boundaries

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

### Security Guarantees
1. **Network Segregation & Agent Channel**:
   - In local development, the device WebSocket endpoint (`/ws/device`) is hosted on port 5000 (accessible across the LAN for ESP32 WiFi connectivity).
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

## 5. Screen Visuals

Relative links to simulator test screenshots in `docs/screenshots/`:

| Visual Telemetry State | Screenshot |
|---|---|
| **Normal Project Card** | ![Normal Card](screenshots/normal_card.png) |
| **Armed AWS Deployment** | ![Armed Deploy](screenshots/action_armed_deploy.png) |
| **Push Hold Progress** | ![Push Progress](screenshots/action_push_progress.png) |
| **Failed Action Alarm** | ![Failed Action](screenshots/action_failed_alarm.png) |
| **Night Mode Palette** | ![Night Mode](screenshots/night_mode.png) |
