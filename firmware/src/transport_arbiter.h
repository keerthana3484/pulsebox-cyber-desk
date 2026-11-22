/**
 * PulseBox Transport Arbiter & Exponential Backoff Timer
 * Manages dual-transport priority (USB Serial > Wi-Fi WebSocket)
 * and retry backoff timing with clock injection for native testing.
 */

#ifndef TRANSPORT_ARBITER_H
#define TRANSPORT_ARBITER_H

#include <stdint.h>
#include <stdbool.h>

enum ActiveTransport {
    TRANSPORT_NONE = 0,
    TRANSPORT_WIFI = 1,
    TRANSPORT_SERIAL = 2
};

class TransportArbiter {
public:
    /**
     * Priority arbitration:
     * - If USB Serial is active, prefer USB Serial.
     * - If USB Serial is unplugged/inactive and Wi-Fi WS is connected, use Wi-Fi.
     * - If neither is connected, return NONE.
     */
    static ActiveTransport arbitrate(bool serialConnected, bool wsConnected) {
        if (serialConnected) {
            return TRANSPORT_SERIAL;
        }
        if (wsConnected) {
            return TRANSPORT_WIFI;
        }
        return TRANSPORT_NONE;
    }
};

class BackoffTimer {
public:
    BackoffTimer(unsigned long initialDelayMs = 1000, unsigned long maxDelayMs = 30000)
        : initialDelay(initialDelayMs),
          maxDelay(maxDelayMs),
          currentDelay(initialDelayMs),
          lastAttempt(0) {}

    bool shouldAttempt(unsigned long nowMs) const {
        if (lastAttempt == 0) return true;
        return (nowMs - lastAttempt >= currentDelay);
    }

    void recordFailure(unsigned long nowMs) {
        lastAttempt = nowMs;
        if (currentDelay < maxDelay) {
            currentDelay *= 2;
            if (currentDelay > maxDelay) {
                currentDelay = maxDelay;
            }
        }
    }

    void recordSuccess() {
        currentDelay = initialDelay;
        lastAttempt = 0;
    }

    void reset() {
        currentDelay = initialDelay;
        lastAttempt = 0;
    }

    unsigned long getDelayMs() const { return currentDelay; }
    unsigned long getLastAttempt() const { return lastAttempt; }

private:
    unsigned long initialDelay;
    unsigned long maxDelay;
    unsigned long currentDelay;
    unsigned long lastAttempt;
};

#endif // TRANSPORT_ARBITER_H

