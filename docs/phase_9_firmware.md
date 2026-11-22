# PulseBox Desk — Phase 9: Physical ESP32 Firmware Specification

**Status:** Implementation Complete  
**Specification Reference:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md)  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 9  
**Target Hardware:** ESP32 (ESP32-D0WD-V3, ILI9341 320x240 SPI TFT + XPT2046 Touch Controller)

---

## ⚡ Executive Summary

Phase 9 delivers the production embedded C++ firmware for the physical PulseBox ambient IoT desk device. The appliance brings glanceable developer telemetry—GitHub PR reviews, CI workflow health, AWS spend vs budget, and workstation status—onto a dedicated peripheral 320x240 LCD.

### Core Architectural Principles
1. **Touchscreen Gestures Only**:
   - Exactly three gestures: **Swipe**, **Tap**, and **Press-and-Hold (2s)**.
   - **Zero** physical buttons, **zero** rotary encoders, and **zero** audio buzzers.
2. **Partial Redraw Architecture**:
   - Zero full-frame 153.6 KB double-buffering in microcontroller SRAM.
   - Updates dirty rectangles and sprite glyphs directly to TFT GRAM.
   - Max **5 text strings** per project card.
   - Max **48 primitive operations** ceiling.
3. **Hardware Pairing & NVS Token Storage**:
   - First-boot displays a high-contrast 6-digit PIN on the display.
   - On approval from the local dashboard (`http://127.0.0.1:5001`), the device stores the raw token securely in NVS `Preferences`.
   - Subsequent boots present the token via the `{ "type": "CONNECT" }` WebSocket handshake.
4. **LAN WebSocket Client**:
   - Connects to `/ws/device` on backend port `5000`.
   - Discovers backend automatically via mDNS (`pulsebox.local`).
   - Fits incoming telemetry into a static 4 KB JSON buffer (`StaticJsonDocument<4096>`).

---

## 🔌 Hardware Pinout & Wiring Diagram

The reference wiring uses the shared hardware SPI bus (`VSPI` / `HSPI`) on standard ESP32 development boards:

| Display / Touch Pin | ESP32 GPIO | Function | Description |
|---|---|---|---|
| **VCC** | `3.3V` / `5V` | Power | Connect to 3.3V or 5V (depending on module LDO) |
| **GND** | `GND` | Ground | Common system ground |
| **TFT MOSI (SDA)** | `GPIO 23` | SPI MOSI | Shared hardware SPI Data Out |
| **TFT MISO (SDO)** | `GPIO 19` | SPI MISO | Shared hardware SPI Data In |
| **TFT SCLK (SCK)** | `GPIO 18` | SPI Clock | 40 MHz SPI bus |
| **TFT CS** | `GPIO 5` | Display CS | Active LOW Chip Select |
| **TFT DC (A0)** | `GPIO 2` | Data/Command | Low = Command, High = Pixel Data |
| **TFT RESET** | `GPIO 4` | Hardware Reset | Active LOW |
| **TFT Backlight (LED)**| `GPIO 15` | Backlight PWM | LEDC channel 0 PWM brightness control |
| **Touch CS (T_CS)** | `GPIO 21` | Touch CS | Active LOW Touch Chip Select |
| **Touch IRQ (T_IRQ)**| `GPIO 22` | Touch Interrupt | Touch contact detection interrupt |

---

## 👆 Touch Gesture Recognizer Specifications

The embedded gesture engine in `firmware/src/gesture_recognizer.cpp` implements the exact mathematical thresholds verified in the browser hardware simulator:

```
+-------------------------------------------------------------------+
|  1. SWIPE (Left / Right)     2. TAP                       3. PRESS-AND-HOLD (2s)
|     [ Next / Prev Project ]    [ Slot Focus / Confirm ]     [ Push to GitHub / Arm Deploy ]
+-------------------------------------------------------------------+
```

| Gesture | Threshold | Action & Event Dispatch |
|---|---|---|
| **Horizontal Swipe** | Travel $\|dx\| > 45\text{px}$, duration $\le 350\text{ms}$, $\|dx\| > \|dy\|$ | Transitions to next card (`SWIPE_LEFT`) or previous card (`SWIPE_RIGHT`). |
| **Tap** | Duration $< 300\text{ms}$, total movement $< 12\text{px}$ | 1. If slot is `ARMED`: confirms and dispatches AWS deployment.<br>2. If slot is `FAILED`: dismisses failure alarm and returns to `IDLE`.<br>3. Otherwise: toggles slot focus outline. |
| **Press-and-Hold (2s)** | Touch held continuously for $\ge 2000\text{ms}$ within $15\text{px}$ drift radius | 1. On `PUSH` slot: triggers GitHub push.<br>2. On `DEPLOY` slot: **ARMS** deployment with 5-second countdown timer. |
| **Hold Cancel** | Release before $2000\text{ms}$ or drift $> 15\text{px}$ | Cancels action trigger and clears hold progress indicator. |

