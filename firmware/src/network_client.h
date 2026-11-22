/**
 * PulseBox Network & WebSocket Client
 * Manages WiFi connection, mDNS resolution of pulsebox.local,
 * and plain WebSocket transport on /ws/device (port 5000).
 */

#ifndef NETWORK_CLIENT_H
#define NETWORK_CLIENT_H

#include <Arduino.h>
#include <WiFi.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>
#include "config.h"
#include "display_renderer.h"
#include "nvs_storage.h"
#include "transport_arbiter.h"

typedef void (*PairingRequiredCallback)(const String& code, int expiresIn);
typedef void (*PairingApprovedCallback)(const String& token);
typedef void (*ProjectStateCallback)(const ProjectData& project);
typedef void (*ActionStateCallback)(const String& projectId, const String& action,
                                    const String& state, const String& actionId,
                                    unsigned long remainingMs, const String& errorCode);

class NetworkClient {
public:
    NetworkClient();

    void begin(const String& ssid, const String& pass, const String& host = "");
    void loop();

    void setStorage(NVSStorage* s) { storage = s; }
    void setOnPairingRequired(PairingRequiredCallback cb) { cbPairingRequired = cb; }
    void setOnPairingApproved(PairingApprovedCallback cb) { cbPairingApproved = cb; }
    void setOnProjectState(ProjectStateCallback cb) { cbProjectState = cb; }
    void setOnActionState(ActionStateCallback cb) { cbActionState = cb; }

    bool isWifiConnected();
    bool isWsConnected() const { return wsConnected; }
    bool isSerialConnected() const { return (lastSerialRxTime > 0 && (millis() - lastSerialRxTime < 30000)); }
    bool isConnected() const { return wsConnected || isSerialConnected(); }
    ActiveTransport getActiveTransport() const {
        return TransportArbiter::arbitrate(isSerialConnected(), wsConnected);
    }
    int getWifiRssi();

    // Outbound messages
    void sendConnect(const String& token);
    void sendActionRequest(const String& token, const String& actionId, const String& projectId, const String& action);
    void sendActionConfirm(const String& token, const String& actionId, const String& projectId, const String& action);
    void sendActionAck(const String& token, const String& actionId, const String& projectId);
    void sendHeartbeat(const String& token);
    void resetMdnsCache();
    void processSerial();

private:
    WebSocketsClient wsClient;
    NVSStorage* storage;
    String wifiSSID;
    String wifiPass;
    String backendHost;
    IPAddress cachedBackendIp;
    bool hasCachedIp;
    unsigned long mdnsRetryDelayMs;
    unsigned long lastMdnsAttempt;
    bool wsConnected;
    unsigned long lastSerialRxTime;
    unsigned long lastHeartbeatTime;
    unsigned long lastWifiCheck;

    PairingRequiredCallback cbPairingRequired;
    PairingApprovedCallback cbPairingApproved;
    ProjectStateCallback cbProjectState;
    ActionStateCallback cbActionState;

    void handleWsEvent(WStype_t type, uint8_t* payload, size_t length);
    void handleJsonMessage(const char* jsonStr);
    void resolveBackendHost();
    static NetworkClient* instance;
    static void staticWsEvent(WStype_t type, uint8_t* payload, size_t length);
};

#endif // NETWORK_CLIENT_H
