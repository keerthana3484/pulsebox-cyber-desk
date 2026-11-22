#include <unity.h>
#include <string>
#include <vector>
#include "action_state_machine.h"

// Injected Clock state for zero-sleep deterministic testing
static unsigned long mockClockMillis = 1000;

static unsigned long getMockClock() {
    return mockClockMillis;
}

static void advanceClock(unsigned long deltaMs) {
    mockClockMillis += deltaMs;
}

// Captured callback events
static struct {
    int requestCount;
    std::string lastReqActionId;
    std::string lastReqProjectId;
    std::string lastReqAction;

    int confirmCount;
    std::string lastConfActionId;
    std::string lastConfProjectId;
    std::string lastConfAction;

    int ackCount;
    std::string lastAckActionId;
    std::string lastAckProjectId;
} capturedEvents;

static void resetCaptured() {
    mockClockMillis = 1000;
    capturedEvents.requestCount = 0;
    capturedEvents.lastReqActionId = "";
    capturedEvents.lastReqProjectId = "";
    capturedEvents.lastReqAction = "";

    capturedEvents.confirmCount = 0;
    capturedEvents.lastConfActionId = "";
    capturedEvents.lastConfProjectId = "";
    capturedEvents.lastConfAction = "";

    capturedEvents.ackCount = 0;
    capturedEvents.lastAckActionId = "";
    capturedEvents.lastAckProjectId = "";
}

static void onRequest(const std::string& actId, const std::string& projId, const std::string& act) {
    capturedEvents.requestCount++;
    capturedEvents.lastReqActionId = actId;
    capturedEvents.lastReqProjectId = projId;
    capturedEvents.lastReqAction = act;
}

static void onConfirm(const std::string& actId, const std::string& projId, const std::string& act) {
    capturedEvents.confirmCount++;
    capturedEvents.lastConfActionId = actId;
    capturedEvents.lastConfProjectId = projId;
    capturedEvents.lastConfAction = act;
}

static void onAck(const std::string& actId, const std::string& projId) {
    capturedEvents.ackCount++;
    capturedEvents.lastAckActionId = actId;
    capturedEvents.lastAckProjectId = projId;
}

static ProjectData createProject(const std::string& id, const std::string& type, bool awsAllowed = false, float cost = 0.0f, float budget = 100.0f) {
    ProjectData p;
    p.id = id;
    p.name = id;
    p.type = type;
    p.status = "GREEN";
    p.mascot_mood = "HAPPY";
    p.has_cost = (cost > 0.0f);
    p.monthly_cost = cost;
    p.monthly_budget = budget;
    p.streak = 5;
    p.has_uncommitted = false;
    p.budget_state = "OK";
    p.alert = "NONE";
    p.tree_stage = "GROWN";
    p.cost_stale = false;
    p.aws_deploy_allowed = awsAllowed;
    return p;
}

void setUp(void) {
    resetCaptured();
}

void tearDown(void) {
}

// ---------------------------------------------------------------------------
// 1. Touch Arm-Then-Confirm for Git Push
// ---------------------------------------------------------------------------

void test_push_tap_arms_action(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);

    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    // Initial state is IDLE
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IDLE, fsm.getState());

    // Tap push slot (coordinates: X=100, Y=210)
    bool handled = fsm.handleTap(100, 210, proj);
    TEST_ASSERT_TRUE(handled);

    // State must be ARMED for PUSH_GITHUB with 5000ms countdown
    TEST_ASSERT_EQUAL_INT(ACT_STATE_ARMED, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("ARMED", fsm.getStateString().c_str());
    TEST_ASSERT_EQUAL_INT(ACT_TYPE_PUSH, fsm.getActionType());
    TEST_ASSERT_EQUAL_STRING("PUSH_GITHUB", fsm.getActionString().c_str());
    TEST_ASSERT_EQUAL_UINT32(5000, fsm.getRemainingMs());
    TEST_ASSERT_FALSE(fsm.getActionId().empty());

    // At arm time, no network request has been sent yet
    TEST_ASSERT_EQUAL_INT(0, capturedEvents.requestCount);
}

void test_push_countdown_ticks_with_injected_clock(void) {
    ActionStateMachine fsm(getMockClock);
    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    fsm.handleTap(100, 210, proj);
    TEST_ASSERT_EQUAL_UINT32(5000, fsm.getRemainingMs());

    // Advance mock clock by 2000ms with zero real sleep
    advanceClock(2000);
    bool expired = fsm.tick(getMockClock());

    TEST_ASSERT_FALSE(expired);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_ARMED, fsm.getState());
    TEST_ASSERT_EQUAL_UINT32(3000, fsm.getRemainingMs());
}

