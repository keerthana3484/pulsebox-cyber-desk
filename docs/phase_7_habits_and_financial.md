# PulseBox Desk — Phase 7: Habits & Financial Features Specification

**Status:** Done  
**Specification:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md)  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 7  
**Target Hardware Constraints:** 320x240 SPI TFT display, $\le 5$ text strings, $\le 48$ primitives ceiling, Touchscreen-only (swipe, tap, 2s hold).

---

## ⚡ Overview of Phase 7 Deliverables

Phase 7 brings developer motivation visuals, cloud cost intelligence, and ambient power-saving modes to the physical 320x240 desktop display:

1. **Commit Streak Flame**: Visual flame glyph scaling across 4 tiers with consecutive active days in `Asia/Kolkata` time.
2. **Piggy-Bank Budget Meter**: Graphical meter comparing actual AWS spend against configured monthly budget with color-coded warning bands (<80% green, 80-100% amber, >100% red).
3. **5-Dot Deploy History Strip**: 5 status dots representing outcomes of the last 5 deployment runs (green success, red failure, slate no-data).
4. **Cost Spike Alert**: Flashing alert banner/glyph when daily spend velocity exceeds standard deviation or jumps abruptly.
5. **Forgotten-Resource Warning**: Indicator when orphaned cloud infrastructure incurs non-zero spend with zero commit/deploy activity.
6. **Late-Night Dim Mode**: Time-based display backlight dimming and palette softening during night hours (22:00 to 06:00).
7. **"Last Deployed" Tree**: Glanceable hierarchy showing commit hash, branch name, and relative deploy age.

---

## 📐 320x240 Physical Layout Sketch & Pixel Grid

```
+-----------------------------------------------------------------------+ (y=0)
| 12:00                   [o] [o] [*] [o]                       |||| !  | Status Bar (h=20)
+-----------------------------------------------------------------------+ (y=20)
|                                                                       |
|                             [ MASCOT ]                                | y=26..90
|                              (64x64)                                  | (Happy/Cautious/Panic/Dim)
|                                                                       |
|                    (🔥 T3)   Core API   (• uncommitted)              | y=96..112
|                                                                       | (Name max 14ch)
|                         🌿 main@3f8a · 2h ago                         | y=118..128
|                                                                       | (Last Deployed)
|              [🐷]  $78 / $120/mo   [⚠️ spike]  [👻 orphan]             | y=138..150
|              [======================--------] (65% Budget)            | y=156..160
|                                                                       |
|                          •   •   •   •   •                            | y=172..176
|                     (5-Dot Deploy History Strip)                      |
|                                                                       |
+-----------------------------------------------------------------------+ (y=196)
|   +-----------------------+       +-------------------------------+   | Action Bar (h=44)
|   |   PUSH                |       |   DEPLOY                      |   | y=202..234
|   +-----------------------+       +-------------------------------+   |
+-----------------------------------------------------------------------+ (y=240)
```

---

## 🧮 Hardware Budget Accounting

Every screen render MUST strictly adhere to the physical hardware limits:

### 1. Text String Budget ($\le 5$ strings)

| Slot | String Description | Example | String Count |
|---|---|---|---|
| **Text 1** | Status Bar Clock | `"12:00"` | 1 |
| **Text 2** | Project Name | `"Core API"` (max 14 chars) | 1 |
| **Text 3** | Last Deployed Branch & Age | `"main@3f8a · 2h"` | 1 |
| **Text 4** | Monthly Cost & Budget | `"$78/mo"` | 1 |
| **Text 5** | Action Slot Label (or icon-based) | `"PUSH"` / `"DEPLOY"` | 1 (or 0 if action icons used) |
| **TOTAL** | | | **4 to 5 strings** ($\le 5$ ✅) |

> [!NOTE]
> For `GITHUB_AWS` cards with two action slots, the action slots can either:
> 1. Use high-contrast pixel icons (Git branch icon for PUSH, Rocket icon for DEPLOY) requiring **0 text strings**, leaving Text 3 free for the Last Deployed summary.
> 2. Or, if text labels `"PUSH"` and `"DEPLOY"` are rendered (2 strings), the Last Deployed row renders commit hash as a sprite glyph or activates on tap, maintaining strictly $\le 5$ strings.

### 2. Primitive Operations Ceiling ($\le 48$ primitives)

