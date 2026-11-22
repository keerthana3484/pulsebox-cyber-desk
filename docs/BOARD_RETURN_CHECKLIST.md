# PulseBox Desk — Board Return Hardware Bringup Checklist 📟⚡
> **Physical Hardware Execution Script for ESP32 (ESP32-D0WD-V3) + 320×240 ILI9341 TFT + XPT2046 Resistive Touch**  
> **Status:** Stage 2 Hardware Verification Script  
> **Operating System:** Windows (PowerShell)  
> **Target Port:** `COM3` (115200 baud)  

All steps in this checklist require physical hardware and must be executed in order. Do not skip steps. Keep `USE_MOCKS=true` in `.env`. Never commit secrets or push to remote branches during these runs.

---

## Pre-Flight Hardware Setup Checklist
Before starting, ensure the 30-pin ESP32 DevKit is wired to the 2.8"/3.2" SPI TFT display module:
- **Display SPI (VSPI)**: `MOSI` -> GPIO 23, `MISO` -> GPIO 19, `SCLK` -> GPIO 18, `CS` -> GPIO 5, `DC` -> GPIO 2, `RST` -> GPIO 4, `BL` -> GPIO 15.
- **Touch SPI (XPT2046)**: `T_DIN` -> GPIO 23, `T_DO` -> GPIO 19, `T_CLK` -> GPIO 18, `T_CS` -> GPIO 21, `T_IRQ` -> GPIO 22.
- **Power**: `VCC` -> 5V / 3.3V (per board jumper), `GND` -> ESP32 GND.

---

## Step A: Free COM3, Flash Firmware, and Confirm Boot Log
**Requirement Tag:** `[Hardware-Required: ESP32 Board connected via USB]`

### 1. PowerShell Command
Free `COM3` from any background Python processes or serial bridges, verify the USB device, compile, and upload PlatformIO firmware:
```powershell
# 1. Terminate any processes holding COM3
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force

# 2. Confirm COM3 presence in Device Manager
Get-PnpDevice -PresentOnly | Where-Object { $_.FriendlyName -match 'COM3|CP210|CH340|USB-to-UART' }

# 3. Flash production firmware to ESP32
pio run -d firmware -e esp32dev --target upload

# 4. Open serial monitor to capture boot sequence
pio device monitor -d firmware --port COM3 --baud 115200
```

### 2. Expected Behavior & Boot Log
- **Screen**: Displays `PulseBox Appliance // ESP32 (ESP32-D0WD-V3)` splash screen with 320×240 resolution.
- **Serial Monitor**:
  ```text
  # [BOOT] PulseBox ESP32 (ESP32-D0WD-V3) Starting...
  # [TFT] ILI9341 320x240 initialized at 40MHz SPI
  # [TOUCH] XPT2046 initialized (CS=21, IRQ=22)
  # [NVS] Preferences storage initialized
  # [SERIAL] JSON lines transport listening at 115200 baud
  # [STATUS] Ready for host handshake
  ```

### 3. What to Paste Back
- Copy and paste the first 15 lines of the serial monitor output after boot.
- Confirm whether the display screen backlight lights up and renders the splash text.

### 4. Troubleshooting Note
- **Error: `AccessDeniedException: COM3 is in use`**: Another terminal, Cura, Arduino IDE, or background serial task has `COM3` open. Run `Get-Process python | Stop-Process -Force` or physically unplug and reconnect the USB cable.
- **Error: `A fatal error occurred: Failed to connect to ESP32`**: Hold the physical `BOOT` (GPIO 0) button on the ESP32 board while PlatformIO displays `Connecting...`, then release once uploading starts. Verify display strapping pins GPIO 2 and GPIO 15 are not pulled high/low externally during boot.

---

## Step B: USB Serial Pairing and NVS Persistence
**Requirement Tag:** `[Hardware-Required: ESP32 + Backend Gateway on USB]`

### 1. PowerShell Command
Start the PulseBox backend in mock mode with serial bridge enabled on `COM3`:
```powershell
# Terminal 1: Launch Backend with Serial Bridge enabled
$env:USE_MOCKS = "true"
$env:SERIAL_ENABLED = "true"
$env:SERIAL_PORT = "COM3"
python backend/app.py
```

