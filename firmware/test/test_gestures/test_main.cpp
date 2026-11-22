#include <unity.h>
#include <string.h>
#include <math.h>
#include <vector>
#include "gesture_recognizer.h"

// State variables for capturing callbacks
static struct {
    bool swiped;
    SwipeDirection swipeDir;
    int16_t swipeDx;
    unsigned long swipeDur;

    bool tapped;
    int16_t tapX;
    int16_t tapY;

    bool holdCompleted;
    int16_t holdCompleteX;
    int16_t holdCompleteY;

    bool holdCancelled;
    char cancelReason[32];
    unsigned long cancelDur;

    std::vector<float> progressTicks;
    float lastProgress;
} testState;

static void resetState() {
    testState.swiped = false;
    testState.swipeDir = SWIPE_RIGHT;
    testState.swipeDx = 0;
    testState.swipeDur = 0;

    testState.tapped = false;
    testState.tapX = 0;
    testState.tapY = 0;

    testState.holdCompleted = false;
    testState.holdCompleteX = 0;
    testState.holdCompleteY = 0;

    testState.holdCancelled = false;
    memset(testState.cancelReason, 0, sizeof(testState.cancelReason));
    testState.cancelDur = 0;

    testState.progressTicks.clear();
    testState.lastProgress = 0.0f;
}

static void onSwipe(SwipeDirection dir, int16_t dx, unsigned long duration) {
    testState.swiped = true;
    testState.swipeDir = dir;
    testState.swipeDx = dx;
    testState.swipeDur = duration;
}

static void onTap(int16_t x, int16_t y) {
    testState.tapped = true;
    testState.tapX = x;
    testState.tapY = y;
}

static void onHoldStart(int16_t x, int16_t y) {
}

static void onHoldProgress(float progress, unsigned long elapsed, int16_t startX, int16_t startY) {
    testState.progressTicks.push_back(progress);
    testState.lastProgress = progress;
}

static void onHoldComplete(int16_t startX, int16_t startY) {
    testState.holdCompleted = true;
    testState.holdCompleteX = startX;
    testState.holdCompleteY = startY;
}

static void onHoldCancel(const char* reason, unsigned long duration) {
    testState.holdCancelled = true;
    strncpy(testState.cancelReason, reason, sizeof(testState.cancelReason) - 1);
    testState.cancelDur = duration;
}

static void setupRecognizer(GestureRecognizer& r) {
    resetState();
    r.setOnSwipe(onSwipe);
    r.setOnTap(onTap);
    r.setOnHoldStart(onHoldStart);
    r.setOnHoldProgress(onHoldProgress);
    r.setOnHoldComplete(onHoldComplete);
    r.setOnHoldCancel(onHoldCancel);
}

void setUp(void) {
    resetState();
}

void tearDown(void) {
}

void test_swipe_right() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.touchMove(155, 102, 1150);
    r.touchEnd(155, 102, 1200);

    TEST_ASSERT_TRUE_MESSAGE(testState.swiped, "Swipe right should be detected");
    TEST_ASSERT_EQUAL_INT(SWIPE_RIGHT, testState.swipeDir);
    TEST_ASSERT_EQUAL_INT16(55, testState.swipeDx);
    TEST_ASSERT_EQUAL_UINT32(200, testState.swipeDur);
}

void test_swipe_left() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(150, 100, 1000);
    r.touchMove(90, 100, 1100);
    r.touchEnd(90, 100, 1150);

    TEST_ASSERT_TRUE_MESSAGE(testState.swiped, "Swipe left should be detected");
    TEST_ASSERT_EQUAL_INT(SWIPE_LEFT, testState.swipeDir);
    TEST_ASSERT_EQUAL_INT16(-60, testState.swipeDx);
    TEST_ASSERT_EQUAL_UINT32(150, testState.swipeDur);
}

void test_swipe_min_travel() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.touchEnd(140, 100, 1200); // dx = 40 <= 45

    TEST_ASSERT_FALSE_MESSAGE(testState.swiped, "Should not swipe for dx <= 45px");
}

