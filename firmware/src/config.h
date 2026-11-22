/**
 * PulseBox ESP32 Firmware Configuration
 * Hardware Truth verified against physical hardware by user:
 * - Controller: ESP32 (WROOM-32 / esp32dev) [confirmed working on physical hardware]
 * - Display Controller: ILI9341 [confirmed working on physical hardware]
 * - Native Resolution: 240x320
 * - Orientation: Landscape 320x240 (tft.setRotation(1))
 * - Display SPI Pins: [confirmed working on physical hardware]
 *     MOSI: GPIO 23
 *     MISO: GPIO 19
 *     SCLK: GPIO 18
 *     CS:   GPIO 5  [Strapping Pin]
 *     DC:   GPIO 2  [Strapping Pin]
 *     RST:  GPIO 4
 * - SPI Frequency: 40 MHz
 * - Backlight Pin: GPIO 15 [Strapping Pin]
 * - Touch Controller: XPT2046 [confirmed working on physical hardware]
 *     TOUCH_CS:  GPIO 21 [confirmed working on physical hardware]
 *     TOUCH_IRQ: GPIO 22 [confirmed working on physical hardware]
 *
 * UNVERIFIED ITEMS:
 * - Wi-Fi connection and mDNS resolution (pulsebox.local) are UNVERIFIED on hardware.
 */

#ifndef CONFIG_H
#define CONFIG_H

#ifdef ARDUINO
#include <Arduino.h>

// secrets.h is only included if explicitly enabled via compile flag (-D USE_SECRETS_FALLBACK=1)
// to prevent silently bypassing the on-device Wi-Fi setup portal
#if defined(USE_SECRETS_FALLBACK) && USE_SECRETS_FALLBACK
#if __has_include("secrets.h")
#include "secrets.h"
#elif __has_include("secrets.example.h")
#include "secrets.example.h"
#endif
#endif
#else
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <math.h>
#endif

// =============================================================================
// Serial Protocol & Debug Logger Macros (Hygiene: '#' prefix for all debug logs)
// =============================================================================
#ifndef DISPLAY_TIMING_LOG
#define DISPLAY_TIMING_LOG 0
#endif

#ifdef ARDUINO
#define LOG_DEBUG(fmt, ...) Serial.printf("# " fmt "\n", ##__VA_ARGS__)
#define LOG_DEBUGLN(msg)    Serial.println("# " msg)
#else
#define LOG_DEBUG(fmt, ...) ((void)0)
#define LOG_DEBUGLN(msg)    ((void)0)
#endif

// =============================================================================
// Hardware Pins & Display Dimensions [confirmed working on physical hardware]
// =============================================================================
#define SCREEN_WIDTH          320
#define SCREEN_HEIGHT         240

#define PIN_TFT_MISO          19   // confirmed working on physical hardware
#define PIN_TFT_MOSI          23   // confirmed working on physical hardware
#define PIN_TFT_SCLK          18   // confirmed working on physical hardware
#define PIN_TFT_CS            5    // confirmed working on physical hardware
#define PIN_TFT_DC            2    // confirmed working on physical hardware
#define PIN_TFT_RST           4    // confirmed working on physical hardware
#define PIN_TFT_BL            15   // confirmed working on physical hardware

#define PIN_TOUCH_CS          21   // confirmed working on physical hardware
#define PIN_TOUCH_IRQ         22   // confirmed working on physical hardware

// =============================================================================
// Network & Backend Configuration
// =============================================================================
#ifndef WIFI_SSID
#define WIFI_SSID             ""
#endif

#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD         ""
#endif

#ifndef BACKEND_DEFAULT_HOST
#define BACKEND_DEFAULT_HOST  "pulsebox.local"
#endif

#ifndef BACKEND_PORT
#define BACKEND_PORT          5000
#endif

#ifndef BACKEND_WS_PATH
#define BACKEND_WS_PATH       "/ws/device"
#endif

#ifndef BACKEND_USE_SSL
#define BACKEND_USE_SSL       false
#endif

#ifndef BACKEND_RECONNECT_MS
#define BACKEND_RECONNECT_MS  3000
#endif

#ifndef HEARTBEAT_INTERVAL_MS
#define HEARTBEAT_INTERVAL_MS 15000
#endif

// =============================================================================
// Touch Gesture Recognizer Thresholds (Aligned with Simulator & Tests)
// =============================================================================
#define GESTURE_SWIPE_DX_MIN      45   // Minimum horizontal travel for swipe (px)
#define GESTURE_SWIPE_TIME_MAX    350  // Maximum duration for swipe (ms)
#define GESTURE_TAP_TIME_MAX      300  // Maximum duration for tap (ms)
#define GESTURE_TAP_MOVE_MAX      12   // Maximum movement for tap (px)
#define GESTURE_HOLD_RADIUS_MAX   15   // Maximum drift radius for hold (px)
#define GESTURE_HOLD_TIME_TARGET  2000 // Duration for hold confirmation (ms)
#define GESTURE_ARM_COUNTDOWN_MS  5000 // Duration for ARMED countdown (ms)

// =============================================================================
// Memory Limits & Protocol Constraints
// =============================================================================
#define JSON_BUFFER_SIZE          4096 // StaticJsonDocument<4096>
#define MAX_PROJECTS              8
#define PROJECT_NAME_MAX_LEN      16
#define NVS_NAMESPACE             "pulsebox"

// =============================================================================
// Action Slot Coordinates (Landscape 320x240)
// =============================================================================
#define ACTION_BAR_Y              196
#define ACTION_SLOT_Y             202
#define ACTION_SLOT_H             32

// GITHUB_AWS (two slots)
#define SLOT_PUSH_X               16
#define SLOT_PUSH_W               136
#define SLOT_DEPLOY_X             168
#define SLOT_DEPLOY_W             136

// GITHUB_ONLY (one centered slot)
#define SLOT_CENTER_X             70
#define SLOT_CENTER_W             180

// =============================================================================
// Backlight PWM Dimming (GPIO 15)
// =============================================================================
#define BACKLIGHT_PWM_CHANNEL     0
#define BACKLIGHT_PWM_FREQ        5000
#define BACKLIGHT_PWM_BITS        8
#define BACKLIGHT_DAY_DUTY        255
#define BACKLIGHT_NIGHT_DUTY      65   // ~25% brightness for night mode

#endif // CONFIG_H
