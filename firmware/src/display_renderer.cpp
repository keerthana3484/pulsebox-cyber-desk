#include "display_renderer.h"
#include "palette.h"

#define C_BG_STATUSBAR  C_VOID_OBSIDIAN
#define C_BG_ACTIONBAR  C_VOID_OBSIDIAN
#define C_BORDER_DARK   C_VAULT_SLATE
#define C_TEXT_MUTED    C_STONE_ASH
#define C_TEXT_WHITE    C_PARCHMENT
#define C_TEXT_RED      C_HEARTH_RED

#define C_STATUS_GREEN  C_FAIRY_MOSS
#define C_STATUS_AMBER  C_VAULT_GOLD
#define C_STATUS_RED    C_HEARTH_RED
#define C_STATUS_NO_CI  C_VAULT_SLATE

#define C_SIGNAL_ACTIVE C_PARCHMENT
#define C_SIGNAL_INACT  C_STONE_ASH
#define C_PIP_ACTIVE    C_RUNIC_CYAN
#define C_PIP_INACTIVE  C_STONE_ASH

#define C_GIT_BORDER    C_RUNIC_CYAN
#define C_GIT_FILL      C_VAULT_SLATE
#define C_GIT_FOCUS     C_RUNIC_CYAN
#define C_AWS_BORDER    C_VAULT_GOLD
#define C_AWS_FILL      C_VAULT_SLATE
#define C_AWS_FOCUS     C_VAULT_GOLD
#define C_LOCK          C_STONE_ASH

#define C_ARMED_BG      C_HEARTH_RED
#define C_ARMED_BORDER  C_VAULT_GOLD
#define C_ARMED_FLASH   C_HEARTH_RED
#define C_SPINNER       C_RUNIC_CYAN
#define C_SUCCESS_BG    C_FAIRY_MOSS
#define C_SUCCESS_BORD  C_PARCHMENT
#define C_FAILED_BG     C_HEARTH_RED
#define C_FAILED_BORD   C_PARCHMENT

#define C_DEPLOY_SUCC   C_FAIRY_MOSS
#define C_DEPLOY_FAIL   C_HEARTH_RED
#define C_DEPLOY_NODATA C_STONE_ASH

#define C_ALERT_SPIKE   C_VAULT_GOLD
#define C_ALERT_ZOMBIE  C_HEARTH_RED
#define C_PROGRESS_RING C_VAULT_GOLD

// Night Mode 8-color fixed palette table
static const uint16_t NIGHT_PALETTE[8] = {
    C_BLACK,         // 0: Deep black (0x0000)
    C_VOID_OBSIDIAN, // 1: Dark card body (0x0882)
    C_VAULT_SLATE,   // 2: Dark border (0x1926)
    C_STONE_ASH,     // 3: Dim text / inactive (0x63B1)
    C_RUNIC_CYAN,    // 4: Dim cyan (0x3DFF)
    C_FAIRY_MOSS,    // 5: Dim green (0x262B)
    C_VAULT_GOLD,    // 6: Dim amber (0xF4E1)
    C_HEARTH_RED     // 7: Dim red (0xEA28)
};

// Render timing profiler macro (active only when DISPLAY_TIMING_LOG=1)
#if defined(ARDUINO) && (DISPLAY_TIMING_LOG)
#define TIMING_START() unsigned long startUs = micros()
#define TIMING_LOG(tag) LOG_DEBUG("[DisplayTiming] " tag ": %lu us", micros() - startUs)
#else
#define TIMING_START() ((void)0)
#define TIMING_LOG(tag) ((void)0)
#endif

DisplayRenderer::DisplayRenderer(TFT_eSPI& display)
    : tft(display), isNightMode(false) {
}

void DisplayRenderer::begin() {
    tft.init();
    tft.setRotation(1); // Landscape 320x240
    tft.fillScreen(C_BLACK);
}

void DisplayRenderer::setNightMode(bool night) {
    isNightMode = night;
}

