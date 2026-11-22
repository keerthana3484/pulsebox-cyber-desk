/**
 * PulseBox Wi-Fi Provisioning Implementation
 */

#ifdef ARDUINO
#include "wifi_provisioning.h"
#include "config.h"

static WebServer server(80);
static bool provisioningSaved = false;

static const char SETUP_HTML[] PROGMEM = 
"<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
"<title>PulseBox Setup</title>"
"<style>"
"body{font-family:-apple-system,sans-serif;background:#0d1117;color:#c9d1d9;margin:0;padding:24px;text-align:center}"
".card{max-width:340px;margin:20px auto;background:#161b22;padding:24px;border:1px solid #30363d;border-radius:8px}"
"h2{color:#58a6ff;margin-top:0;font-size:20px}"
"p{color:#8b949e;font-size:13px;margin-bottom:20px}"
"input{width:100%;box-sizing:border-box;padding:10px 12px;margin:8px 0;background:#0d1117;border:1px solid #30363d;color:#fff;border-radius:6px;font-size:14px}"
"input:focus{border-color:#58a6ff;outline:none}"
"button{width:100%;padding:12px;background:#238636;color:#fff;border:none;border-radius:6px;font-weight:600;font-size:14px;cursor:pointer;margin-top:12px}"
"button:hover{background:#2ea043}"
"</style></head>"
"<body><div class='card'>"
"<h2>PulseBox Wi-Fi</h2>"
"<p>Enter your 2.4 GHz credentials</p>"
"<form action='/save' method='POST'>"
"<input name='ssid' placeholder='Wi-Fi SSID' required autofocus><br>"
"<input name='pass' type='password' placeholder='Wi-Fi Password'><br>"
"<input name='ip' placeholder='Backend IP (e.g. 192.168.1.50)'><br>"
"<button type='submit'>Save & Connect</button>"
"</form></div></body></html>";

static const char SAVED_HTML[] PROGMEM = 
"<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
"<title>PulseBox Saved</title>"
"<style>body{background:#0d1117;color:#58a6ff;font-family:sans-serif;text-align:center;padding:50px}</style></head>"
"<body><h3>Credentials Saved!</h3><p style='color:#8b949e'>Connecting to your Wi-Fi network...</p></body></html>";

bool WiFiProvisioning::run(NVSStorage& storage, DisplayRenderer& renderer, const String& apPassword) {
    provisioningSaved = false;

    String apPass = apPassword;
    if (apPass.length() < 8) {
        // Generate an 8-digit random PIN for WPA2 protection
        uint32_t pin = (uint32_t)(esp_random() % 90000000 + 10000000);
        apPass = String(pin);
    }

    LOG_DEBUGLN("# [Provisioning] Starting WPA2 AP 'PulseBox-Setup' on 192.168.4.1...");
    WiFi.mode(WIFI_AP);
    WiFi.softAP("PulseBox-Setup", apPass.c_str());

    // Render 3-string setup screen on display (real AP name, real generated WPA2 pass, real softAP IP)
    renderer.renderProvisioningScreen("PulseBox-Setup", apPass, WiFi.softAPIP().toString());

    server.on("/", HTTP_GET, []() {
        server.send_P(200, "text/html", SETUP_HTML);
    });

    server.on("/save", HTTP_POST, [&storage]() {
        String ssid = server.arg("ssid");
        String pass = server.arg("pass");
        String ip = server.arg("ip");

        ssid.trim();
        pass.trim();
        ip.trim();

        if (ssid.length() > 0) {
            storage.setWifiCredentials(ssid, pass);
            if (ip.length() > 0) {
                storage.setLastKnownBackendIp(ip);
            }
            LOG_DEBUG("# [Provisioning] Saved Wi-Fi SSID: %s (IP override: %s)\n", ssid.c_str(), ip.length() > 0 ? ip.c_str() : "none");
            server.send_P(200, "text/html", SAVED_HTML);
            provisioningSaved = true;
        } else {
            server.send(400, "text/plain", "SSID cannot be empty");
        }
    });

    server.begin();

    unsigned long startMs = millis();
    while (!provisioningSaved) {
        server.handleClient();
        // If USB serial sends data, abort provisioning to let USB transport take over
        if (Serial.available()) {
            LOG_DEBUGLN("# [Provisioning] Data detected on USB Serial. Aborting AP mode.");
            break;
        }
        delay(10);
    }

    server.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    delay(100);

    return provisioningSaved;
}
#endif // ARDUINO