void test_push_hold_2s_while_armed_confirms(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);
    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    // 1. Tap to ARM
    fsm.handleTap(100, 210, proj);
    std::string expectedActionId = fsm.getActionId();

    // 2. Advance clock during 2-second hold
    advanceClock(2000);
    fsm.tick(getMockClock());

    // 3. Hold complete on PUSH confirms the action!
    bool confirmed = fsm.handleHoldComplete("PUSH", proj);
    TEST_ASSERT_TRUE(confirmed);

    // State becomes DISPATCHING
    TEST_ASSERT_EQUAL_INT(ACT_STATE_DISPATCHING, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("DISPATCHING", fsm.getStateString().c_str());

    // Exactly 1 request dispatched with matching action_id and PUSH_GITHUB action
    TEST_ASSERT_EQUAL_INT(1, capturedEvents.requestCount);
    TEST_ASSERT_EQUAL_STRING(expectedActionId.c_str(), capturedEvents.lastReqActionId.c_str());
    TEST_ASSERT_EQUAL_STRING("sandbox", capturedEvents.lastReqProjectId.c_str());
    TEST_ASSERT_EQUAL_STRING("PUSH_GITHUB", capturedEvents.lastReqAction.c_str());
}

void test_push_never_triggers_aws_deploy(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);
    fsm.setOnSendConfirm(onConfirm);

    // Even on a project with GITHUB_AWS and aws_deploy_allowed=true:
    ProjectData proj = createProject("core-api", "GITHUB_AWS", true);

    // Arm push (X=50, Y=210 is push slot)
    fsm.handleTap(50, 210, proj);
    TEST_ASSERT_EQUAL_STRING("PUSH_GITHUB", fsm.getActionString().c_str());

    // Hold 2s to confirm push
    advanceClock(2000);
    fsm.tick(getMockClock());
    fsm.handleHoldComplete("PUSH", proj);

    // Request is strictly PUSH_GITHUB, zero DEPLOY_AWS requests or confirms
    TEST_ASSERT_EQUAL_STRING("PUSH_GITHUB", capturedEvents.lastReqAction.c_str());
    TEST_ASSERT_EQUAL_INT(0, capturedEvents.confirmCount);
}

void test_push_5s_timeout_auto_disarms(void) {
    ActionStateMachine fsm(getMockClock);
    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    fsm.handleTap(100, 210, proj);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_ARMED, fsm.getState());

    // Injected clock advances past 5000ms without confirmation
    advanceClock(5001);
    bool expired = fsm.tick(getMockClock());

    TEST_ASSERT_TRUE(expired);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IDLE, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("IDLE", fsm.getStateString().c_str());
    TEST_ASSERT_EQUAL_UINT32(0, fsm.getRemainingMs());
    // CRITICAL: action_id must be completely purged to prevent stale confirm
    TEST_ASSERT_EQUAL_STRING("", fsm.getActionId().c_str());
}

void test_confirm_rejected_after_timeout_or_stale(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);
    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    fsm.handleTap(100, 210, proj);

    // Timeout expires
    advanceClock(6000);
    fsm.tick(getMockClock());
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IDLE, fsm.getState());

    // Attempting 2s hold after timeout must be rejected!
    bool result = fsm.handleHoldComplete("PUSH", proj);
    TEST_ASSERT_FALSE(result);
    TEST_ASSERT_EQUAL_INT(0, capturedEvents.requestCount);
}

// ---------------------------------------------------------------------------
// 2. Connection Drop Auto-Disarm & Stale Action ID Purging
// ---------------------------------------------------------------------------

void test_disconnect_disarms_and_clears_action_id(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);
    ProjectData proj = createProject("sandbox", "GITHUB_ONLY", false);

    // Arm push
    fsm.handleTap(100, 210, proj);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_ARMED, fsm.getState());
    TEST_ASSERT_FALSE(fsm.getActionId().empty());

    // USB connection drops while ARMED
    bool disarmed = fsm.handleDisconnect();
    TEST_ASSERT_TRUE(disarmed);

    // Immediately reset to IDLE and action_id purged
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IDLE, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("", fsm.getActionId().c_str());
    TEST_ASSERT_EQUAL_UINT32(0, fsm.getRemainingMs());

    // If hold completes after reconnect, no request can be sent
    bool holdAfterDisconnect = fsm.handleHoldComplete("PUSH", proj);
    TEST_ASSERT_FALSE(holdAfterDisconnect);
    TEST_ASSERT_EQUAL_INT(0, capturedEvents.requestCount);
}

// ---------------------------------------------------------------------------
// 3. Project-Level AWS Deploy Gating
// ---------------------------------------------------------------------------

