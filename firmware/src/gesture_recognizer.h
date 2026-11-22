/**
 * PulseBox Touchscreen Gesture Recognizer
 * C++ port of simulator/gesture.js with identical mathematical thresholds:
 * - Swipe: travel > 45px, duration <= 350ms, horizontal dominant
 * - Tap: duration < 300ms, movement < 12px
 * - Hold: duration >= 2000ms within 15px radius; cancels on drift > 15px or release < 2000ms
 */

#ifndef GESTURE_RECOGNIZER_H
#define GESTURE_RECOGNIZER_H

#ifdef ARDUINO
#include <Arduino.h>
#else
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <math.h>
#endif
#include "config.h"

enum SwipeDirection {
    SWIPE_LEFT = -1,
    SWIPE_RIGHT = 1
};

typedef void (*SwipeCallback)(SwipeDirection dir, int16_t dx, unsigned long duration);
typedef void (*TapCallback)(int16_t x, int16_t y);
typedef void (*HoldStartCallback)(int16_t x, int16_t y);
typedef void (*HoldProgressCallback)(float progress, unsigned long elapsed, int16_t startX, int16_t startY);
typedef void (*HoldCompleteCallback)(int16_t startX, int16_t startY);
typedef void (*HoldCancelCallback)(const char* reason, unsigned long duration);

class GestureRecognizer {
public:
    GestureRecognizer();

    void setOnSwipe(SwipeCallback cb) { cbSwipe = cb; }
    void setOnTap(TapCallback cb) { cbTap = cb; }
    void setOnHoldStart(HoldStartCallback cb) { cbHoldStart = cb; }
    void setOnHoldProgress(HoldProgressCallback cb) { cbHoldProgress = cb; }
    void setOnHoldComplete(HoldCompleteCallback cb) { cbHoldComplete = cb; }
    void setOnHoldCancel(HoldCancelCallback cb) { cbHoldCancel = cb; }

    void touchStart(int16_t x, int16_t y, unsigned long timestamp = 0);
    void touchMove(int16_t x, int16_t y, unsigned long timestamp = 0);
    void touchEnd(int16_t x, int16_t y, unsigned long timestamp = 0);
    void tick(unsigned long timestamp = 0);
    void reset();

    bool isTouching() const { return touchActive; }
    bool isHoldActive() const { return isHolding; }

private:
    bool touchActive;
    int16_t startX;
    int16_t startY;
    int16_t currentX;
    int16_t currentY;
    unsigned long startTimestamp;
    bool isHolding;
    bool holdCompleted;

    SwipeCallback cbSwipe;
    TapCallback cbTap;
    HoldStartCallback cbHoldStart;
    HoldProgressCallback cbHoldProgress;
    HoldCompleteCallback cbHoldComplete;
    HoldCancelCallback cbHoldCancel;
};

#endif // GESTURE_RECOGNIZER_H
