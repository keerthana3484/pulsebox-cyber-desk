/**
 * PulseBox Desk ESP32 Firmware Main Entry Point
 * Phase 9: Physical ESP32 Hardware Firmware
 */

#include <Arduino.h>
#include <TFT_eSPI.h>
#include "config.h"
#include "mascot_sprites.h"
#include "gesture_recognizer.h"
#include "touch_controller.h"
#include "nvs_storage.h"
#include "display_renderer.h"
#include "network_client.h"
#include "wifi_provisioning.h"
#include "transport_arbiter.h"
#include "action_state_machine.h"

// Hardware instances
TFT_eSPI tft = TFT_eSPI();
TouchController touch(tft);
DisplayRenderer renderer(tft);
NVSStorage storage;
NetworkClient network;
GestureRecognizer gesture;
ActionStateMachine actionFsm;

// State management
enum DeviceMode {
    MODE_PAIRING,
    MODE_CONNECTED
};

DeviceMode deviceMode = MODE_PAIRING;
String currentPairingCode = "000000";

ProjectData projects[MAX_PROJECTS];
int projectCount = 0;
int currentProjectIndex = 0;

ActionUIState currentActionState;
unsigned long lastAnimTick = 0;
unsigned long lastArmTick = 0;
unsigned long lastHeartbeat = 0;

bool cardDirty = true;
bool actionBarDirty = false;
bool mascotDirty = false;
bool statusBarDirty = false;

void syncActionStateFromFsm() {
    currentActionState.state = actionFsm.getStateString();
    currentActionState.action = actionFsm.getActionString();
    currentActionState.action_id = actionFsm.getActionId();
    currentActionState.remaining_ms = actionFsm.getRemainingMs();
    currentActionState.error_code = actionFsm.getErrorCode();
    currentActionState.focusedSlot = actionFsm.getFocusedSlot();
}

// Helper: slot hit detection matching simulator and FSM
String getSlotAt(int16_t x, int16_t y, const ProjectData& p) {
    return actionFsm.getSlotAt(x, y, p);
}

// Gesture Callbacks
void handleSwipe(SwipeDirection dir, int16_t dx, unsigned long duration) {
    if (deviceMode != MODE_CONNECTED || projectCount == 0) return;

    if (dir == SWIPE_LEFT) {
        currentProjectIndex = (currentProjectIndex + 1) % projectCount;
    } else if (dir == SWIPE_RIGHT) {
        currentProjectIndex = (currentProjectIndex - 1 + projectCount) % projectCount;
    }

    actionFsm.resetToIdle();
    syncActionStateFromFsm();
    currentActionState.holdSlot = "";
    currentActionState.holdProgress = 0.0f;

    cardDirty = true;
}

void handleTap(int16_t x, int16_t y) {
    if (deviceMode != MODE_CONNECTED || projectCount == 0) return;
    ProjectData& curProj = projects[currentProjectIndex];

    bool dirty = actionFsm.handleTap(x, y, curProj);
    syncActionStateFromFsm();
    if (dirty) {
        actionBarDirty = true;
        mascotDirty = true;
    }
}

void handleHoldStart(int16_t x, int16_t y) {
    if (deviceMode != MODE_CONNECTED || projectCount == 0) return;
    ProjectData& curProj = projects[currentProjectIndex];

    String hitSlot = actionFsm.getSlotAt(x, y, curProj);
    if (hitSlot.length() > 0) {
        currentActionState.holdSlot = hitSlot;
        currentActionState.focusedSlot = hitSlot;
        currentActionState.holdProgress = 0.0f;
        actionBarDirty = true;
    } else {
        currentActionState.holdSlot = "";
        currentActionState.holdProgress = 0.0f;
    }
}

void handleHoldProgress(float progress, unsigned long elapsed, int16_t startX, int16_t startY) {
    if (currentActionState.holdSlot.length() > 0) {
        currentActionState.holdProgress = progress;
        actionBarDirty = true;
    }
}

void handleHoldComplete(int16_t startX, int16_t startY) {
    if (deviceMode != MODE_CONNECTED || projectCount == 0) return;
    ProjectData& curProj = projects[currentProjectIndex];

    String completedSlot = currentActionState.holdSlot;
    currentActionState.holdSlot = "";
    currentActionState.holdProgress = 0.0f;

    if (completedSlot.length() == 0) return;

    bool dirty = actionFsm.handleHoldComplete(completedSlot, curProj);
    syncActionStateFromFsm();
    if (dirty) {
        actionBarDirty = true;
        mascotDirty = true;
    }
}

void handleHoldCancel(const char* reason, unsigned long duration) {
    if (currentActionState.holdSlot.length() > 0) {
        currentActionState.holdSlot = "";
        currentActionState.holdProgress = 0.0f;
        actionBarDirty = true;
    }
}