uint16_t DisplayRenderer::mapColor(uint16_t dayColor, bool nightMode) {
    if (!nightMode) return dayColor;
    if (dayColor == C_BLACK) return NIGHT_PALETTE[0];
    if (dayColor == C_BG_STATUSBAR || dayColor == C_BG_ACTIONBAR || dayColor == C_VOID_OBSIDIAN) return NIGHT_PALETTE[1];
    if (dayColor == C_BORDER_DARK || dayColor == C_VAULT_SLATE) return NIGHT_PALETTE[2];
    if (dayColor == C_TEXT_MUTED || dayColor == C_SIGNAL_INACT || dayColor == C_STONE_ASH) return NIGHT_PALETTE[3];
    if (dayColor == C_GIT_FILL || dayColor == C_GIT_BORDER || dayColor == C_PIP_ACTIVE || dayColor == C_RUNIC_CYAN) return NIGHT_PALETTE[4];
    if (dayColor == C_STATUS_GREEN || dayColor == C_DEPLOY_SUCC || dayColor == C_FAIRY_MOSS) return NIGHT_PALETTE[5];
    if (dayColor == C_STATUS_AMBER || dayColor == C_ALERT_SPIKE || dayColor == C_VAULT_GOLD) return NIGHT_PALETTE[6];
    if (dayColor == C_STATUS_RED || dayColor == C_DEPLOY_FAIL || dayColor == C_TEXT_RED || dayColor == C_HEARTH_RED) return NIGHT_PALETTE[7];
    return NIGHT_PALETTE[3];
}

void DisplayRenderer::draw8x8Sprite(int16_t x, int16_t y, const uint16_t* spriteData, int scale, uint16_t tintColor) {
    for (int r = 0; r < 8; r++) {
        for (int c = 0; c < 8; c++) {
            uint16_t color = spriteData[r * 8 + c];
            if (color != 0x0000) {
                uint16_t drawColor = tintColor ? tintColor : color;
                if (scale == 1) {
                    tft.drawPixel(x + c, y + r, drawColor);
                } else {
                    tft.fillRect(x + c * scale, y + r * scale, scale, scale, drawColor);
                }
            }
        }
    }
}

void DisplayRenderer::drawMascotSprite(int16_t x, int16_t y, const String& mood, int animTick, bool nightMode) {
    const uint16_t* sprite = nullptr;
    int frame = animTick % 2;

    if (nightMode) {
        sprite = (frame == 0) ? mascot_sleeping_frame0 : mascot_sleeping_frame1;
    } else if (mood == "CAUTIOUS") {
        sprite = (frame == 0) ? mascot_cautious_frame0 : mascot_cautious_frame1;
    } else if (mood == "PANIC") {
        sprite = (frame == 0) ? mascot_panic_frame0 : mascot_panic_frame1;
    } else if (mood == "SLEEPING") {
        sprite = (frame == 0) ? mascot_sleeping_frame0 : mascot_sleeping_frame1;
    } else { // HAPPY
        sprite = (frame == 0) ? mascot_happy_frame0 : mascot_happy_frame1;
    }

    uint16_t bg = nightMode ? NIGHT_PALETTE[0] : C_BG_STATUSBAR;
    tft.drawFastHLine(x, y - 1, 48, bg);
    tft.drawFastHLine(x, y + 48, 48, bg);

    int scale = 3; // 16x16 -> 48x48
    for (int r = 0; r < 16; r++) {
        for (int c = 0; c < 16; c++) {
            uint16_t color = sprite[r * 16 + c];
            if (color != 0x0000) {
                tft.fillRect(x + c * scale, y + r * scale, scale, scale, mapColor(color, nightMode));
            } else {
                tft.fillRect(x + c * scale, y + r * scale, scale, scale, bg);
            }
        }
    }
}

void DisplayRenderer::drawLargeDigit(int16_t x, int16_t y, char digit, uint16_t color, int scale) {
    static const uint8_t digits[10][5] = {
        {0x7C, 0x82, 0x82, 0x82, 0x7C}, // 0
        {0x00, 0x42, 0xFE, 0x02, 0x00}, // 1
        {0x46, 0x8A, 0x92, 0x92, 0x62}, // 2
        {0x84, 0x82, 0x92, 0xB2, 0xCC}, // 3
        {0x18, 0x28, 0x48, 0xFE, 0x08}, // 4
        {0xE4, 0xA2, 0xA2, 0xA2, 0x9C}, // 5
        {0x3C, 0x52, 0x92, 0x92, 0x0C}, // 6
        {0x80, 0x8E, 0x90, 0xA0, 0xC0}, // 7
        {0x6C, 0x92, 0x92, 0x92, 0x6C}, // 8
        {0x60, 0x92, 0x92, 0x94, 0x78}  // 9
    };

    int d = digit - '0';
    if (d < 0 || d > 9) return;

    for (int col = 0; col < 5; col++) {
        uint8_t line = digits[d][col];
        for (int row = 0; row < 8; row++) {
            if (line & (1 << row)) {
                tft.fillRect(x + col * scale, y + row * scale, scale, scale, color);
            }
        }
    }
}

