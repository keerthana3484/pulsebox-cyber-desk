/**
 * PulseBox Action State Machine (Phase 3 & Stage 2 Verified Specification)
 * 
 * Hardware-safe, zero-sleep, deterministic action state machine:
 * - Touch arm-then-confirm for Git push:
 *     1. Tap push slot -> ARMS push (5000ms countdown window, unique action_id)
 *     2. Hold 2s while ARMED -> CONFIRMS push, dispatches PUSH_GITHUB
 *     3. 5s countdown expiration -> auto-disarms to IDLE, clears action_id
 * - Two-step deploy confirmation for AWS (hold 2s to arm + tap to confirm within 5s)
 * - Strict project-level AWS gating: deploy slot rendered and hittable ONLY when aws_deploy_allowed == true
 * - Absolute action isolation: Git push NEVER triggers AWS deploy
 * - Connection drop auto-disarm: immediately resets to IDLE and wipes action_id, preventing stale CONFIRM
 * - Injected clock abstraction for instant Unity native testing without time.sleep
 */

#ifndef ACTION_STATE_MACHINE_H
#define ACTION_STATE_MACHINE_H

#include <string>
#include <functional>
#include <stdint.h>
#include <cstdio>
#include "config.h"

#ifdef ARDUINO
#include <Arduino.h>
#include "display_renderer.h"
#define FSM_STR String
#else
#include <string>
#define FSM_STR std::string

struct ProjectData {
    std::string id;
    std::string name;
    std::string type;            // "VIEW_ONLY", "GITHUB_ONLY", "GITHUB_AWS"
    std::string status;          // "GREEN", "AMBER", "RED", "NO_CI"
    std::string mascot_mood;     // "HAPPY", "CAUTIOUS", "PANIC", "SLEEPING"
    bool has_cost;
    float monthly_cost;
    float monthly_budget;
    int streak;
    std::string deploy_history[5];
    bool has_uncommitted;
    std::string budget_state;
    std::string alert;
    std::string tree_stage;
    bool cost_stale;
    bool aws_deploy_allowed;
};
#endif

enum ActionStateEnum {
    ACT_STATE_IDLE = 0,
    ACT_STATE_ARMED,
    ACT_STATE_DISPATCHING,
    ACT_STATE_IN_PROGRESS,
    ACT_STATE_SUCCESS,
    ACT_STATE_FAILED
};

enum ActionTypeEnum {
    ACT_TYPE_NONE = 0,
    ACT_TYPE_PUSH,
    ACT_TYPE_DEPLOY
};

class ActionStateMachine {
public:
    typedef unsigned long (*ClockFn)();
    typedef std::function<void(const FSM_STR& actionId, const FSM_STR& projectId, const FSM_STR& action)> SendRequestFn;
    typedef std::function<void(const FSM_STR& actionId, const FSM_STR& projectId, const FSM_STR& action)> SendConfirmFn;
    typedef std::function<void(const FSM_STR& actionId, const FSM_STR& projectId)> SendAckFn;

    ActionStateMachine(ClockFn clockFn = nullptr)
        : clock(clockFn),
          state(ACT_STATE_IDLE),
          actionType(ACT_TYPE_NONE),
          actionId(""),
          armedAt(0),
          remainingMs(0),
          errorCode(""),
          focusedSlot(""),
          holdSlot(""),
          holdProgress(0.0f),
          onSendRequest(nullptr),
          onSendConfirm(nullptr),
          onSendAck(nullptr) {}

    void setClock(ClockFn clockFn) { clock = clockFn; }
    void setOnSendRequest(SendRequestFn fn) { onSendRequest = fn; }
    void setOnSendConfirm(SendConfirmFn fn) { onSendConfirm = fn; }
    void setOnSendAck(SendAckFn fn) { onSendAck = fn; }

    unsigned long now() const {
        if (clock) return clock();
#ifdef ARDUINO
        return millis();
#else
        return 0;
#endif
    }

    ActionStateEnum getState() const { return state; }
    FSM_STR getStateString() const {
        switch (state) {
            case ACT_STATE_ARMED: return "ARMED";
            case ACT_STATE_DISPATCHING: return "DISPATCHING";
            case ACT_STATE_IN_PROGRESS: return "IN_PROGRESS";
            case ACT_STATE_SUCCESS: return "SUCCESS";
            case ACT_STATE_FAILED: return "FAILED";
            case ACT_STATE_IDLE:
            default: return "IDLE";
        }
    }

    ActionTypeEnum getActionType() const { return actionType; }
    FSM_STR getActionString() const {
        switch (actionType) {
            case ACT_TYPE_PUSH: return "PUSH_GITHUB";
            case ACT_TYPE_DEPLOY: return "DEPLOY_AWS";
            case ACT_TYPE_NONE:
            default: return "";
        }
    }

