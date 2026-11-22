#include "gesture_recognizer.h"
#include <math.h>
#include <stdlib.h>

#ifndef ARDUINO
static unsigned long dummyMillis = 0;
static inline unsigned long millis() {
    return dummyMillis;
}
#endif

GestureRecognizer::GestureRecognizer()
    : touchActive(false),
      startX(0),
      startY(0),
      currentX(0),
      currentY(0),
      startTimestamp(0),
      isHolding(false),
      holdCompleted(false),
      cbSwipe(nullptr),
      cbTap(nullptr),
      cbHoldStart(nullptr),
      cbHoldProgress(nullptr),
      cbHoldComplete(nullptr),
      cbHoldCancel(nullptr) {
}

void GestureRecognizer::reset() {
    touchActive = false;
    startX = 0;
    startY = 0;
    currentX = 0;
    currentY = 0;
    startTimestamp = 0;
    isHolding = false;
    holdCompleted = false;
}

void GestureRecognizer::touchStart(int16_t x, int16_t y, unsigned long timestamp) {
    if (timestamp == 0) timestamp = millis();

    touchActive = true;
    startX = x;
    startY = y;
    currentX = x;
    currentY = y;
    startTimestamp = timestamp;
    isHolding = true;
    holdCompleted = false;

    if (cbHoldStart) {
        cbHoldStart(x, y);
    }
}

void GestureRecognizer::touchMove(int16_t x, int16_t y, unsigned long timestamp) {
    if (!touchActive) return;
    if (timestamp == 0) timestamp = millis();

    currentX = x;
    currentY = y;

    int16_t dx = x - startX;
    int16_t dy = y - startY;
    float dist = sqrtf((float)(dx * dx + dy * dy));

    if (isHolding && !holdCompleted) {
        if (dist > GESTURE_HOLD_RADIUS_MAX) {
            isHolding = false;
            unsigned long elapsed = timestamp - startTimestamp;
            if (cbHoldCancel) {
                cbHoldCancel("MOVED_TOO_FAR", elapsed);
            }
        } else {
            unsigned long elapsed = timestamp - startTimestamp;
            float progress = (float)elapsed / (float)GESTURE_HOLD_TIME_TARGET;
            if (progress > 1.0f) progress = 1.0f;

            if (cbHoldProgress) {
                cbHoldProgress(progress, elapsed, startX, startY);
            }

            if (elapsed >= GESTURE_HOLD_TIME_TARGET) {
                isHolding = false;
                holdCompleted = true;
                if (cbHoldComplete) {
                    cbHoldComplete(startX, startY);
                }
            }
        }
    }
}

void GestureRecognizer::tick(unsigned long timestamp) {
    if (!touchActive || !isHolding || holdCompleted) return;
    if (timestamp == 0) timestamp = millis();

    unsigned long elapsed = timestamp - startTimestamp;
    float progress = (float)elapsed / (float)GESTURE_HOLD_TIME_TARGET;
    if (progress > 1.0f) progress = 1.0f;

    if (cbHoldProgress) {
        cbHoldProgress(progress, elapsed, startX, startY);
    }

    if (elapsed >= GESTURE_HOLD_TIME_TARGET) {
        isHolding = false;
        holdCompleted = true;
        if (cbHoldComplete) {
            cbHoldComplete(startX, startY);
        }
    }
}

void GestureRecognizer::touchEnd(int16_t x, int16_t y, unsigned long timestamp) {
    if (!touchActive) return;
    if (timestamp == 0) timestamp = millis();

    currentX = x;
    currentY = y;

    unsigned long duration = timestamp - startTimestamp;
    int16_t dx = x - startX;
    int16_t dy = y - startY;
    float dist = sqrtf((float)(dx * dx + dy * dy));

    if (holdCompleted) {
        touchActive = false;
        return;
    }

    if (isHolding) {
        isHolding = false;
        if (cbHoldCancel) {
            cbHoldCancel("RELEASED_EARLY", duration);
        }
    }

    // 1. Check SWIPE: |dx| > 45px, duration <= 350ms, horizontal dominant (|dx| > |dy|)
    if (abs(dx) > GESTURE_SWIPE_DX_MIN &&
        duration <= GESTURE_SWIPE_TIME_MAX &&
        abs(dx) > abs(dy)) {
        SwipeDirection dir = (dx > 0) ? SWIPE_RIGHT : SWIPE_LEFT;
        if (cbSwipe) {
            cbSwipe(dir, dx, duration);
        }
        touchActive = false;
        return;
    }

    // 2. Check TAP: duration < 300ms, movement < 12px
    if (duration < GESTURE_TAP_TIME_MAX && dist < GESTURE_TAP_MOVE_MAX) {
        if (cbTap) {
            cbTap(startX, startY);
        }
        touchActive = false;
        return;
    }

    touchActive = false;
}
