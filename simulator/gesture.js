/**
 * Pure, portable GestureRecognizer for PulseBox Touchscreen.
 * Zero DOM dependencies; takes timestamped touch points.
 * Thresholds align with ESP32 firmware implementation.
 */

class GestureRecognizer {
  static SWIPE_DX_MIN = 45;       // Minimum horizontal travel for swipe (px)
  static SWIPE_TIME_MAX = 350;    // Maximum duration for swipe (ms)
  static TAP_TIME_MAX = 300;      // Maximum duration for tap (ms)
  static TAP_MOVE_MAX = 12;       // Maximum movement for tap (px)
  static HOLD_RADIUS_MAX = 15;    // Maximum drift radius for hold (px)
  static HOLD_TIME_TARGET = 2000; // Duration required for hold confirmation (ms)

  constructor(callbacks = {}) {
    this.callbacks = {
      onSwipe: callbacks.onSwipe || (() => {}),
      onTap: callbacks.onTap || (() => {}),
      onHoldStart: callbacks.onHoldStart || (() => {}),
      onHoldProgress: callbacks.onHoldProgress || (() => {}),
      onHoldComplete: callbacks.onHoldComplete || (() => {}),
      onHoldCancel: callbacks.onHoldCancel || (() => {})
    };

    this.reset();
  }

  reset() {
    this.touchActive = false;
    this.startX = 0;
    this.startY = 0;
    this.currentX = 0;
    this.currentY = 0;
    this.startTimestamp = 0;
    this.isHolding = false;
    this.holdCompleted = false;
  }

  touchStart(x, y, timestamp = Date.now()) {
    this.touchActive = true;
    this.startX = x;
    this.startY = y;
    this.currentX = x;
    this.currentY = y;
    this.startTimestamp = timestamp;
    this.isHolding = true;
    this.holdCompleted = false;

    this.callbacks.onHoldStart(x, y);
  }

  touchMove(x, y, timestamp = Date.now()) {
    if (!this.touchActive) return;

    this.currentX = x;
    this.currentY = y;

    const dx = x - this.startX;
    const dy = y - this.startY;
    const dist = Math.sqrt(dx * dx + dy * dy);

    if (this.isHolding && !this.holdCompleted) {
      if (dist > GestureRecognizer.HOLD_RADIUS_MAX) {
        // Drifted outside hold radius
        this.isHolding = false;
        const elapsed = timestamp - this.startTimestamp;
        this.callbacks.onHoldCancel("MOVED_TOO_FAR", elapsed);
      } else {
        const elapsed = timestamp - this.startTimestamp;
        const progress = Math.min(1.0, elapsed / GestureRecognizer.HOLD_TIME_TARGET);
        this.callbacks.onHoldProgress(progress, elapsed, this.startX, this.startY);

        if (elapsed >= GestureRecognizer.HOLD_TIME_TARGET) {
          this.isHolding = false;
          this.holdCompleted = true;
          this.callbacks.onHoldComplete(this.startX, this.startY);
        }
      }
    }
  }

  tick(timestamp = Date.now()) {
    if (!this.touchActive || !this.isHolding || this.holdCompleted) return;

    const elapsed = timestamp - this.startTimestamp;
    const progress = Math.min(1.0, elapsed / GestureRecognizer.HOLD_TIME_TARGET);
    this.callbacks.onHoldProgress(progress, elapsed, this.startX, this.startY);

    if (elapsed >= GestureRecognizer.HOLD_TIME_TARGET) {
      this.isHolding = false;
      this.holdCompleted = true;
      this.callbacks.onHoldComplete(this.startX, this.startY);
    }
  }

  touchEnd(x, y, timestamp = Date.now()) {
    if (!this.touchActive) return;

    this.currentX = x;
    this.currentY = y;
    const duration = timestamp - this.startTimestamp;
    const dx = x - this.startX;
    const dy = y - this.startY;
    const dist = Math.sqrt(dx * dx + dy * dy);

    // If hold already completed, just finish touch
    if (this.holdCompleted) {
      this.touchActive = false;
      return;
    }

    // If was holding and released early (< 2000ms), cancel hold
    if (this.isHolding) {
      this.isHolding = false;
      this.callbacks.onHoldCancel("RELEASED_EARLY", duration);
    }

    // Check SWIPE
    // Horizontal travel > 45px, duration <= 350ms, horizontal dominant
    if (
      Math.abs(dx) > GestureRecognizer.SWIPE_DX_MIN &&
      duration <= GestureRecognizer.SWIPE_TIME_MAX &&
      Math.abs(dx) > Math.abs(dy)
    ) {
      const direction = dx > 0 ? "RIGHT" : "LEFT";
      this.callbacks.onSwipe(direction, dx, duration);
      this.touchActive = false;
      return;
    }

    // Check TAP
    // Duration < 300ms, movement < 12px
    if (duration < GestureRecognizer.TAP_TIME_MAX && dist < GestureRecognizer.TAP_MOVE_MAX) {
      this.callbacks.onTap(this.startX, this.startY);
      this.touchActive = false;
      return;
    }

    this.touchActive = false;
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { GestureRecognizer };
}