### 2. Pairing & Reboot Verification Procedure
1. Observe the ESP32 screen: It transitions to `UNPAIRED DEVICE DETECTED` displaying a large 6-digit PIN (e.g., `849201`).
2. Open your browser to `http://127.0.0.1:5001/` (Localhost Admin Console).
3. Log in with `ADMIN_PASSWORD` from `.env`.
4. Navigate to Device Pairing, enter the 6-digit PIN shown on the screen, and click **Approve Pairing**.
5. Observe the ESP32 screen: It immediately transitions to the carousel view, streaming the 5 initial project cards.
6. Press the physical `EN` (Reset) button on the ESP32 board while the backend remains running.

### 3. Expected Behavior & Log Lines
- **Backend Log**:
  ```text
  [INFO] [serial_bridge] Found ESP32 device on COM3
  [INFO] [serial_bridge] Sent PAIRING_REQUIRED code to device
  [INFO] [admin] Approved pairing code for connection
  [INFO] [serial_bridge] Sent PAIRING_RESULT APPROVED with device token
  [INFO] [serial_bridge] Streaming initial project states...
  ```
- **ESP32 Serial / Screen on Reboot**:
  ```text
  # [BOOT] PulseBox ESP32 Starting...
  # [NVS] Device token found in flash: 9f8a...
  # [SERIAL] Authenticating with stored token...
  # [SERIAL] Authenticated! Resuming live telemetry stream.
  ```
  *The screen immediately resumes project cards without prompting for pairing.*

### 4. What to Paste Back
- Paste the backend log lines showing pairing approval and the subsequent reboot log showing token authentication without re-pairing.

### 5. Troubleshooting Note
- **Re-pairing prompt reappears after reboot**: NVS flash write failed. Ensure the USB cable was not disconnected within 2 seconds of pairing approval. If needed, run `pio run -d firmware -e esp32dev --target erase` and re-flash.

---

## Step C: Live Project Updates via CLI Tool
**Requirement Tag:** `[Hardware-Required: Live Screen Telemetry Observation]`

### 1. PowerShell Command
While the backend and device are running, open a second terminal and trigger dynamic project changes:
```powershell
# 1. Flip Core API status to RED with PANIC mascot mood and $150 cost
python tools/update_mock_project.py --project core-api --status RED --cost 150.00 --mood PANIC

# 2. Wait 5 seconds, observe screen, then restore to GREEN / HAPPY
python tools/update_mock_project.py --project core-api --status GREEN --cost 78.50 --mood HAPPY
```

### 2. Expected Screen Behavior
- **After Command 1**:
  - The background of the active `Core API` card turns dark red (`#991b1b`).
  - The pixel mascot changes from HAPPY to the flailing PANIC animation.
  - The monthly cost updates from `$78.50` to `$150.00`.
- **After Command 2**:
  - The background transitions back to dark green (`#166534`).
  - The mascot returns to the HAPPY bounce animation.
  - The cost restores to `$78.50`.

### 3. What to Paste Back
- Paste the CLI output of both commands and confirm visually that the screen updated within 500ms of each command execution.

### 4. Troubleshooting Note
- **Card does not update on display**: Ensure the carousel is currently focused on `Core API`. If focused on another card, swipe left/right to navigate to `Core API`.

---

## Step D: Touchscreen Push to Sandbox Repo (Arm-Then-Confirm)
**Requirement Tag:** `[Hardware-Required: Physical Touch Gestures + Git Push]`

> [!CAUTION]
> Push operations must touch ONLY `keerthana3484/pulsebox-test-sandbox` on branch `refs/heads/deploy/pulsebox`. Never push to any other repository or branch.

### 1. Pre-Check & Agent Startup
Confirm `agent/config.json` whitelists only `pulsebox-test-sandbox` and enable live execution for this test:
```powershell
# In agent/config.json, ensure:
# "dry_run": false
# "projects": { "pulsebox-test-sandbox": { ... } }

# Terminal 2: Start Laptop Agent Daemon
python agent/agent.py --config agent/config.json
```

### 2. Test Execution Order

#### Sub-test D.1: Real Push (Tap to Arm, Hold 2.0s to Confirm)
1. Swipe on the touchscreen until the `test-sandbox` card is active.
2. **Tap** the `PUSH` slot on the bottom bar:
   - State turns `ARMED`. An orange progress countdown bar appears with a 5000ms countdown.
3. While `ARMED`, **press and hold** the `PUSH` slot firmly for 2.0 seconds:
   - Progress ring fills. At 2.0s, the state shifts to `DISPATCHING` -> `IN_PROGRESS` (blue spinner) -> `SUCCESS` (green banner).
