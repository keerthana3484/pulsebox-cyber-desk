/**
 * PulseBox Display Renderer
 * Drives 320x240 TFT_eSPI with strict partial redraw and budget enforcement:
 * - Max 5 text strings per card
 * - Max 48 primitives ceiling
 * - Zero full-frame 153 KB framebuffers (direct sprite and rect rendering)
 * - 8-color Night Mode palette
 */

#ifndef DISPLAY_RENDERER_H
#define DISPLAY_RENDERER_H

#include <Arduino.h>
#include <TFT_eSPI.h>
#include "config.h"
#include "mascot_sprites.h"

struct ProjectData {
    String id;
    String name;
    String type;            // "VIEW_ONLY", "GITHUB_ONLY", "GITHUB_AWS"
    String status;          // "GREEN", "AMBER", "RED", "NO_CI"
    String mascot_mood;     // "HAPPY", "CAUTIOUS", "PANIC", "SLEEPING"
    bool has_cost;
    float monthly_cost;
    float monthly_budget;
    int streak;
    String deploy_history[5]; // "success", "failure", "no_data"
    bool has_uncommitted;
    String budget_state;    // "OK", "WARN", "OVER"
    String alert;           // "NONE", "SPIKE", "ZOMBIE"
    String tree_stage;      // "SAPLING", "GROWN", "WILTED"
    bool cost_stale;
    bool aws_deploy_allowed;
};

struct ActionUIState {
    String state;           // "IDLE", "ARMED", "DISPATCHING", "IN_PROGRESS", "SUCCESS", "FAILED"
    String action;          // "PUSH_GITHUB", "DEPLOY_AWS"
    String action_id;
    unsigned long remaining_ms;
    String error_code;
    String focusedSlot;     // "PUSH", "DEPLOY", ""
    String holdSlot;        // "PUSH", "DEPLOY", ""
    float holdProgress;
    int animTick;
    bool agentOnline;
};

class DisplayRenderer {
public:
    DisplayRenderer(TFT_eSPI& tft);

    void begin();
    void renderPairingScreen(const String& code);
    void renderOfflineScreen(const String& statusText, const String& detailText, int wifiRssi, bool nightMode);
    void renderProvisioningScreen(const String& apName, const String& apPass, const String& ipStr);
    void renderProjectCard(const ProjectData& project, const ActionUIState& actionState,
                           int projectIndex, int totalProjects, int wifiRssi,
                           const String& timeStr, bool nightMode, int transport = 0);

    // Partial updates
    void renderActionBarPartial(const ProjectData& project, const ActionUIState& actionState, bool nightMode);
    void renderMascotPartial(const ProjectData& project, const ActionUIState& actionState, bool nightMode);
    void renderStatusBarPartial(int projectIndex, int totalProjects, int wifiRssi,
                                const String& alert, const String& timeStr, bool nightMode, int transport = 0);

    void setNightMode(bool night);
    bool getNightMode() const { return isNightMode; }

private:
    TFT_eSPI& tft;
    bool isNightMode;

    void drawMascotSprite(int16_t x, int16_t y, const String& mood, int animTick, bool nightMode);
    void draw8x8Sprite(int16_t x, int16_t y, const uint16_t* spriteData, int scale, uint16_t tintColor = 0);
    void drawLargeDigit(int16_t x, int16_t y, char digit, uint16_t color, int scale);
    void drawSignalBars(int16_t x, int16_t y, int rssi, bool nightMode);
    void drawTransportIcon(int16_t x, int16_t y, int transport, bool nightMode);
    void drawProgressRing(int16_t cx, int16_t cy, int16_t radius, float progress, uint16_t color);

    uint16_t mapColor(uint16_t dayColor, bool nightMode);
};

#endif // DISPLAY_RENDERER_H