| Component | Rendering Primitives | Count |
|---|---|---|
| Status Bar | 1 bg rect + 1 border line + 4 pips + 4 signal bars | 10 |
| Center Mascot | 1 `drawSprite` call | 1 |
| Project Identity | 1 text string + 1 streak flame sprite + 1 uncommitted dot | 3 |
| Last Deployed Row | 1 branch icon sprite + 1 text string | 2 |
| Financial Meter | 1 piggy sprite + 1 cost text + 1 budget track + 1 budget fill + 1 warning glyph | 5 |
| 5-Dot Deploy Strip | 5 `fillRect` dots | 5 |
| Action Bar | 1 bg rect + 1 top border line + 2 slot backgrounds + 8 border rects + 2 icons/labels | 14 |
| **Total Primitives** | | **40 primitives** ($\le 48$ ✅) |

---

## 🎨 Feature Specifications

### 1. Commit Streak Flame
- **Logic**: Sourced from author-filtered commit streak in `Asia/Kolkata` midnight-to-midnight calendar days.
- **Visual Tiers**:
  - `streak == 0`: Dormant (no sprite or dim grey outline).
  - `1 <= streak <= 3`: Tier 1 Spark (8x8 pixel ember in `#f59e0b`).
  - `4 <= streak <= 7`: Tier 2 Active Flame (8x8 pixel flame in `#f97316`).
  - `8 <= streak <= 14`: Tier 3 Blazing Fire (8x8 pixel flame in `#ef4444` with gold core `#facc15`).
  - `streak >= 15`: Tier 4 Legendary Inferno (8x8 animated flame with blue plasma core `#38bdf8`).

### 2. Piggy-Bank Budget Meter
- **Logic**: Evaluates `monthly_cost` against `monthly_budget`.
- **Visuals**:
  - 8x8 Piggy-bank sprite at `(startX, 140)`.
  - Horizontal progress bar `(90, 156, 140, 4)`:
    * Ratio: $\min(1.0, \text{cost} / \text{budget})$.
    * Safe ($< 80\%$): Green `#22c55e`.
    * Warning ($80\% - 100\%$): Amber `#f59e0b`.
    * Exceeded ($> 100\%$): Red `#ef4444`.

### 3. Cost Spike Alert
- **Logic**: Backend calculates daily cost derivative $\Delta_{\text{cost}} > \mu + 2\sigma$.
- **Visuals**: Flashing 8x8 lightning bolt / spike sprite next to cost text and a 2px pulsating amber accent banner on the top border.

### 4. Forgotten-Resource Warning
- **Logic**: Flagged when `monthly_cost > 0` and repository has been inactive (zero commits and zero deploys for $> 14$ days).
- **Visuals**: 8x8 cobweb / ghost pixel sprite (`#94a3b8`) indicating orphaned cloud resources burning budget.

### 5. Late-Night Dim Mode
- **Logic**: Activated between 22:00 and 06:00 local time.
- **Visuals**:
  - Palette softening: Reduces saturation and applies a 35% brightness reduction overlay.
  - Mascot transitions to `SLEEPING` state if workstation is idle.
  - Firmware hook: Prepares for hardware PWM backlight duty-cycle dimming.

### 6. "Last Deployed" Tree
- **Logic**: Sourced from latest deployment metadata (`deploy_branch`, `deploy_commit_hash`, `deploy_timestamp`).
- **Visuals**: Pixel branch glyph `🌿` followed by `branch@short_sha · relative_time` (e.g. `main@3f8a · 2h ago`).

---

## 🧪 Test Plan & Validation Criteria

1. **Unit Tests (`test_habits_and_financial.py`)**:
   - Budget calculation and color banding (green, amber, red).
   - Cost spike detection algorithms.
   - Forgotten-resource detection logic.
   - Streak flame tier assignment.
   - Time-based dim mode activation.
2. **Card Budget Verification (`test_simulator.js`)**:
   - Automated check asserting $\le 5$ text strings across all card configurations (`VIEW_ONLY`, `GITHUB_ONLY`, `GITHUB_AWS`).
   - Automated check asserting $\le 48$ primitives ceiling in normal, alert, and armed states.
3. **Headless Screenshot Capture**:
   - High-resolution pixel-art frame captures of all new visual states in `docs/screenshots/`.