    FSM_STR getActionId() const { return actionId; }
    unsigned long getRemainingMs() const { return remainingMs; }
    FSM_STR getErrorCode() const { return errorCode; }
    FSM_STR getFocusedSlot() const { return focusedSlot; }
    FSM_STR getHoldSlot() const { return holdSlot; }
    float getHoldProgress() const { return holdProgress; }

    void setHoldSlot(const FSM_STR& slot) { holdSlot = slot; }
    void setHoldProgress(float p) { holdProgress = p; }
    void setFocusedSlot(const FSM_STR& slot) { focusedSlot = slot; }

    FSM_STR generateActionId() {
        static uint32_t counter = 1;
        char buf[32];
        unsigned long t = now();
        snprintf(buf, sizeof(buf), "act_%08lx", (unsigned long)(t ^ (counter++ * 2654435761u)));
        return FSM_STR(buf);
    }

    FSM_STR getSlotAt(int16_t x, int16_t y, const ProjectData& p) {
        if (y < ACTION_BAR_Y) return "";
        if (p.type == "VIEW_ONLY") return "";

        bool hasDeploy = (p.type == "GITHUB_AWS" && p.aws_deploy_allowed);

        if (!hasDeploy) {
            // Push slot only
            if ((x >= SLOT_CENTER_X && x <= (SLOT_CENTER_X + SLOT_CENTER_W)) ||
                (x >= SLOT_PUSH_X && x <= (SLOT_PUSH_X + SLOT_PUSH_W))) {
                if (y >= ACTION_SLOT_Y && y <= (ACTION_SLOT_Y + ACTION_SLOT_H)) {
                    return "PUSH";
                }
            }
            return "";
        }

        // Both PUSH and DEPLOY exist
        if (x >= SLOT_PUSH_X && x <= (SLOT_PUSH_X + SLOT_PUSH_W) &&
            y >= ACTION_SLOT_Y && y <= (ACTION_SLOT_Y + ACTION_SLOT_H)) {
            return "PUSH";
        }
        if (x >= SLOT_DEPLOY_X && x <= (SLOT_DEPLOY_X + SLOT_DEPLOY_W) &&
            y >= ACTION_SLOT_Y && y <= (ACTION_SLOT_Y + ACTION_SLOT_H)) {
            return "DEPLOY";
        }
        return "";
    }

    bool handleTap(int16_t x, int16_t y, const ProjectData& proj) {
        // 1. Failure dismissal
        if (state == ACT_STATE_FAILED) {
            LOG_DEBUG("[TAP] Failure alarm dismissed for project %s", proj.name.c_str());
            if (onSendAck && actionId.length() > 0) {
                onSendAck(actionId, proj.id);
            }
            resetToIdle();
            return true;
        }

        // 2. Tapping while ARMED
        if (state == ACT_STATE_ARMED) {
            FSM_STR hitSlot = getSlotAt(x, y, proj);
            if (actionType == ACT_TYPE_DEPLOY && hitSlot == "DEPLOY") {
                // Tap confirms deploy
                LOG_DEBUG("[TAP] Deploy CONFIRMED for project %s", proj.name.c_str());
                if (onSendConfirm && actionId.length() > 0) {
                    onSendConfirm(actionId, proj.id, "DEPLOY_AWS");
                }
                state = ACT_STATE_IN_PROGRESS;
                return true;
            }
            // For PUSH_GITHUB: Tap does NOT confirm. Push confirmation requires 2s hold.
            return false;
        }

        // 3. IDLE state: Tap slot to arm or focus
        FSM_STR hitSlot = getSlotAt(x, y, proj);
        if (hitSlot == "PUSH") {
            if (proj.type == "VIEW_ONLY") {
                state = ACT_STATE_FAILED;
                errorCode = "ERR_FORBIDDEN_PROJECT_TYPE";
                return true;
            }

            // TAP TO ARM PUSH!
            state = ACT_STATE_ARMED;
            actionType = ACT_TYPE_PUSH;
            actionId = generateActionId();
            armedAt = now();
            remainingMs = GESTURE_ARM_COUNTDOWN_MS;
            focusedSlot = "PUSH";
            LOG_DEBUG("[TAP] Push ARMED for project %s (action_id=%s, 5s timeout)", proj.name.c_str(), actionId.c_str());
            return true;
        } else if (hitSlot == "DEPLOY") {
            if (!proj.aws_deploy_allowed || proj.type != "GITHUB_AWS") {
                state = ACT_STATE_FAILED;
                errorCode = "ERR_FORBIDDEN_PROJECT_TYPE";
                return true;
            }
            focusedSlot = (focusedSlot == "DEPLOY") ? "" : "DEPLOY";
            return true;
        } else {
            focusedSlot = "";
            return false;
        }
    }

