#include "nvs_storage.h"

#ifdef ARDUINO
NVSStorage::NVSStorage() : initialized(false) {}

bool NVSStorage::begin() {
    initialized = prefs.begin(NVS_NAMESPACE, false);
    return initialized;
}

bool NVSStorage::isPaired() {
    if (!initialized) begin();
    String token = getToken();
    return (token.length() > 0);
}

String NVSStorage::getToken() {
    if (!initialized) begin();
    return prefs.getString("token", "");
}

bool NVSStorage::setToken(const String& token) {
    if (!initialized) begin();
    size_t written = prefs.putString("token", token);
    return (written > 0);
}

void NVSStorage::clearToken() {
    if (!initialized) begin();
    prefs.remove("token");
}

bool NVSStorage::hasStoredWifiCredentials() {
    if (!initialized) begin();
    String s = prefs.getString("wifi_ssid", "");
    return (s.length() > 0);
}

String NVSStorage::getWifiSSID() {
    if (!initialized) begin();
    return prefs.getString("wifi_ssid", WIFI_SSID);
}

String NVSStorage::getWifiPassword() {
    if (!initialized) begin();
    return prefs.getString("wifi_pass", WIFI_PASSWORD);
}

void NVSStorage::setWifiCredentials(const String& ssid, const String& password) {
    if (!initialized) begin();
    prefs.putString("wifi_ssid", ssid);
    prefs.putString("wifi_pass", password);
}

void NVSStorage::clearWifiCredentials() {
    if (!initialized) begin();
    prefs.remove("wifi_ssid");
    prefs.remove("wifi_pass");
    prefs.remove("last_ip");
    // Token is strictly NOT removed!
}

String NVSStorage::getBackendHost() {
    if (!initialized) begin();
    return prefs.getString("host", BACKEND_DEFAULT_HOST);
}

void NVSStorage::setBackendHost(const String& host) {
    if (!initialized) begin();
    prefs.putString("host", host);
}

String NVSStorage::getLastKnownBackendIp() {
    if (!initialized) begin();
    return prefs.getString("last_ip", "");
}

void NVSStorage::setLastKnownBackendIp(const String& ip) {
    if (!initialized) begin();
    prefs.putString("last_ip", ip);
}
#endif
