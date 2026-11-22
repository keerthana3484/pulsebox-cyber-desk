/* =============================================================================
 * SECURITY ADVISORY (Requirement 8):
 * The local LAN path connects over unencrypted plain WebSocket (ws://).
 * Any exposure to the public internet or cloud environments (wss://) requires
 * pinning a trusted CA certificate or server certificate SHA-256 fingerprint
 * (e.g. wsClient.beginSSL(host, port, path, fingerprint)) to prevent MITM attacks.
 * ============================================================================= */

#include "network_client.h"
#include <ESPmDNS.h>

NetworkClient* NetworkClient::instance = nullptr;

NetworkClient::NetworkClient()
    : wsConnected(false),
      storage(nullptr),
      hasCachedIp(false),
      cachedBackendIp(INADDR_NONE),
      mdnsRetryDelayMs(1000),
      lastMdnsAttempt(0),
      lastSerialRxTime(0),
      lastHeartbeatTime(0),
      lastWifiCheck(0),
      cbPairingRequired(nullptr),
      cbPairingApproved(nullptr),
      cbProjectState(nullptr),
      cbActionState(nullptr) {
    instance = this;
}

void NetworkClient::staticWsEvent(WStype_t type, uint8_t* payload, size_t length) {
    if (instance) {
        instance->handleWsEvent(type, payload, length);
    }
}

void NetworkClient::resetMdnsCache() {
    hasCachedIp = false;
    cachedBackendIp = INADDR_NONE;
    mdnsRetryDelayMs = 1000;
}

void NetworkClient::begin(const String& ssid, const String& pass, const String& host) {
    wifiSSID = ssid;
    wifiPass = pass;
    backendHost = (host.length() > 0) ? host : BACKEND_DEFAULT_HOST;

    if (wifiSSID.length() > 0) {
        WiFi.mode(WIFI_STA);
        WiFi.begin(wifiSSID.c_str(), wifiPass.c_str());
        LOG_DEBUGLN("[WiFi] Connecting to network...");
    } else {
        LOG_DEBUGLN("[WiFi] No SSID configured. USB serial transport active.");
    }

    wsClient.onEvent(staticWsEvent);
    wsClient.setReconnectInterval(BACKEND_RECONNECT_MS);
}

bool NetworkClient::isWifiConnected() {
    return (WiFi.status() == WL_CONNECTED);
}

int NetworkClient::getWifiRssi() {
    if (!isWifiConnected()) return -100;
    return WiFi.RSSI();
}

void NetworkClient::resolveBackendHost() {
    if (backendHost == "pulsebox.local" || backendHost == "pulsebox") {
        if (hasCachedIp && cachedBackendIp != INADDR_NONE) {
            backendHost = cachedBackendIp.toString();
            return;
        }

        unsigned long now = millis();
        if (now - lastMdnsAttempt < mdnsRetryDelayMs) {
            return; // Backoff wait
        }
        lastMdnsAttempt = now;

        if (MDNS.begin("pulsebox-device")) {
            IPAddress serverIp = MDNS.queryHost("pulsebox");
            if (serverIp != INADDR_NONE) {
                cachedBackendIp = serverIp;
                hasCachedIp = true;
                backendHost = serverIp.toString();
                mdnsRetryDelayMs = 1000; // Reset backoff on success
                if (storage) {
                    storage->setLastKnownBackendIp(backendHost);
                }
                LOG_DEBUG("[mDNS] Resolved pulsebox.local to %s (cached in NVS)", backendHost.c_str());
            } else {
                // Check NVS fallback last-known IP
                String fallbackIp = (storage != nullptr) ? storage->getLastKnownBackendIp() : "";
                if (fallbackIp.length() > 0 && fallbackIp != "pulsebox.local" && fallbackIp != "pulsebox") {
                    backendHost = fallbackIp;
                    LOG_DEBUG("[mDNS] Query for pulsebox.local failed: no mDNS responder found. Falling back to last-known NVS IP: %s", fallbackIp.c_str());
                } else {
                    // Exponential backoff capped at 30 seconds
                    mdnsRetryDelayMs = (mdnsRetryDelayMs < 30000) ? (mdnsRetryDelayMs * 2) : 30000;
                    LOG_DEBUG("[mDNS] Resolution failed: queryHost('pulsebox') returned INADDR_NONE and no last-known IP in NVS. Retrying in %lums...", mdnsRetryDelayMs);
                }
            }
        }
    }
}