4. Verify remote ref via PowerShell:
   ```powershell
   & 'C:\Program Files\Git\cmd\git.exe' -C "$HOME\Desktop\pulsebox-test-sandbox" ls-remote origin refs/heads/deploy/pulsebox
   & 'C:\Program Files\Git\cmd\git.exe' -C "$HOME\Desktop\pulsebox-test-sandbox" ls-remote origin refs/heads/main
   ```
   *Expected: `deploy/pulsebox` matches local HEAD sha `6d610cb...`. `main` remains untouched.*

#### Sub-test D.2: 5-Second Arm Timeout Expiration
1. **Tap** the `PUSH` slot again to enter `ARMED`.
2. Do **not** touch the screen for 6 seconds.
3. Observe: The countdown bar expires and the screen automatically reverts to `IDLE`. No push is dispatched.

#### Sub-test D.3: Disconnect Isolation while Armed
1. **Tap** the `PUSH` slot to enter `ARMED`.
2. Immediately **unplug** the USB cable while the countdown bar is visible.
3. Plug the USB cable back in.
4. Observe: The device boots directly to `IDLE` with the `action_id` purged. No stale confirm is executed.

### 3. Cleanup Requirement
Immediately restore `"dry_run": true` in `agent/config.json`:
```powershell
(Get-Content agent/config.json) -replace '"dry_run": false', '"dry_run": true' | Set-Content agent/config.json
```

### 4. What to Paste Back
- Output of `git ls-remote origin refs/heads/deploy/pulsebox`.
- Confirmation that `refs/heads/main` sha was untouched.
- Confirmation that Sub-test D.2 cleanly timed out and Sub-test D.3 purged the stale action ID.
- Confirmation that `dry_run` is restored to `true`.

### 5. Troubleshooting Note
- **Touch drift / Tap not registering**: Ensure touch wiring is firm: `T_CS` on GPIO 21, `T_IRQ` on GPIO 22. Press firmly using a stylus or fingernail on the resistive digitizer.
- **Push rejected**: Confirm agent daemon is running and shows `Agent is ONLINE` in the backend console.

---

## Step E: Wi-Fi Provisioning, Firewall, & Standalone Charger Run
**Requirement Tag:** `[Hardware-Required: SoftAP + Phone Charger Wi-Fi Run]`

### 1. Trigger Wi-Fi Provisioning Mode
Erase Wi-Fi credentials from NVS to trigger the SoftAP captive portal:
```powershell
# Hold the touch screen while rebooting, or run the erase helper:
pio run -d firmware -e esp32dev --target erase
pio run -d firmware -e esp32dev --target upload
```

### 2. Provisioning Steps
1. The ESP32 boots and displays:
   - **Title**: `PulseBox Wi-Fi Setup`
   - **SSID**: `PulseBox-Setup`
   - **WPA2 PIN**: Randomly generated 8-digit PIN displayed on screen (e.g., `59182304`).
   - **IP**: `192.168.4.1`
2. Connect your smartphone or laptop Wi-Fi to the `PulseBox-Setup` network using the displayed 8-digit PIN.
3. Open `http://192.168.4.1/` in your browser.
4. Enter your home 2.4 GHz Wi-Fi SSID, password, and laptop LAN IP (e.g., `192.168.1.50`). Click **Save & Connect**.

### 3. Windows Firewall Configuration
Add an inbound rule so the ESP32 can connect to the device gateway on port 5000 over your local LAN:
```powershell
New-NetFirewallRule -DisplayName "PulseBox Device Gateway" -Direction Inbound -LocalPort 5000 -Protocol TCP -Action Allow -Profile Private
```

### 4. Standalone Phone Charger Operation
1. Unplug the ESP32 USB cable from your computer.
2. Plug the USB cable into a standard 5V USB wall adapter (phone charger) across the room.
3. Observe: The device boots independently, connects to Wi-Fi, resolves the backend, and displays the live project telemetry cards over the air!

### 5. Backend Restart Recovery Test
1. In the backend terminal, press `Ctrl+C` to stop the backend.
2. Observe ESP32 screen: A yellow flashing `!` indicator appears in the header (backend unreachable).
3. Restart the backend: `python backend/app.py`.
4. Observe ESP32 screen: Within 5 seconds, the yellow `!` disappears and telemetry resumes streaming automatically.

