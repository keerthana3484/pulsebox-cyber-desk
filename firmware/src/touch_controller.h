/**
 * PulseBox Touch Controller Driver
 * Interfaces with SPI Touch Controller (XPT2046) via TFT_eSPI or direct SPI,
 * applying debouncing and coordinate clamping for 320x240 landscape layout.
 */

#ifndef TOUCH_CONTROLLER_H
#define TOUCH_CONTROLLER_H

#include <Arduino.h>
#include <TFT_eSPI.h>
#include "config.h"

class TouchController {
public:
    TouchController(TFT_eSPI& tft);

    bool begin();
    bool pollTouch(int16_t& outX, int16_t& outY);
    void calibrate();

private:
    TFT_eSPI& tft;
    bool wasPressed;
    int16_t lastX;
    int16_t lastY;
    unsigned long lastTouchTime;
};

#endif // TOUCH_CONTROLLER_H
