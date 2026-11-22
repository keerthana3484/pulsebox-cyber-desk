/**
 * PulseBox Wi-Fi Provisioning Module
 * Starts temporary SoftAP 'PulseBox-Setup' on 192.168.4.1 with a captive web form
 * to configure 2.4 GHz SSID, Password, and optional Backend IP override.
 */

#ifndef WIFI_PROVISIONING_H
#define WIFI_PROVISIONING_H

#ifdef ARDUINO
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include "nvs_storage.h"
#include "display_renderer.h"

class WiFiProvisioning {
public:
    static bool run(NVSStorage& storage, DisplayRenderer& renderer, const String& apPassword = "");
};

#endif // ARDUINO
#endif // WIFI_PROVISIONING_H