---

## 🎨 320x240 Display Layout & Partial Redraw Architecture

```
+-------------------------------------------------------------------+ (y=0)
| 12:00 [Clock]              [o] [o] [*] [o]             [!] ||||   | Status Bar (h=20)
+-------------------------------------------------------------------+ (y=20)
|                                                                   |
|                             [ MASCOT ]                            | y=26..74 (48x48)
|                         (Happy/Sleep/Panic)                       |
|                                                                   |
|      (🌿 Tree)         Core API  (• uncommit)                     | y=88..104 (Name <= 14ch)
|                           (🔥 14 streak)                          | y=112..124
|                                                                   |
|                 [🐷]  $78/mo   [⚠️ spike]  [👻 zombie]             | y=134..150
|                 [===========================--] (Budget Track)     | y=156..160
|                                                                   |
|                         •   •   •   •   •                         | y=172..178 (Deploy Strip)
|                                                                   |
+-------------------------------------------------------------------+ (y=196)
|   +-----------------------+       +---------------------------+   | Action Bar (h=44)
|   |   (⎇ Branch Icon)     |       |   (🚀 Rocket Icon)        |   | y=202..234
|   +-----------------------+       +---------------------------+   |
+-------------------------------------------------------------------+ (y=240)
```

### Hardware Constraints & Strict Compliance

1. **Max 5 Text Strings**:
   - `String 1`: Status Bar Clock (`"12:00"`).
   - `String 2`: Project Name (`"Core API"`, max 14 characters).
   - `String 3`: Streak count (`"14"`).
   - `String 4`: Monthly Cost (`"$78/mo"` or `"--"` with stale mark).
   - `String 5`: Reserved / Zero slot strings (action slots use pixel-art icon glyphs).
2. **Max 48 Primitives Ceiling**:
   - Status bar: 1 bg rect + 1 border line + 4 indicator pips + 4 signal bars = 10 primitives.
   - Center mascot: 1 draw call = 1 primitive.
   - Project row: 1 text string + 1 tree sprite + 1 uncommitted dot + 1 flame sprite + 1 streak text = 5 primitives.
   - Financial meter: 1 piggy sprite + 1 cost string + 1 budget track + 1 budget fill = 4 primitives.
   - 5-dot deploy strip: 5 status dots = 5 primitives.
   - Action bar: 1 bg rect + 1 top border line + 2 slot fills + 2 slot borders + 2 icons + 1 progress ring = 9 primitives.
   - **Total**: 34 primitives ($\le 48$ ✅).
3. **Night Mode 8-Color Palette**:
   - Hardware PWM backlight dimming (duty cycle 65 / ~25% brightness).
   - Palette remapping strictly within the fixed 8-color table (`NIGHT_PALETTE[8]`). Zero alpha channels, zero blurring.

---

## 📦 Directory Structure

```
firmware/
├── platformio.ini               # PlatformIO board & library configuration
└── src/
    ├── config.h                 # Pinouts, dimensions, timing thresholds & buffer limits
    ├── mascot_sprites.h         # Pre-compiled RGB565 sprites (mascots, piggies, trees, icons)
    ├── gesture_recognizer.h     # Touch gesture recognizer header
    ├── gesture_recognizer.cpp   # Swipe, tap, and 2s hold detection logic
    ├── touch_controller.h       # XPT2046 touch reading & coordinate mapping
    ├── touch_controller.cpp     # SPI touch reading & calibration
    ├── nvs_storage.h            # NVS Preferences storage header
    ├── nvs_storage.cpp          # Non-volatile token & network storage
    ├── display_renderer.h       # TFT_eSPI rendering engine header
    ├── display_renderer.cpp     # Partial redraw & layout implementation
    ├── network_client.h         # WiFi & WebSocket client header
    ├── network_client.cpp       # JSON envelope deserialization & protocol messaging
    └── main.cpp                 # Arduino setup() and loop() orchestration
```

---

## ⚡ Flashing & Running Guide

### 1. PlatformIO CLI Flashing

Connect the ESP32 board via USB, then run:

```bash
cd firmware
pio run --target upload
```

### 2. Monitoring Serial Output (115200 Baud)

```bash
pio device monitor -b 115200
```

On first boot without a stored token:
1. The display shows the 6-digit pairing code (e.g. `849201`) with `"PAIRING REQUIRED"`.
2. Open the local dashboard at `http://127.0.0.1:5001` and approve the code.
3. The backend returns the token, the ESP32 saves it to NVS `Preferences`, connects to `/ws/device`, and renders the live project telemetry.