void DisplayRenderer::drawSignalBars(int16_t x, int16_t y, int rssi, bool nightMode) {
    int bars = 1;
    if (rssi > -60) bars = 4;
    else if (rssi > -70) bars = 3;
    else if (rssi > -80) bars = 2;

    for (int i = 0; i < 4; i++) {
        int h = (i + 1) * 3;
        uint16_t color = (i < bars) ? mapColor(C_SIGNAL_ACTIVE, nightMode) : mapColor(C_SIGNAL_INACT, nightMode);
        tft.fillRect(x + i * 4, y + (12 - h), 3, h, color);
    }
}

void DisplayRenderer::drawTransportIcon(int16_t x, int16_t y, int transport, bool nightMode) {
    uint16_t col = mapColor(C_PIP_ACTIVE, nightMode);
    if (transport == 2) { // TRANSPORT_SERIAL
        // Tiny USB plug icon (5x5 body + 2 prongs)
        tft.fillRect(x + 1, y + 3, 5, 5, col);
        tft.fillRect(x + 1, y, 1, 3, col);
        tft.fillRect(x + 5, y, 1, 3, col);
    } else if (transport == 1) { // TRANSPORT_WIFI
        // Tiny link glyph
        tft.fillRect(x + 1, y + 2, 2, 2, col);
        tft.fillRect(x + 4, y + 5, 2, 2, col);
        tft.drawLine(x + 2, y + 3, x + 4, y + 5, col);
    }
}

void DisplayRenderer::drawProgressRing(int16_t cx, int16_t cy, int16_t radius, float progress, uint16_t color) {
    int totalDots = 12;
    int activeDots = (int)(progress * totalDots);
    for (int i = 0; i < totalDots; i++) {
        float angle = ((float)i / totalDots) * 2.0f * 3.14159f - 1.57079f;
        int16_t px = cx + (int16_t)(cosf(angle) * radius);
        int16_t py = cy + (int16_t)(sinf(angle) * radius);
        if (i <= activeDots) {
            tft.fillRect(px - 1, py - 1, 3, 3, color);
        }
    }
}

