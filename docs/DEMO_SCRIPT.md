# PulseBox Desk — 60-Second Video Demo Script & Shot List (DRAFT — CANNOT BE FILMED YET)

> [!WARNING]
> **DRAFT SCRIPT — CANNOT BE FILMED YET**  
> Under strict project evidence rules, **only** the ILI9341 display, XPT2046 touch gestures (confirmed on hardware by user), and the read-only GitHub check (confirmed on 2026-11-18) are verified.  
> USB serial live telemetry, pairing over USB, Wi-Fi provisioning, touch arm-then-confirm, and the real git push remain **SIMULATED** until real results are reported. This video cannot be filmed until those features are hardware-verified.

---

## 🎬 Video Overview
- **Status**: **DRAFT (Pending Hardware Verification of Serial Data Stream)**
- **Total Duration**: Exactly 60 Seconds
- **Tone**: Pragmatic, developer-focused, maker aesthetic, honest engineering
- **Format**: Split/B-roll alternating between desk hardware macro shots, laptop screen screencasts, and quick jump cuts.

---

## 📋 Shot List & Storyboard

| Timestamp | Visual Framing | On-Screen Action | Voiceover / Audio Script | On-Screen Captions |
|:---:|---|---|---|---|
| **00:00 - 00:07** | **Close-up Macro (4K)**: ESP32 board wired to 2.8" TFT display on desk next to mechanical keyboard. | Microcontroller powers on; 320x240 display lights up instantly ($< 3$s), showing the pixel-art mascot and streak flame. | *"Developer telemetry shouldn't live in 50 background browser tabs. Meet PulseBox—an ambient desktop appliance powered by an ESP32."* | **PulseBox Desk**<br/>Ambient IoT for Developers |
| **00:07 - 00:18** | **Over-the-shoulder Shot**: Developer typing on laptop, glance down at physical screen. | Zoom in on display: Shows project status bar, commit streak, and mood mascot. (Telemetry feed currently simulated until live serial test). | *"At a glance, it shows your live GitHub commit streaks, CI build health, and active pull requests without interrupting your deep flow state."* | **Glanceable Telemetry**<br/>Zero Alt-Tab Distractions |
| **00:18 - 00:30** | **Tight Finger Shot on Touchscreen**: Developer swipes across the physical screen. | Finger swipes horizontally. Screen smoothly transitions between project cards. Touch gestures verified on physical board. | *"No physical buttons. Built on an ILI9341 display and XPT2046 touch controller. A quick horizontal swipe cycles through your monitored repositories."* | **Hardware Touch Interface**<br/>Swipe • Tap • 2s Hold |
| **00:30 - 00:42** | **Split Screen**: Left side shows physical display; right side shows laptop terminal (`verify_github_live.py`). | Terminal runs live GitHub check in Asia/Kolkata timezone against real GitHub API (Integration-Verified). | *"Under the hood, PulseBox syncs with GitHub's live API using a strictly read-only token. Zero write permissions, zero secrets leaked to the hardware."* | **Live GitHub API**<br/>Asia/Kolkata Streak Engine |
| **00:42 - 00:52** | **Laptop Screencast + Hardware**: Local dashboard on port 5001 and local Python gateway. | Developer views the web dashboard and inspects project health. (USB serial live bridge is simulated until hardware test). | *"The appliance communicates with a lightweight local Python gateway. Everything runs locally on your machine with strict localhost isolation."* | **Local Privacy Boundary**<br/>Dual-Port Gateway (5000/5001) |
| **00:52 - 01:00** | **Wide Desk Setup Shot**: Developer takes hands off keyboard, smiling at desk setup. Appliance sits under monitor. | Text overlay with GitHub repo link. PulseBox mascot gives an idle blink animation. | *"Real physical hardware. Clean pixel art under 48 primitives. Check out the open-source architecture on GitHub."* | **Open Source Hardware & Software**<br/>github.com/keerthana3484/pulsebox-cyber-desk |

---

## 🎙️ Spoken Script Word Count & Timing
- Total Words: 135 words (paced at a natural ~135 WPM).
- Background Music: Subtle, low-fi synthwave / chillhop beat with muted bass. Zero harsh alert tones.