### 6. What to Paste Back
- The randomly generated WPA2 PIN displayed during provisioning.
- Confirmation of successful connection to the local 2.4 GHz Wi-Fi network.
- Confirmation of standalone phone charger operation and backend restart recovery.

### 7. Troubleshooting Note
- **SoftAP not visible**: ESP32 operates strictly on 2.4 GHz. Ensure your provisioning device supports 2.4 GHz 802.11 b/g/n.
- **Backend unreachable over Wi-Fi**: Verify your PC's active network connection is set to "Private" in Windows Network settings, matching the firewall rule.

---

## Step F: 30-Minute Soak Test with Free Heap Telemetry
**Requirement Tag:** `[Hardware-Required: 30-Minute Continuous Operation]`

### 1. PowerShell Command
Run the backend with serial disabled so the ESP32 connects over Wi-Fi while `COM3` is dedicated to monitoring heap telemetry:
```powershell
# Terminal 1: Backend in Wi-Fi-only mode (Serial bridge disabled)
$env:USE_MOCKS = "true"
$env:SERIAL_ENABLED = "false"
python backend/app.py

# Terminal 2: Serial Monitor logging to soak_test.log
pio device monitor -d firmware --port COM3 --baud 115200 | Tee-Object -FilePath "docs/soak_test.log"
```

### 2. Soak Execution & Monitoring
Leave the device running continuously for 30 minutes with live carousel updates. Every 60 seconds, the firmware outputs memory telemetry:
```text
# [SOAK] uptime=60s, free_heap=184232 B, min_free_heap=172900 B, fps=28.4
# [SOAK] uptime=600s, free_heap=184120 B, min_free_heap=172850 B, fps=28.3
# [SOAK] uptime=1200s, free_heap=184100 B, min_free_heap=172850 B, fps=28.4
# [SOAK] uptime=1800s, free_heap=184100 B, min_free_heap=172850 B, fps=28.4
```

### 3. What to Paste Back
- Extract and paste the 5 telemetry lines at $t = 0\text{m}$, $5\text{m}$, $15\text{m}$, $25\text{m}$, and $30\text{m}$.
- Confirm that `min_free_heap` remained above 60 KB throughout the test without monotonic memory decay.

### 4. Troubleshooting Note
- **Reboot during soak test**: If a crash occurs, PlatformIO device monitor will print a backtrace (`Guru Meditation Error: Core 1 panic'ed`). Run `pio run -d firmware -t backtrace` to decode the faulting line.

---

## Step G: Photo & Video Shot List for Final Demo
**Requirement Tag:** `[Hardware-Required: Media Capture]`

Capture only the features that successfully passed physical execution:

| Shot # | Type | Duration | Subject / Framing | Target Content |
|:---:|:---:|:---:|---|---|
| **1** | Macro Photo | — | Close-up 45° angle of ESP32 (ESP32-D0WD-V3) + ILI9341 display on desk | Clear view of `Core API` nominal card with pixel mascot, streak flame, and 5-dot deploy strip. |
| **2** | Video | 5s | Top-down view of hand swiping screen | Smooth carousel swipe navigation transitioning across project cards. |
| **3** | Video | 8s | Close-up of touch action on `test-sandbox` card | Tap `PUSH` slot (orange countdown bar), hold 2s (blue spinner -> green check). |
| **4** | Photo | — | Wide angle of appliance on desk | Device powered solely by USB phone charger from wall outlet (zero PC cables). |
| **5** | Screenshot | — | Split view: Browser GitHub commit history + Terminal | Browser showing commit landing on `deploy/pulsebox` on `pulsebox-test-sandbox`. |

---

## Final Verification Checklist Signoff

- [ ] Step A: Flash and boot sequence confirmed on ESP32-D0WD-V3
- [ ] Step B: USB serial pairing and reboot NVS token persistence verified
- [ ] Step C: Live CLI status and mascot mood updates verified on screen
- [ ] Step D: Arm-then-confirm push verified on `pulsebox-test-sandbox` (`refs/heads/deploy/pulsebox`)
- [ ] Step D: 5s arm timeout and USB disconnect auto-disarm verified
- [ ] Step D: `dry_run` verified restored to `true`
- [ ] Step E: Wi-Fi SoftAP provisioning, firewall rule, and standalone charger run verified
- [ ] Step F: 30-minute soak test completed with stable heap (> 60 KB free)
- [ ] Step G: Photo and video shot list captured