void DisplayRenderer::renderPairingScreen(const String& code) {
    TIMING_START();
    tft.fillScreen(C_VOID_OBSIDIAN);

    tft.setTextColor(C_PARCHMENT, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    tft.drawString("PAIRING REQUIRED", SCREEN_WIDTH / 2, 24, 2);

    tft.drawLine(40, 48, 280, 48, C_VAULT_SLATE);

    // Cautious mascot waiting in the stone vault
    drawMascotSprite(136, 56, "CAUTIOUS", 0, false);

    tft.setTextColor(C_STONE_ASH, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    tft.drawString("ENTER CODE ON DASHBOARD", SCREEN_WIDTH / 2, 116, 1);

    // 6-digit blocky code in stone vault tiles (real PIN from backend)
    int digitScale = 3;
    int digitW = 5 * digitScale;
    int gap = 10;
    int totalW = 6 * (digitW + 8) + 5 * gap;
    int startX = (SCREEN_WIDTH - totalW) / 2;

    String cStr = code;
    while (cStr.length() < 6) cStr = "0" + cStr;

    for (int i = 0; i < 6; i++) {
        int tileX = startX + i * (digitW + 8 + gap);
        tft.fillRect(tileX, 138, digitW + 8, 30, C_VAULT_SLATE);
        tft.drawRect(tileX, 138, digitW + 8, 30, C_RUNIC_CYAN);
        drawLargeDigit(tileX + 4, 142, cStr[i], C_PARCHMENT, digitScale);
    }

    tft.setTextColor(C_RUNIC_CYAN, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    tft.drawString("pulsebox.local:5000", SCREEN_WIDTH / 2, 204, 2);
    TIMING_LOG("renderPairingScreen");
}

void DisplayRenderer::renderOfflineScreen(const String& statusText, const String& detailText, int wifiRssi, bool nightMode) {
    TIMING_START();
    uint16_t bg = nightMode ? NIGHT_PALETTE[0] : C_VOID_OBSIDIAN;
    tft.fillScreen(bg);

    // Text String 1: "OFFLINE"
    tft.setTextColor(mapColor(C_HEARTH_RED, nightMode), bg);
    tft.setTextDatum(TC_DATUM);
    tft.drawString("OFFLINE", SCREEN_WIDTH / 2, 24, 2);

    tft.drawLine(40, 48, 280, 48, mapColor(C_VAULT_SLATE, nightMode));

    // Sleeping mascot sprite
    drawMascotSprite(136, 56, "SLEEPING", 0, nightMode);

    // Text String 2: Status
    tft.setTextColor(mapColor(C_PARCHMENT, nightMode), bg);
    tft.setTextDatum(TC_DATUM);
    tft.drawString(statusText.length() > 0 ? statusText : "RECONNECTING", SCREEN_WIDTH / 2, 116, 1);

    // Text String 3: Host / port detail
    tft.setTextColor(mapColor(C_STONE_ASH, nightMode), bg);
    tft.setTextDatum(TC_DATUM);
    tft.drawString(detailText.length() > 0 ? detailText : "pulsebox.local:5000", SCREEN_WIDTH / 2, 140, 2);

    // Flatline pulse line in offline screen
    uint16_t ashCol = mapColor(C_STONE_ASH, nightMode);
    tft.drawFastHLine(110, 180, 100, ashCol);

    // Signal Bars
    drawSignalBars(SCREEN_WIDTH - 28, 4, wifiRssi, nightMode);
    TIMING_LOG("renderOfflineScreen");
}

void DisplayRenderer::renderProvisioningScreen(const String& apName, const String& apPass, const String& ipStr) {
    TIMING_START();
    tft.fillScreen(C_VOID_OBSIDIAN);

    // Text String 1: Real AP Name
    tft.setTextColor(C_PARCHMENT, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    tft.drawString(apName, SCREEN_WIDTH / 2, 20, 2);

    tft.drawLine(40, 42, 280, 42, C_VAULT_SLATE);

    // Voxel Radio Beacon Tower
    int16_t cx = SCREEN_WIDTH / 2;
    int16_t cy = 80;
    tft.fillRect(cx - 2, cy, 4, 20, C_STONE_ASH);
    tft.fillRect(cx - 6, cy + 18, 12, 4, C_VAULT_SLATE);
    tft.drawCircle(cx, cy - 2, 4, C_RUNIC_CYAN);
    tft.drawCircle(cx, cy - 2, 12, C_RUNIC_CYAN);
    tft.drawCircle(cx, cy - 2, 20, C_RUNIC_CYAN);

    // Text String 2: Real WPA2 Setup Password (PIN)
    tft.setTextColor(C_VAULT_GOLD, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    String passStr = "PIN: " + apPass;
    tft.drawString(passStr, SCREEN_WIDTH / 2, 142, 2);

    // Text String 3: Real IP Address
    tft.setTextColor(C_RUNIC_CYAN, C_VOID_OBSIDIAN);
    tft.setTextDatum(TC_DATUM);
    tft.drawString(ipStr, SCREEN_WIDTH / 2, 178, 2);
    TIMING_LOG("renderProvisioningScreen");
}

void DisplayRenderer::renderStatusBarPartial(int projectIndex, int totalProjects, int wifiRssi,
                                             const String& alert, const String& timeStr, bool nightMode, int transport) {
    TIMING_START();
    uint16_t bg = nightMode ? NIGHT_PALETTE[0] : C_BG_STATUSBAR;
    tft.fillRect(0, 0, SCREEN_WIDTH, 20, bg);
    tft.drawLine(0, 20, SCREEN_WIDTH, 20, mapColor(C_BORDER_DARK, nightMode));

    // Time (String 1)
    tft.setTextColor(mapColor(C_TEXT_WHITE, nightMode), bg);
    tft.setTextDatum(TL_DATUM);
    tft.drawString(timeStr.length() > 0 ? timeStr : "12:00", 12, 4, 1);

    // Voxel Heartbeat Pulse Line (--/\_--)
    uint16_t hbCol = mapColor(C_RUNIC_CYAN, nightMode);
    tft.drawFastHLine(54, 10, 3, hbCol);
    tft.drawLine(57, 10, 59, 7, hbCol);
    tft.drawLine(59, 7, 61, 13, hbCol);
    tft.drawLine(61, 13, 63, 10, hbCol);
    tft.drawFastHLine(63, 10, 3, hbCol);

    // Project indicator dots
    if (totalProjects > 0) {
        int dotW = totalProjects * 8;
        int dotStartX = (SCREEN_WIDTH - dotW) / 2;
        for (int i = 0; i < totalProjects; i++) {
            uint16_t dotCol = (i == projectIndex) ? mapColor(C_PIP_ACTIVE, nightMode) : mapColor(C_PIP_INACTIVE, nightMode);
            tft.fillRect(dotStartX + i * 8, 8, 4, 4, dotCol);
        }
    }

    // Alert Pip (Precedence: ZOMBIE > SPIKE)
    if (alert == "ZOMBIE") {
        tft.fillRect(SCREEN_WIDTH - 50, 6, 8, 8, mapColor(C_ALERT_ZOMBIE, nightMode));
    } else if (alert == "SPIKE") {
        tft.fillRect(SCREEN_WIDTH - 50, 6, 8, 8, mapColor(C_ALERT_SPIKE, nightMode));
    }

    // Active Transport Icon (tiny USB plug or Wi-Fi link symbol)
    if (transport > 0) {
        drawTransportIcon(SCREEN_WIDTH - 38, 6, transport, nightMode);
    }

    // Signal Bars
    drawSignalBars(SCREEN_WIDTH - 24, 4, wifiRssi, nightMode);
    TIMING_LOG("renderStatusBarPartial");
}

void DisplayRenderer::renderMascotPartial(const ProjectData& project, const ActionUIState& actionState, bool nightMode) {
    TIMING_START();
    String mood = project.mascot_mood;
    if (actionState.state == "FAILED") {
        mood = "PANIC";
    }
    // Cheap ESP32 Idle Bob: shift Y by 1 pixel on odd animTick
    int16_t bobY = (actionState.animTick % 2 == 1) ? 25 : 26;
    drawMascotSprite(136, bobY, mood, actionState.animTick, nightMode);
    TIMING_LOG("renderMascotPartial");
}

void DisplayRenderer::renderActionBarPartial(const ProjectData& project, const ActionUIState& actionState, bool nightMode) {
    TIMING_START();
    uint16_t bg = nightMode ? NIGHT_PALETTE[0] : C_BG_ACTIONBAR;
    tft.fillRect(0, ACTION_BAR_Y, SCREEN_WIDTH, 44, bg);
    tft.drawLine(0, ACTION_BAR_Y, SCREEN_WIDTH, ACTION_BAR_Y, mapColor(C_BORDER_DARK, nightMode));

    bool showDeploy = (project.type == "GITHUB_AWS" && project.aws_deploy_allowed);

    if (project.type == "VIEW_ONLY") {
        // Locked slot: centered icon
        int cx = SCREEN_WIDTH / 2 - 8;
        draw8x8Sprite(cx, ACTION_SLOT_Y + 8, sprite_icon_lock, 2, mapColor(C_LOCK, nightMode));
        TIMING_LOG("renderActionBarPartial");
        return;
    }

    if (project.type == "GITHUB_ONLY" || !showDeploy) {
        // Single centered Push slot
        uint16_t fillCol = actionState.agentOnline ? mapColor(C_GIT_FILL, nightMode) : mapColor(C_SIGNAL_INACT, nightMode);
        int cx = SCREEN_WIDTH / 2;

        if (actionState.state == "ARMED" && actionState.action == "PUSH_GITHUB") {
            tft.fillRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_ARMED_BG, nightMode));
            tft.drawRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_ARMED_BORDER, nightMode));

            float ratio = (float)actionState.remaining_ms / (float)GESTURE_ARM_COUNTDOWN_MS;
            if (ratio < 0.0f) ratio = 0.0f;
            if (ratio > 1.0f) ratio = 1.0f;
            int barW = (int)(ratio * (SLOT_CENTER_W - 8));
            tft.fillRect(SLOT_CENTER_X + 4, ACTION_SLOT_Y + ACTION_SLOT_H - 6, barW, 4, mapColor(C_ARMED_BORDER, nightMode));
            draw8x8Sprite(cx - 8, ACTION_SLOT_Y + 6, sprite_icon_branch, 2);
        } else if (actionState.state == "IN_PROGRESS" && actionState.action == "PUSH_GITHUB") {
            tft.fillRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, fillCol);
            tft.drawRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_GIT_BORDER, nightMode));
            // Spinner
            tft.fillRect(cx - 6, ACTION_SLOT_Y + 10, 12, 12, mapColor(C_SPINNER, nightMode));
        } else if (actionState.state == "SUCCESS" && actionState.action == "PUSH_GITHUB") {
            tft.fillRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, fillCol);
            tft.drawRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_GIT_BORDER, nightMode));
            tft.fillRect(cx - 6, ACTION_SLOT_Y + 10, 12, 12, mapColor(C_STATUS_GREEN, nightMode));
        } else if (actionState.state == "FAILED" && actionState.action == "PUSH_GITHUB") {
            tft.fillRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_FAILED_BG, nightMode));
            tft.drawRect(SLOT_CENTER_X - 1, ACTION_SLOT_Y - 1, SLOT_CENTER_W + 2, ACTION_SLOT_H + 2, C_TEXT_RED);
        } else {
            tft.fillRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, fillCol);
            tft.drawRect(SLOT_CENTER_X, ACTION_SLOT_Y, SLOT_CENTER_W, ACTION_SLOT_H, mapColor(C_GIT_BORDER, nightMode));
            // Normal branch icon
            draw8x8Sprite(cx - 8, ACTION_SLOT_Y + 8, sprite_icon_branch, 2);
            if (actionState.holdSlot == "PUSH" && actionState.holdProgress > 0.0f) {
                drawProgressRing(cx, ACTION_SLOT_Y + 16, 12, actionState.holdProgress, mapColor(C_PROGRESS_RING, nightMode));
            }
        }
        TIMING_LOG("renderActionBarPartial");
        return;
    }

    // GITHUB_AWS with aws_deploy_allowed = true (two action slots: Push & Deploy)
    // Slot 1: Push
    uint16_t gitFill = actionState.agentOnline ? mapColor(C_GIT_FILL, nightMode) : mapColor(C_SIGNAL_INACT, nightMode);
    int gitCx = SLOT_PUSH_X + SLOT_PUSH_W / 2;

    if (actionState.state == "ARMED" && actionState.action == "PUSH_GITHUB") {
        tft.fillRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, mapColor(C_ARMED_BG, nightMode));
        tft.drawRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, mapColor(C_ARMED_BORDER, nightMode));

        float ratio = (float)actionState.remaining_ms / (float)GESTURE_ARM_COUNTDOWN_MS;
        if (ratio < 0.0f) ratio = 0.0f;
        if (ratio > 1.0f) ratio = 1.0f;
        int barW = (int)(ratio * (SLOT_PUSH_W - 8));
        tft.fillRect(SLOT_PUSH_X + 4, ACTION_SLOT_Y + ACTION_SLOT_H - 6, barW, 4, mapColor(C_ARMED_BORDER, nightMode));
        draw8x8Sprite(gitCx - 8, ACTION_SLOT_Y + 6, sprite_icon_branch, 2);
    } else if (actionState.state == "IN_PROGRESS" && actionState.action == "PUSH_GITHUB") {
        tft.fillRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, gitFill);
        tft.drawRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, mapColor(C_GIT_BORDER, nightMode));
        tft.fillRect(gitCx - 6, ACTION_SLOT_Y + 10, 12, 12, mapColor(C_SPINNER, nightMode));
    } else if (actionState.state == "FAILED" && actionState.action == "PUSH_GITHUB") {
        tft.fillRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, mapColor(C_FAILED_BG, nightMode));
        tft.drawRect(SLOT_PUSH_X - 1, ACTION_SLOT_Y - 1, SLOT_PUSH_W + 2, ACTION_SLOT_H + 2, C_TEXT_RED);
    } else {
        tft.fillRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, gitFill);
        tft.drawRect(SLOT_PUSH_X, ACTION_SLOT_Y, SLOT_PUSH_W, ACTION_SLOT_H, mapColor(C_GIT_BORDER, nightMode));
        draw8x8Sprite(gitCx - 8, ACTION_SLOT_Y + 8, sprite_icon_branch, 2);
        if (actionState.holdSlot == "PUSH" && actionState.holdProgress > 0.0f) {
            drawProgressRing(gitCx, ACTION_SLOT_Y + 16, 12, actionState.holdProgress, mapColor(C_PROGRESS_RING, nightMode));
        }
    }

    // Slot 2: Deploy
    int depCx = SLOT_DEPLOY_X + SLOT_DEPLOY_W / 2;
    if (actionState.state == "ARMED") {
        // High visibility orange/red ARMED state with shrinking countdown bar
        tft.fillRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_ARMED_BG, nightMode));
        tft.drawRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_ARMED_BORDER, nightMode));

        // 5s shrinking bar
        float ratio = (float)actionState.remaining_ms / (float)GESTURE_ARM_COUNTDOWN_MS;
        if (ratio < 0.0f) ratio = 0.0f;
        if (ratio > 1.0f) ratio = 1.0f;
        int barW = (int)(ratio * (SLOT_DEPLOY_W - 8));
        tft.fillRect(SLOT_DEPLOY_X + 4, ACTION_SLOT_Y + ACTION_SLOT_H - 6, barW, 4, mapColor(C_ARMED_BORDER, nightMode));
        draw8x8Sprite(depCx - 8, ACTION_SLOT_Y + 6, sprite_icon_rocket, 2);
    } else if (actionState.state == "IN_PROGRESS" && actionState.action == "DEPLOY_AWS") {
        tft.fillRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_AWS_FILL, nightMode));
        tft.drawRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_AWS_BORDER, nightMode));
        tft.fillRect(depCx - 6, ACTION_SLOT_Y + 10, 12, 12, mapColor(C_SPINNER, nightMode));
    } else if (actionState.state == "FAILED" && actionState.action == "DEPLOY_AWS") {
        tft.fillRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_FAILED_BG, nightMode));
        tft.drawRect(SLOT_DEPLOY_X - 1, ACTION_SLOT_Y - 1, SLOT_DEPLOY_W + 2, ACTION_SLOT_H + 2, C_TEXT_RED);
    } else {
        // Normal Deploy slot
        tft.fillRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_AWS_FILL, nightMode));
        tft.drawRect(SLOT_DEPLOY_X, ACTION_SLOT_Y, SLOT_DEPLOY_W, ACTION_SLOT_H, mapColor(C_AWS_BORDER, nightMode));
        draw8x8Sprite(depCx - 8, ACTION_SLOT_Y + 8, sprite_icon_rocket, 2);
        if (actionState.holdSlot == "DEPLOY" && actionState.holdProgress > 0.0f) {
            drawProgressRing(depCx, ACTION_SLOT_Y + 16, 12, actionState.holdProgress, mapColor(C_PROGRESS_RING, nightMode));
        }
    }
    TIMING_LOG("renderActionBarPartial");
}