void test_aws_deploy_slot_blocked_when_not_allowed(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);

    // Project has type GITHUB_AWS, but aws_deploy_allowed = false
    ProjectData proj = createProject("web-portal", "GITHUB_AWS", false);

    // Hit detection on deploy slot coordinates (X=260, Y=210) must return ""
    // because deploy slot is not rendered and only centered push slot exists (70..250)
    std::string slot = fsm.getSlotAt(260, 210, proj);
    TEST_ASSERT_EQUAL_STRING("", slot.c_str());

    // Hit detection on push coordinates must return "PUSH"
    std::string pushSlot = fsm.getSlotAt(50, 210, proj);
    TEST_ASSERT_EQUAL_STRING("PUSH", pushSlot.c_str());

    // Direct attempt to hold complete on DEPLOY must fail
    bool deployAttempt = fsm.handleHoldComplete("DEPLOY", proj);
    TEST_ASSERT_TRUE(deployAttempt);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_FAILED, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("ERR_FORBIDDEN_PROJECT_TYPE", fsm.getErrorCode().c_str());
    TEST_ASSERT_EQUAL_INT(0, capturedEvents.requestCount);
}

void test_aws_deploy_slot_accessible_when_allowed(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendRequest(onRequest);
    fsm.setOnSendConfirm(onConfirm);

    // Project has aws_deploy_allowed = true
    ProjectData proj = createProject("core-api", "GITHUB_AWS", true);

    std::string slot = fsm.getSlotAt(200, 210, proj);
    TEST_ASSERT_EQUAL_STRING("DEPLOY", slot.c_str());

    // Hold 2s on deploy arms DEPLOY_AWS
    bool armed = fsm.handleHoldComplete("DEPLOY", proj);
    TEST_ASSERT_TRUE(armed);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_ARMED, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("DEPLOY_AWS", fsm.getActionString().c_str());

    // Tap confirms deploy
    bool confirmed = fsm.handleTap(200, 210, proj);
    TEST_ASSERT_TRUE(confirmed);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IN_PROGRESS, fsm.getState());
    TEST_ASSERT_EQUAL_INT(1, capturedEvents.confirmCount);
    TEST_ASSERT_EQUAL_STRING("DEPLOY_AWS", capturedEvents.lastConfAction.c_str());
}

void test_view_only_project_blocks_actions(void) {
    ActionStateMachine fsm(getMockClock);
    ProjectData proj = createProject("docs-wiki", "VIEW_ONLY", false);

    // Both push and deploy are forbidden
    bool tapResult = fsm.handleTap(100, 210, proj);
    // Tap on VIEW_ONLY returns false (no slot hit)
    TEST_ASSERT_FALSE(tapResult);

    // Direct hold attempt on PUSH fails
    fsm.handleHoldComplete("PUSH", proj);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_FAILED, fsm.getState());
    TEST_ASSERT_EQUAL_STRING("ERR_FORBIDDEN_PROJECT_TYPE", fsm.getErrorCode().c_str());
}

void test_failure_dismissal_sends_ack(void) {
    ActionStateMachine fsm(getMockClock);
    fsm.setOnSendAck(onAck);
    ProjectData proj = createProject("test", "GITHUB_ONLY", false);

    // Put into failed state
    fsm.handleActionState("FAILED", "PUSH_GITHUB", "act_failed_123", 0, "ERR_BUDGET_EXCEEDED");
    TEST_ASSERT_EQUAL_INT(ACT_STATE_FAILED, fsm.getState());

    // Tap anywhere dismisses failure alarm and sends ACK
    bool dismissed = fsm.handleTap(50, 50, proj);
    TEST_ASSERT_TRUE(dismissed);
    TEST_ASSERT_EQUAL_INT(ACT_STATE_IDLE, fsm.getState());
    TEST_ASSERT_EQUAL_INT(1, capturedEvents.ackCount);
    TEST_ASSERT_EQUAL_STRING("act_failed_123", capturedEvents.lastAckActionId.c_str());
}

// ---------------------------------------------------------------------------
// Unity Runner
// ---------------------------------------------------------------------------

int main(int argc, char **argv) {
    UNITY_BEGIN();

    // 1. Push arm-then-confirm
    RUN_TEST(test_push_tap_arms_action);
    RUN_TEST(test_push_countdown_ticks_with_injected_clock);
    RUN_TEST(test_push_hold_2s_while_armed_confirms);
    RUN_TEST(test_push_never_triggers_aws_deploy);
    RUN_TEST(test_push_5s_timeout_auto_disarms);
    RUN_TEST(test_confirm_rejected_after_timeout_or_stale);

    // 2. Disconnect & stale id purging
    RUN_TEST(test_disconnect_disarms_and_clears_action_id);

    // 3. AWS Deploy gating
    RUN_TEST(test_aws_deploy_slot_blocked_when_not_allowed);
    RUN_TEST(test_aws_deploy_slot_accessible_when_allowed);
    RUN_TEST(test_view_only_project_blocks_actions);
    RUN_TEST(test_failure_dismissal_sends_ack);

    return UNITY_END();
}