void NetworkClient::processSerial() {
    static char serialBuf[JSON_BUFFER_SIZE];
    static size_t serialBufIdx = 0;

    while (Serial.available()) {
        int c = Serial.read();
        if (c < 0) break;
        if (c == '\n' || c == '\r') {
            if (serialBufIdx > 0) {
                serialBuf[serialBufIdx] = '\0';
                // Trim leading whitespace
                char* p = serialBuf;
                while (*p == ' ' || *p == '\t') p++;

                // Check for Serial Wi-Fi clear command
                if (strcmp(p, "#CLEAR_WIFI") == 0 || strcmp(p, "clear_wifi") == 0 || strcmp(p, "wifi_reset") == 0 || strstr(p, "CLEAR_WIFI") != nullptr) {
                    if (storage) {
                        storage->clearWifiCredentials();
                        LOG_DEBUGLN("[WiFi] Stored credentials cleared via Serial command. Restarting...");
                        delay(100);
                        ESP.restart();
                    }
                }

                if (*p == '#') {
                    serialBufIdx = 0;
                    continue;
                }
                size_t len = strlen(p);
                while (len > 0 && (p[len - 1] == ' ' || p[len - 1] == '\t')) {
                    p[--len] = '\0';
                }
                if (len >= 2 && p[0] == '{' && p[len - 1] == '}') {
                    lastSerialRxTime = millis();
                    handleJsonMessage(p);
                }
                serialBufIdx = 0;
            }
        } else {
            if (serialBufIdx < sizeof(serialBuf) - 1) {
                serialBuf[serialBufIdx++] = (char)c;
            } else {
                serialBufIdx = 0;
            }
        }
    }
}

void NetworkClient::loop() {
    // Process incoming frames from USB Serial
    processSerial();

    if (wifiSSID.length() > 0) {
        unsigned long now = millis();

        // Check WiFi reconnection every 5 seconds
        if (now - lastWifiCheck > 5000) {
            lastWifiCheck = now;
            if (WiFi.status() != WL_CONNECTED) {
                wsConnected = false;
                WiFi.reconnect();
            } else if (!wsConnected) {
                resolveBackendHost();
#if BACKEND_USE_SSL
                wsClient.beginSSL(backendHost.c_str(), BACKEND_PORT, BACKEND_WS_PATH);
#else
                wsClient.begin(backendHost.c_str(), BACKEND_PORT, BACKEND_WS_PATH);
#endif
            }
        }

        wsClient.loop();
    }
}

void NetworkClient::handleWsEvent(WStype_t type, uint8_t* payload, size_t length) {
    switch (type) {
        case WStype_DISCONNECTED:
            wsConnected = false;
            resetMdnsCache();
            LOG_DEBUGLN("[WS] Disconnected from backend (mDNS cache invalidated)");
            break;
        case WStype_CONNECTED:
            wsConnected = true;
            LOG_DEBUGLN("[WS] Connected to /ws/device");
            break;
        case WStype_TEXT:
            handleJsonMessage((const char*)payload);
            break;
        case WStype_ERROR:
            resetMdnsCache();
            LOG_DEBUG("[WS] Error: %s", (const char*)payload);
            break;
        default:
            break;
    }
}