// Network Callbacks
void onPairingRequired(const String& code, int expiresIn) {
    currentPairingCode = code;
    deviceMode = MODE_PAIRING;
    renderer.renderPairingScreen(code);
}

void onPairingApproved(const String& token) {
    LOG_DEBUGLN("[Pairing] Approved! Storing token in NVS.");
    storage.setToken(token);
    deviceMode = MODE_CONNECTED;
    network.sendConnect(token);
    cardDirty = true;
}

void onProjectState(const ProjectData& p) {
    int foundIdx = -1;
    for (int i = 0; i < projectCount; i++) {
        if (projects[i].id == p.id) {
            foundIdx = i;
            break;
        }
    }

    if (foundIdx >= 0) {
        projects[foundIdx] = p;
    } else if (projectCount < MAX_PROJECTS) {
        projects[projectCount] = p;
        foundIdx = projectCount;
        projectCount++;
    }

    if (foundIdx == currentProjectIndex) {
        cardDirty = true;
    }
}

void onActionState(const String& projectId, const String& action,
                   const String& state, const String& actionId,
                   unsigned long remainingMs, const String& errorCode) {
    if (projectCount > 0 && projects[currentProjectIndex].id == projectId) {
        actionFsm.handleActionState(state, action, actionId, remainingMs, errorCode);
        syncActionStateFromFsm();
        lastArmTick = millis();
        actionBarDirty = true;
        mascotDirty = true;
    }
}

void setup() {
    Serial.begin(115200);
    delay(200);
    LOG_DEBUGLN("=================================");
    LOG_DEBUGLN("  PulseBox Desk - ESP32 Firmware ");
    LOG_DEBUGLN("  Phase 9 Physical Implementation");
    LOG_DEBUGLN("=================================");

    // Backlight PWM initialization
    ledcSetup(BACKLIGHT_PWM_CHANNEL, BACKLIGHT_PWM_FREQ, BACKLIGHT_PWM_BITS);
    ledcAttachPin(PIN_TFT_BL, BACKLIGHT_PWM_CHANNEL);
    ledcWrite(BACKLIGHT_PWM_CHANNEL, BACKLIGHT_DAY_DUTY);

    renderer.begin();
    touch.begin();
    storage.begin();

    // Register gesture recognizer callbacks
    gesture.setOnSwipe(handleSwipe);
    gesture.setOnTap(handleTap);
    gesture.setOnHoldStart(handleHoldStart);
    gesture.setOnHoldProgress(handleHoldProgress);
    gesture.setOnHoldComplete(handleHoldComplete);
    gesture.setOnHoldCancel(handleHoldCancel);

    // Register network callbacks
    network.setOnPairingRequired(onPairingRequired);
    network.setOnPairingApproved(onPairingApproved);
    network.setOnProjectState(onProjectState);
    network.setOnActionState(onActionState);

    // Register Action FSM outbound callbacks
    actionFsm.setOnSendRequest([](const String& actId, const String& projId, const String& act) {
        network.sendActionRequest(storage.getToken(), actId, projId, act);
    });
    actionFsm.setOnSendConfirm([](const String& actId, const String& projId, const String& act) {
        network.sendActionConfirm(storage.getToken(), actId, projId, act);
    });
    actionFsm.setOnSendAck([](const String& actId, const String& projId) {
        network.sendActionAck(storage.getToken(), actId, projId);
    });

    // Initial state
    currentActionState.state = "IDLE";
    currentActionState.action = "";
    currentActionState.agentOnline = true;
    currentActionState.animTick = 0;

    network.setStorage(&storage);

    // Wi-Fi credentials check & provisioning flow
    bool hasCreds = storage.hasStoredWifiCredentials();
#if defined(USE_SECRETS_FALLBACK) && USE_SECRETS_FALLBACK
    if (!hasCreds && strlen(WIFI_SSID) > 0) {
        LOG_DEBUGLN("# [Provisioning] Using explicit USE_SECRETS_FALLBACK credentials");
        hasCreds = true;
    }
#endif
    if (!hasCreds) {
        LOG_DEBUGLN("# [Provisioning] No Wi-Fi credentials in NVS. Launching AP...");
        WiFiProvisioning::run(storage, renderer);
    }

    if (storage.isPaired()) {
        deviceMode = MODE_CONNECTED;
        LOG_DEBUGLN("[Auth] Found stored token in NVS. Ready to connect.");
        network.sendConnect(storage.getToken());
    } else {
        deviceMode = MODE_PAIRING;
        renderer.renderPairingScreen("000000");
    }

    network.begin(storage.getWifiSSID(), storage.getWifiPassword(), storage.getBackendHost());
}

