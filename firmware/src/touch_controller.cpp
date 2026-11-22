#include "touch_controller.h"

TouchController::TouchController(TFT_eSPI& display)
    : tft(display),
      wasPressed(false),
      lastX(0),
      lastY(0),
      lastTouchTime(0) {
}

bool TouchController::begin() {
    uint16_t calData[5] = { 275, 3494, 361, 3500, 7 };
    tft.setTouch(calData);
    return true;
}

bool TouchController::pollTouch(int16_t& outX, int16_t& outY) {
    uint16_t rawX = 0, rawY = 0;
    bool pressed = tft.getTouch(&rawX, &rawY, 400); // 400 threshold

    if (pressed) {
        // Clamp to landscape 320x240 screen bounds
        if (rawX >= SCREEN_WIDTH) rawX = SCREEN_WIDTH - 1;
        if (rawY >= SCREEN_HEIGHT) rawY = SCREEN_HEIGHT - 1;

        outX = (int16_t)rawX;
        outY = (int16_t)rawY;
        lastX = outX;
        lastY = outY;
        lastTouchTime = millis();
        wasPressed = true;
        return true;
    } else {
        outX = lastX;
        outY = lastY;
        wasPressed = false;
        return false;
    }
}

void TouchController::calibrate() {
    tft.fillScreen(TFT_BLACK);
    tft.setTextColor(TFT_WHITE, TFT_BLACK);
    tft.setTextDatum(MC_DATUM);
    tft.drawString("Touch corners to calibrate", SCREEN_WIDTH / 2, SCREEN_HEIGHT / 2);

    uint16_t calData[5];
    tft.calibrateTouch(calData, TFT_MAGENTA, TFT_BLACK, 15);
    tft.setTouch(calData);
}