void NetworkClient::handleJsonMessage(const char* jsonStr) {
    StaticJsonDocument<JSON_BUFFER_SIZE> doc;
    DeserializationError err = deserializeJson(doc, jsonStr);
    if (err) {
        LOG_DEBUG("[JSON] Parse error: %s", err.c_str());
        return;
    }

    const char* type = doc["type"] | "";
    JsonObject payload = doc["payload"];

    if (strcmp(type, "PAIRING_REQUIRED") == 0) {
        String code = payload["code"] | "000000";
        int expiresIn = payload["expires_in"] | 300;
        if (cbPairingRequired) {
            cbPairingRequired(code, expiresIn);
        }
    } else if (strcmp(type, "PAIRING_RESULT") == 0) {
        const char* status = payload["status"] | "";
        if (strcmp(status, "APPROVED") == 0) {
            String token = payload["token"] | "";
            if (cbPairingApproved) {
                cbPairingApproved(token);
            }
        }
    } else if (strcmp(type, "PROJECT_STATE") == 0) {
        ProjectData p;
        p.id = payload["id"] | "";
        p.name = payload["name"] | "";
        p.type = payload["type"] | "VIEW_ONLY";
        p.status = payload["status"] | "GREEN";
        p.mascot_mood = payload["mascot_mood"] | "HAPPY";

        if (payload["monthly_cost"].isNull()) {
            p.has_cost = false;
            p.monthly_cost = -1.0f;
        } else {
            p.has_cost = true;
            p.monthly_cost = payload["monthly_cost"].as<float>();
        }

        p.monthly_budget = payload["monthly_budget"] | 0.0f;
        p.streak = payload["streak"] | 0;

        JsonArray depHist = payload["deploy_history"];
        for (int i = 0; i < 5; i++) {
            if (i < depHist.size()) {
                p.deploy_history[i] = depHist[i].as<String>();
            } else {
                p.deploy_history[i] = "no_data";
            }
        }

        p.has_uncommitted = payload["has_uncommitted"] | false;
        p.budget_state = payload["budget_state"] | "OK";
        p.alert = payload["alert"] | "NONE";
        p.tree_stage = payload["tree_stage"] | "GROWN";
        p.cost_stale = payload["cost_stale"] | false;
        p.aws_deploy_allowed = payload["aws_deploy_allowed"] | false;

        if (cbProjectState) {
            cbProjectState(p);
        }
    } else if (strcmp(type, "ACTION_STATE") == 0) {
        String projId = payload["project_id"] | "";
        String action = payload["action"] | "";
        String state = payload["state"] | "IDLE";
        String actionId = payload["action_id"] | "";
        unsigned long remainingMs = payload["remaining_ms"] | 0;
        String errCode = payload["error_code"] | "";

        if (cbActionState) {
            cbActionState(projId, action, state, actionId, remainingMs, errCode);
        }
    }
}

void NetworkClient::sendConnect(const String& token) {
    StaticJsonDocument<512> doc;
    doc["protocol_version"] = "1.0";
    doc["type"] = "CONNECT";
    JsonObject payload = doc.createNestedObject("payload");
    payload["token"] = token;

    String out;
    serializeJson(doc, out);
    if (wsConnected) {
        wsClient.sendTXT(out);
    }
    Serial.println(out);
}

void NetworkClient::sendActionRequest(const String& token, const String& actionId, const String& projectId, const String& action) {
    StaticJsonDocument<512> doc;
    doc["protocol_version"] = "1.0";
    doc["type"] = "ACTION_REQUEST";
    JsonObject payload = doc.createNestedObject("payload");
    payload["token"] = token;
    payload["action_id"] = actionId;
    payload["project_id"] = projectId;
    payload["action"] = action;

    String out;
    serializeJson(doc, out);
    if (wsConnected) {
        wsClient.sendTXT(out);
    }
    Serial.println(out);
}

void NetworkClient::sendActionConfirm(const String& token, const String& actionId, const String& projectId, const String& action) {
    StaticJsonDocument<512> doc;
    doc["protocol_version"] = "1.0";
    doc["type"] = "ACTION_CONFIRM";
    JsonObject payload = doc.createNestedObject("payload");
    payload["token"] = token;
    payload["action_id"] = actionId;
    payload["project_id"] = projectId;
    payload["action"] = action;

    String out;
    serializeJson(doc, out);
    if (wsConnected) {
        wsClient.sendTXT(out);
    }
    Serial.println(out);
}

void NetworkClient::sendActionAck(const String& token, const String& actionId, const String& projectId) {
    StaticJsonDocument<512> doc;
    doc["protocol_version"] = "1.0";
    doc["type"] = "ACTION_ACK";
    JsonObject payload = doc.createNestedObject("payload");
    payload["token"] = token;
    payload["action_id"] = actionId;
    payload["project_id"] = projectId;

    String out;
    serializeJson(doc, out);
    if (wsConnected) {
        wsClient.sendTXT(out);
    }
    Serial.println(out);
}

void NetworkClient::sendHeartbeat(const String& token) {
    StaticJsonDocument<256> doc;
    doc["protocol_version"] = "1.0";
    doc["type"] = "HEARTBEAT";
    JsonObject payload = doc.createNestedObject("payload");
    payload["token"] = token;

    String out;
    serializeJson(doc, out);
    if (wsConnected) {
        wsClient.sendTXT(out);
    }
    Serial.println(out);
}