    bool handleHoldComplete(const FSM_STR& completedSlot, const ProjectData& proj) {
        if (completedSlot.length() == 0) return false;

        holdSlot = "";
        holdProgress = 0.0f;

        if (completedSlot == "PUSH") {
            if (proj.type == "VIEW_ONLY") {
                state = ACT_STATE_FAILED;
                errorCode = "ERR_FORBIDDEN_PROJECT_TYPE";
                return true;
            }

            // Push requires prior ARMED state:
            // Tap the push slot to arm -> Hold 2s while armed to confirm!
            if (state == ACT_STATE_ARMED && actionType == ACT_TYPE_PUSH) {
                LOG_DEBUG("[HOLD] 2s complete on ARMED PUSH -> Disagreeing stale, executing PUSH_GITHUB for %s", proj.name.c_str());
                state = ACT_STATE_DISPATCHING;
                if (onSendRequest && actionId.length() > 0) {
                    onSendRequest(actionId, proj.id, "PUSH_GITHUB");
                }
                return true;
            } else {
                // Holding without arming first does not trigger push
                LOG_DEBUGLN("[HOLD] Push ignored: tap to ARM first before 2s confirm hold");
                return false;
            }
        } else if (completedSlot == "DEPLOY") {
            if (!proj.aws_deploy_allowed || proj.type != "GITHUB_AWS") {
                state = ACT_STATE_FAILED;
                errorCode = "ERR_FORBIDDEN_PROJECT_TYPE";
                return true;
            }

            // Budget guard check
            if (proj.monthly_budget > 0.0f && proj.has_cost && proj.monthly_cost >= proj.monthly_budget) {
                LOG_DEBUG("[HOLD] DEPLOY blocked by budget guard ($%.1f >= $%.1f)", proj.monthly_cost, proj.monthly_budget);
                state = ACT_STATE_FAILED;
                errorCode = "ERR_BUDGET_EXCEEDED";
                return true;
            }

            // 2s hold arms deploy
            state = ACT_STATE_ARMED;
            actionType = ACT_TYPE_DEPLOY;
            actionId = generateActionId();
            armedAt = now();
            remainingMs = GESTURE_ARM_COUNTDOWN_MS;
            LOG_DEBUG("[HOLD] 2s complete on DEPLOY -> DEPLOY_AWS ARMED for %s", proj.name.c_str());
            if (onSendRequest && actionId.length() > 0) {
                onSendRequest(actionId, proj.id, "DEPLOY_AWS");
            }
            return true;
        }
        return false;
    }

    bool tick(unsigned long currentTime) {
        if (state == ACT_STATE_ARMED) {
            unsigned long elapsed = currentTime - armedAt;
            if (elapsed >= GESTURE_ARM_COUNTDOWN_MS) {
                LOG_DEBUGLN("# [ARM] 5s timeout expired without confirmation -> Auto-disarmed to IDLE");
                resetToIdle();
                return true;
            } else {
                remainingMs = GESTURE_ARM_COUNTDOWN_MS - elapsed;
                return false;
            }
        }
        return false;
    }

    bool handleDisconnect() {
        if (state != ACT_STATE_IDLE) {
            LOG_DEBUGLN("# [ACTION] Connection dropped -> Auto-disarmed to IDLE, action_id cleared");
            resetToIdle();
            return true;
        }
        return false;
    }

    void handleActionState(const FSM_STR& stateStr, const FSM_STR& actionStr,
                           const FSM_STR& actionIdStr, unsigned long remMs,
                           const FSM_STR& errCode) {
        if (stateStr == "IDLE") {
            resetToIdle();
        } else if (stateStr == "ARMED") {
            state = ACT_STATE_ARMED;
            actionType = (actionStr == "PUSH_GITHUB") ? ACT_TYPE_PUSH : ACT_TYPE_DEPLOY;
            actionId = actionIdStr;
            armedAt = now();
            remainingMs = remMs;
        } else if (stateStr == "DISPATCHING") {
            state = ACT_STATE_DISPATCHING;
            actionId = actionIdStr;
        } else if (stateStr == "IN_PROGRESS") {
            state = ACT_STATE_IN_PROGRESS;
            actionId = actionIdStr;
        } else if (stateStr == "SUCCESS") {
            state = ACT_STATE_SUCCESS;
            actionId = actionIdStr;
        } else if (stateStr == "FAILED") {
            state = ACT_STATE_FAILED;
            actionId = actionIdStr;
            errorCode = errCode;
        }
    }

    void resetToIdle() {
        state = ACT_STATE_IDLE;
        actionType = ACT_TYPE_NONE;
        actionId = "";
        armedAt = 0;
        remainingMs = 0;
        errorCode = "";
        holdSlot = "";
        holdProgress = 0.0f;
    }

private:
    ClockFn clock;
    ActionStateEnum state;
    ActionTypeEnum actionType;
    FSM_STR actionId;
    unsigned long armedAt;
    unsigned long remainingMs;
    FSM_STR errorCode;
    FSM_STR focusedSlot;
    FSM_STR holdSlot;
    float holdProgress;

    SendRequestFn onSendRequest;
    SendConfirmFn onSendConfirm;
    SendAckFn onSendAck;
};

#endif // ACTION_STATE_MACHINE_H