void DisplayRenderer::renderProjectCard(const ProjectData& project, const ActionUIState& actionState,
                                        int projectIndex, int totalProjects, int wifiRssi,
                                        const String& timeStr, bool nightMode, int transport) {
    TIMING_START();
    uint16_t bg = nightMode ? NIGHT_PALETTE[0] : C_BG_STATUSBAR;
    tft.fillScreen(bg);

    // 1. Status Bar
    renderStatusBarPartial(projectIndex, totalProjects, wifiRssi, project.alert, timeStr, nightMode, transport);

    // 2. Tree Sprite (y: 38)
    if (project.tree_stage == "GROWN") {
        draw8x8Sprite(48, 42, sprite_tree_grown, 2);
    } else if (project.tree_stage == "SAPLING") {
        draw8x8Sprite(48, 42, sprite_tree_sapling, 2);
    } else {
        draw8x8Sprite(48, 42, sprite_tree_wilted, 2);
    }

    // 3. Center Mascot (y: 26..74)
    renderMascotPartial(project, actionState, nightMode);

    // 4. Project Identity Row (y: 86)
    // Project Name (String 2, max 14 chars)
    tft.setTextColor(mapColor(C_TEXT_WHITE, nightMode), bg);
    tft.setTextDatum(TC_DATUM);
    String displayName = project.name.length() > 14 ? project.name.substring(0, 14) : project.name;
    tft.drawString(displayName, SCREEN_WIDTH / 2, 88, 2);

    // Uncommitted dot
    if (project.has_uncommitted) {
        tft.fillRect(SCREEN_WIDTH / 2 + (displayName.length() * 6) + 4, 94, 4, 4, mapColor(C_ALERT_SPIKE, nightMode));
    }

    // Streak Flame & Streak Number (String 3)
    if (project.streak > 0) {
        draw8x8Sprite(SCREEN_WIDTH / 2 - 40, 112, sprite_flame_lit, 2);
        tft.setTextColor(mapColor(C_ALERT_SPIKE, nightMode), bg);
        tft.setTextDatum(TL_DATUM);
        tft.drawString(String(project.streak), SCREEN_WIDTH / 2 - 20, 114, 1);
    } else {
        draw8x8Sprite(SCREEN_WIDTH / 2 - 40, 112, sprite_flame_unlit, 2);
    }

    // 5. Financial Row (y: 136)
    // Piggy Sprite
    if (project.budget_state == "OVER") {
        draw8x8Sprite(72, 134, sprite_piggy_broken, 2);
    } else if (project.budget_state == "WARN") {
        draw8x8Sprite(72, 134, sprite_piggy_cracked, 2);
    } else {
        draw8x8Sprite(72, 134, sprite_piggy_normal, 2);
    }

    // Cost text (String 4: e.g. "$78/mo" or "--")
    tft.setTextDatum(TL_DATUM);
    if (!project.has_cost || project.monthly_cost < 0.0f) {
        tft.setTextColor(mapColor(C_TEXT_MUTED, nightMode), bg);
        tft.drawString("--", 96, 138, 2);
        if (project.cost_stale) {
            tft.fillRect(116, 142, 2, 2, mapColor(C_ALERT_SPIKE, nightMode));
        }
    } else {
        uint16_t costCol = (project.budget_state == "OVER") ? C_TEXT_RED : mapColor(C_TEXT_WHITE, nightMode);
        tft.setTextColor(costCol, bg);
        char costBuf[20];
        snprintf(costBuf, sizeof(costBuf), "$%.0f/mo", project.monthly_cost);
        tft.drawString(costBuf, 96, 138, 2);
        if (project.cost_stale) {
            tft.fillRect(96 + strlen(costBuf) * 10, 142, 2, 2, mapColor(C_ALERT_SPIKE, nightMode));
        }
    }

    // Budget Progress Track & Fill (y: 156)
    if (project.monthly_budget > 0.0f) {
        int trackX = 90, trackW = 140, trackH = 4;
        tft.fillRect(trackX, 156, trackW, trackH, mapColor(C_BORDER_DARK, nightMode));
        if (project.has_cost && project.monthly_cost > 0.0f) {
            float ratio = project.monthly_cost / project.monthly_budget;
            if (ratio > 1.0f) ratio = 1.0f;
            int fillW = (int)(ratio * trackW);
            uint16_t barCol = (project.budget_state == "OVER") ? C_TEXT_RED :
                              (project.budget_state == "WARN") ? mapColor(C_ALERT_SPIKE, nightMode) :
                              mapColor(C_STATUS_GREEN, nightMode);
            tft.fillRect(trackX, 156, fillW, trackH, barCol);
        }
    }

    // 6. 5-Dot Deploy History Strip (y: 172)
    int stripW = 5 * 8 + 4 * 10;
    int stripStartX = (SCREEN_WIDTH - stripW) / 2;
    for (int i = 0; i < 5; i++) {
        uint16_t dotCol = mapColor(C_DEPLOY_NODATA, nightMode);
        if (project.deploy_history[i] == "success") {
            dotCol = mapColor(C_DEPLOY_SUCC, nightMode);
        } else if (project.deploy_history[i] == "failure") {
            dotCol = mapColor(C_DEPLOY_FAIL, nightMode);
        }
        tft.fillRect(stripStartX + i * 18, 172, 6, 6, dotCol);
    }

    // 7. Action Bar
    renderActionBarPartial(project, actionState, nightMode);
    TIMING_LOG("renderProjectCard");
}