void loop() {
    unsigned long now = millis();

    // 1. Process network and WebSocket messages
    network.loop();

    // Active transport arbitration tracking (prefer USB over Wi-Fi, update icon without flicker)
    static ActiveTransport lastTransport = TRANSPORT_NONE;
    ActiveTransport curTransport = network.getActiveTransport();
    if (curTransport != lastTransport) {
        lastTransport = curTransport;
        statusBarDirty = true;
        if (curTransport == TRANSPORT_NONE) {
            actionFsm.handleDisconnect();
            syncActionStateFromFsm();
            actionBarDirty = true;
        }
    }

    // Re-send connect on WebSocket connection transition
    static bool wasWsConnected = false;
    bool wsNow = network.isWsConnected();
    if (wsNow && !wasWsConnected && storage.isPaired()) {
        network.sendConnect(storage.getToken());
    }
    wasWsConnected = wsNow;

    // 2. Poll hardware touch
    int16_t tx = 0, ty = 0;
    bool touched = touch.pollTouch(tx, ty);

    // Wi-Fi Reset: 5s hold in top-right corner clears Wi-Fi credentials only (never token)
    static unsigned long cornerTouchStart = 0;
    if (touched && tx > 270 && ty < 50) {
        if (cornerTouchStart == 0) {
            cornerTouchStart = now;
        } else if (now - cornerTouchStart >= 5000) {
            storage.clearWifiCredentials();
            LOG_DEBUGLN("[WiFi] Stored credentials cleared by 5s corner touch hold. Restarting...");
            delay(200);
            ESP.restart();
        }
    } else {
        cornerTouchStart = 0;
    }

    if (touched) {
        if (!gesture.isTouching()) {
            gesture.touchStart(tx, ty, now);
        } else {
            gesture.touchMove(tx, ty, now);
        }
    } else {
        if (gesture.isTouching()) {
            gesture.touchEnd(tx, ty, now);
        }
    }
    gesture.tick(now);

    // 3. ARMED Countdown handling (5000ms timeout)
    if (currentActionState.state == "ARMED") {
        bool expired = actionFsm.tick(now);
        currentActionState.remaining_ms = actionFsm.getRemainingMs();
        if (expired) {
            syncActionStateFromFsm();
            actionBarDirty = true;
        }
        actionBarDirty = true;
    }

    // 4. Mascot animation toggle (every 600ms)
    if (now - lastAnimTick > 600) {
        lastAnimTick = now;
        currentActionState.animTick++;
        mascotDirty = true;
    }

    // 5. Periodic Heartbeat (every 15s)
    if (now - lastHeartbeat > HEARTBEAT_INTERVAL_MS) {
        lastHeartbeat = now;
        if (deviceMode == MODE_CONNECTED && storage.isPaired()) {
            network.sendHeartbeat(storage.getToken());
            statusBarDirty = true;
        }
    }

    // 6. 60-Second Soak Telemetry (Free Heap & Active Transport)
    static unsigned long lastTelemetryTick = 0;
    if (now - lastTelemetryTick >= 60000) {
        lastTelemetryTick = now;
        const char* tName = (curTransport == TRANSPORT_SERIAL) ? "USB_SERIAL" : ((curTransport == TRANSPORT_WIFI) ? "WIFI" : "NONE");
        LOG_DEBUG("[Telemetry] Free heap: %u bytes, active transport: %s", ESP.getFreeHeap(), tName);
    }

    // 7. Display Redraw (Partial where possible)
    if (deviceMode == MODE_CONNECTED && !network.isConnected()) {
        static unsigned long lastOfflineRender = 0;
        if (now - lastOfflineRender > 2000 || cardDirty) {
            lastOfflineRender = now;
            bool night = renderer.getNightMode();
            renderer.renderOfflineScreen("RECONNECTING TO BACKEND", "pulsebox.local:5000", network.getWifiRssi(), night);
            cardDirty = true;
        }
        return;
    }

    if (deviceMode == MODE_CONNECTED && projectCount > 0) {
        ProjectData& curProj = projects[currentProjectIndex];
        bool night = renderer.getNightMode();

        if (cardDirty) {
            renderer.renderProjectCard(curProj, currentActionState,
                                       currentProjectIndex, projectCount,
                                       network.getWifiRssi(), "12:00", night, (int)curTransport);
            cardDirty = false;
            actionBarDirty = false;
            mascotDirty = false;
            statusBarDirty = false;
        } else {
            if (statusBarDirty) {
                renderer.renderStatusBarPartial(currentProjectIndex, projectCount,
                                                network.getWifiRssi(), curProj.alert,
                                                "12:00", night, (int)curTransport);
                statusBarDirty = false;
            }
            if (mascotDirty) {
                renderer.renderMascotPartial(curProj, currentActionState, night);
                mascotDirty = false;
            }
            if (actionBarDirty) {
                renderer.renderActionBarPartial(curProj, currentActionState, night);
                actionBarDirty = false;
            }
        }
    }
}
