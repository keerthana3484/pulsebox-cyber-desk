/**
 * PulseBox NVS Storage Manager
 * Uses ESP32 Preferences API to persist device authentication tokens
 * and network parameters across power cycles.
 */

#ifndef NVS_STORAGE_H
#define NVS_STORAGE_H

#ifdef ARDUINO
#include <Arduino.h>
#include <Preferences.h>
#include "config.h"

class NVSStorage {
public:
    NVSStorage();

    bool begin();
    bool isPaired();
    String getToken();
    bool setToken(const String& token);
    void clearToken();

    bool hasStoredWifiCredentials();
    String getWifiSSID();
    String getWifiPassword();
    void setWifiCredentials(const String& ssid, const String& password);
    void clearWifiCredentials(); // Clears ONLY Wi-Fi and fallback IP; NEVER touches token

    String getBackendHost();
    void setBackendHost(const String& host);
    String getLastKnownBackendIp();
    void setLastKnownBackendIp(const String& ip);

private:
    Preferences prefs;
    bool initialized;
};
#else
// Native PC build in-memory mock for unit tests
#include <string>
#include <map>

class NVSStorage {
public:
    NVSStorage() : initialized(true) {}
    bool begin() { initialized = true; return true; }
    bool isPaired() { return store.count("token") && !store["token"].empty(); }
    std::string getToken() { return store["token"]; }
    bool setToken(const std::string& token) { store["token"] = token; return true; }
    void clearToken() { store.erase("token"); }

    bool hasStoredWifiCredentials() { return store.count("wifi_ssid") && !store["wifi_ssid"].empty(); }
    std::string getWifiSSID() { return store["wifi_ssid"]; }
    std::string getWifiPassword() { return store["wifi_pass"]; }
    void setWifiCredentials(const std::string& ssid, const std::string& pass) {
        store["wifi_ssid"] = ssid;
        store["wifi_pass"] = pass;
    }
    void clearWifiCredentials() {
        store.erase("wifi_ssid");
        store.erase("wifi_pass");
        store.erase("last_ip");
    }

    std::string getBackendHost() { return store.count("host") ? store["host"] : "pulsebox.local"; }
    void setBackendHost(const std::string& host) { store["host"] = host; }
    std::string getLastKnownBackendIp() { return store["last_ip"]; }
    void setLastKnownBackendIp(const std::string& ip) { store["last_ip"] = ip; }

private:
    std::map<std::string, std::string> store;
    bool initialized;
};
#endif

#endif // NVS_STORAGE_H