void test_swipe_max_duration() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.touchEnd(180, 100, 1400); // dx = 80, but duration = 400ms > 350ms

    TEST_ASSERT_FALSE_MESSAGE(testState.swiped, "Should not swipe for duration > 350ms");
}

void test_tap_success() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(80, 80, 1000);
    r.touchMove(84, 83, 1100); // movement = sqrt(16+9) = 5px < 12px
    r.touchEnd(84, 83, 1150); // duration = 150ms < 300ms

    TEST_ASSERT_TRUE_MESSAGE(testState.tapped, "Tap should be recognized");
    TEST_ASSERT_EQUAL_INT16(80, testState.tapX);
    TEST_ASSERT_EQUAL_INT16(80, testState.tapY);
}

void test_tap_max_duration() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(80, 80, 1000);
    r.touchEnd(82, 82, 1350); // duration = 350ms >= 300ms

    TEST_ASSERT_FALSE_MESSAGE(testState.tapped, "Should not tap when duration >= 300ms");
}

void test_tap_max_movement() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(80, 80, 1000);
    r.touchEnd(95, 80, 1100); // movement = 15px >= 12px

    TEST_ASSERT_FALSE_MESSAGE(testState.tapped, "Should not tap when movement >= 12px");
}

void test_hold_1800ms_release_cancels() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.tick(1500); // at 500ms
    r.tick(2000); // at 1000ms
    r.tick(2500); // at 1500ms
    r.touchEnd(103, 102, 2800); // released at 1800ms (1.8s)

    TEST_ASSERT_FALSE_MESSAGE(testState.holdCompleted, "1.8s hold must NOT complete");
    TEST_ASSERT_TRUE_MESSAGE(testState.holdCancelled, "Cancel callback should be triggered");
    TEST_ASSERT_EQUAL_STRING("RELEASED_EARLY", testState.cancelReason);
    TEST_ASSERT_EQUAL_UINT32(1800, testState.cancelDur);
    TEST_ASSERT_TRUE_MESSAGE(testState.progressTicks.size() > 0, "Progress should have been emitted during hold");
}

void test_hold_2000ms_completes() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.tick(2000); // 1000ms
    r.tick(3000); // 2000ms (reaches 2.0s target)

    TEST_ASSERT_TRUE_MESSAGE(testState.holdCompleted, "2.0s hold must complete");
    TEST_ASSERT_FLOAT_WITHIN(0.001f, 1.0f, testState.lastProgress);
}

void test_hold_drift_cancels() {
    GestureRecognizer r;
    setupRecognizer(r);

    r.touchStart(100, 100, 1000);
    r.touchMove(110, 100, 1200); // dist = 10 <= 15
    TEST_ASSERT_FALSE_MESSAGE(testState.holdCancelled, "Should still be holding within 15px");

    r.touchMove(120, 100, 1400); // dist = 20 > 15px radius
    TEST_ASSERT_TRUE_MESSAGE(testState.holdCancelled, "Should cancel when moving outside 15px radius");
    TEST_ASSERT_EQUAL_STRING("MOVED_TOO_FAR", testState.cancelReason);
    TEST_ASSERT_FALSE_MESSAGE(testState.holdCompleted, "Hold must not be completed after drift");
}

int main(int argc, char **argv) {
    UNITY_BEGIN();
    RUN_TEST(test_swipe_right);
    RUN_TEST(test_swipe_left);
    RUN_TEST(test_swipe_min_travel);
    RUN_TEST(test_swipe_max_duration);
    RUN_TEST(test_tap_success);
    RUN_TEST(test_tap_max_duration);
    RUN_TEST(test_tap_max_movement);
    RUN_TEST(test_hold_1800ms_release_cancels);
    RUN_TEST(test_hold_2000ms_completes);
    RUN_TEST(test_hold_drift_cancels);
    return UNITY_END();
}
