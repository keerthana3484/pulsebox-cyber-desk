/**
 * PulseBox Pixel-Art Renderer Abstraction
 * Supports exactly 5 primitives: fillRect, drawSprite, drawGlyph, drawText, drawLine.
 * Enforces hardware display budget (max 5 text strings, fixed primitives ceiling).
 * Tracks dirty rectangles for partial redraw architectures.
 */

// 5x7 Minimal Monospace Bitmap Font (ASCII 32 to 126)
// Each character is an array of 7 rows (5-bit binary strings or bit masks)
const BITMAP_FONT_5X7 = {
  " ": ["00000","00000","00000","00000","00000","00000","00000"],
  "!": ["00100","00100","00100","00100","00100","00000","00100"],
  "$": ["00100","01111","10100","01110","00101","11110","00100"],
  "-": ["00000","00000","00000","11111","00000","00000","00000"],
  ".": ["00000","00000","00000","00000","00000","00110","00110"],
  ":": ["00000","00110","00110","00000","00110","00110","00000"],
  "/": ["00001","00010","00010","00100","01000","01000","10000"],
  "_": ["00000","00000","00000","00000","00000","00000","11111"],
  "#": ["01010","11111","01010","01010","11111","01010","00000"],
  "[": ["01110","01000","01000","01000","01000","01000","01110"],
  "]": ["01110","00010","00010","00010","00010","00010","01110"],
  ">": ["10000","01000","00100","00010","00100","01000","10000"],
  "<": ["00001","00010","00100","01000","00100","00010","00001"],
  "0": ["01110","10001","10011","10101","11001","10001","01110"],
  "1": ["00100","01100","00100","00100","00100","00100","01110"],
  "2": ["01110","10001","00001","00010","00100","01000","11111"],
  "3": ["11110","00001","00001","01110","00001","00001","11110"],
  "4": ["00010","00110","01010","10010","11111","00010","00010"],
  "5": ["11111","10000","11110","00001","00001","10001","01110"],
  "6": ["00110","01000","10000","11110","10001","10001","01110"],
  "7": ["11111","00001","00010","00100","01000","01000","01000"],
  "8": ["01110","10001","10001","01110","10001","10001","01110"],
  "9": ["01110","10001","10001","01111","00001","00010","01100"],
  "A": ["01110","10001","10001","11111","10001","10001","10001"],
  "B": ["11110","10001","10001","11110","10001","10001","11110"],
  "C": ["01110","10001","10000","10000","10000","10001","01110"],
  "D": ["11110","10001","10001","10001","10001","10001","11110"],
  "E": ["11111","10000","10000","11110","10000","10000","11111"],
  "F": ["11111","10000","10000","11110","10000","10000","10000"],
  "G": ["01110","10001","10000","10111","10001","10001","01110"],
  "H": ["10001","10001","10001","11111","10001","10001","10001"],
  "I": ["01110","00100","00100","00100","00100","00100","01110"],
  "J": ["00111","00010","00010","00010","00010","10010","01100"],
  "K": ["10001","10010","10100","11000","10100","10010","10001"],
  "L": ["10000","10000","10000","10000","10000","10000","11111"],
  "M": ["10001","11011","10101","10101","10001","10001","10001"],
  "N": ["10001","11001","10101","10011","10001","10001","10001"],
  "O": ["01110","10001","10001","10001","10001","10001","01110"],
  "P": ["11110","10001","10001","11110","10000","10000","10000"],
  "Q": ["01110","10001","10001","10001","10101","10010","01101"],
  "R": ["11110","10001","10001","11110","10100","10010","10001"],
  "S": ["01111","10000","10000","01110","00001","00001","11110"],
  "T": ["11111","00100","00100","00100","00100","00100","00100"],
  "U": ["10001","10001","10001","10001","10001","10001","01110"],
  "V": ["10001","10001","10001","10001","01010","01010","00100"],
  "W": ["10001","10001","10001","10101","10101","11011","10001"],
  "X": ["10001","10001","01010","00100","01010","10001","10001"],
  "Y": ["10001","10001","01010","00100","00100","00100","00100"],
  "Z": ["11111","00001","00010","00100","01000","10000","11111"]
};

// Fill missing lowercase with uppercase representations for blocky aesthetic
for (let c = 97; c <= 122; c++) {
  const upper = String.fromCharCode(c - 32);
  const lower = String.fromCharCode(c);
  if (BITMAP_FONT_5X7[upper] && !BITMAP_FONT_5X7[lower]) {
    BITMAP_FONT_5X7[lower] = BITMAP_FONT_5X7[upper];
  }
}

// 8x12 Blocky Large Digits for Pairing Code
const LARGE_DIGITS = {
  "0": ["01111100","11000011","11000111","11001111","11010011","11100011","11000011","01111100"],
  "1": ["00011000","00111000","00011000","00011000","00011000","00011000","00011000","01111110"],
  "2": ["01111100","11000011","00000011","00000110","00011000","00110000","01100000","11111111"],
  "3": ["11111110","00000011","00000110","01111100","00000110","00000011","00000011","11111110"],
  "4": ["00000110","00001110","00011110","00110110","01100110","11111111","00000110","00000110"],
  "5": ["11111111","11000000","11000000","11111100","00000011","00000011","00000011","11111100"],
  "6": ["00111100","01100000","11000000","11111100","11000011","11000011","11000011","01111100"],
  "7": ["11111111","00000011","00000110","00001100","00011000","00110000","00110000","00110000"],
  "8": ["01111100","11000011","11000011","01111100","11000011","11000011","11000011","01111100"],
  "9": ["01111100","11000011","11000011","11000011","01111111","00000011","00000110","00111100"]
};

class PixelRenderer {
  static WIDTH = 320;
  static HEIGHT = 240;
  static MAX_TEXT_STRINGS_PER_CARD = 4;
  static MAX_PRIMITIVES_PER_CARD = 48;

  constructor(canvas = null) {
    this.canvas = canvas;
    this.ctx = canvas ? canvas.getContext("2d", { willReadFrequently: true }) : null;
    if (this.ctx) {
      this.ctx.imageSmoothingEnabled = false;
    }

    // Budget trackers
    this.textStringCount = 0;
    this.primitiveCount = 0;
    this.dirtyRectangles = [];
  }

  startFrame() {
    this.textStringCount = 0;
    this.primitiveCount = 0;
    this.dirtyRectangles = [];
  }

  endFrame(enforceBudget = false) {
    const stats = {
      textStringCount: this.textStringCount,
      primitiveCount: this.primitiveCount,
      exceeded: (
        this.textStringCount > PixelRenderer.MAX_TEXT_STRINGS_PER_CARD ||
        this.primitiveCount > PixelRenderer.MAX_PRIMITIVES_PER_CARD
      )
    };

    if (enforceBudget && stats.exceeded) {
      throw new Error(
        `[BudgetCheckFailed] Exceeded budget: ${this.textStringCount}/${PixelRenderer.MAX_TEXT_STRINGS_PER_CARD} text strings, ${this.primitiveCount}/${PixelRenderer.MAX_PRIMITIVES_PER_CARD} primitives.`
      );
    }

    return stats;
  }

  markDirty(x, y, w, h) {
    this.dirtyRectangles.push({ x, y, w, h });
  }

  // Primitive 1: fillRect
  fillRect(x, y, w, h, color) {
    x = Math.round(x);
    y = Math.round(y);
    w = Math.round(w);
    h = Math.round(h);
    if (w <= 0 || h <= 0) return;

    this.primitiveCount++;
    this.markDirty(x, y, w, h);

    if (this.ctx) {
      this.ctx.fillStyle = color;
      this.ctx.fillRect(x, y, w, h);
    }
  }

  // Primitive 2: drawLine (Bresenham flat integer line)
  drawLine(x0, y0, x1, y1, color) {
    x0 = Math.round(x0);
    y0 = Math.round(y0);
    x1 = Math.round(x1);
    y1 = Math.round(y1);

    this.primitiveCount++;
    this.markDirty(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0) + 1, Math.abs(y1 - y0) + 1);

    if (this.ctx) {
      this.ctx.fillStyle = color;
      const dx = Math.abs(x1 - x0);
      const dy = Math.abs(y1 - y0);
      const sx = x0 < x1 ? 1 : -1;
      const sy = y0 < y1 ? 1 : -1;
      let err = dx - dy;

      let cx = x0;
      let cy = y0;
      while (true) {
        this.ctx.fillRect(cx, cy, 1, 1);
        if (cx === x1 && cy === y1) break;
        const e2 = 2 * err;
        if (e2 > -dy) {
          err -= dy;
          cx += sx;
        }
        if (e2 < dx) {
          err += dx;
          cy += sy;
        }
      }
    }
  }

  // Primitive 3: drawSprite (indexed pixel rows)
  drawSprite(x, y, spriteRows, palette, scale = 1) {
    x = Math.round(x);
    y = Math.round(y);
    if (!spriteRows || !spriteRows.length) return;

    this.primitiveCount++;
    const height = spriteRows.length;
    const width = spriteRows[0].length;
    this.markDirty(x, y, width * scale, height * scale);

    if (this.ctx) {
      for (let r = 0; r < height; r++) {
        const row = spriteRows[r];
        for (let c = 0; c < width; c++) {
          const char = row[c];
          const color = palette[char];
          if (color) {
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x + c * scale, y + r * scale, scale, scale);
          }
        }
      }
    }
  }

  // Primitive 4: drawGlyph (single 5x7 bitmap character)
  drawGlyph(x, y, char, color, scale = 1, countPrimitive = true) {
    const rows = BITMAP_FONT_5X7[char] || BITMAP_FONT_5X7[" "];
    if (countPrimitive) {
      this.primitiveCount++;
    }
    this.markDirty(x, y, 5 * scale, 7 * scale);

    if (this.ctx) {
      this.ctx.fillStyle = color;
      for (let r = 0; r < 7; r++) {
        const row = rows[r];
        for (let c = 0; c < 5; c++) {
          if (row[c] === "1") {
            this.ctx.fillRect(x + c * scale, y + r * scale, scale, scale);
          }
        }
      }
    }
  }

  // Primitive 5: drawText (bitmap font text string)
  drawText(x, y, text, color, scale = 1) {
    if (typeof text !== "string") text = String(text);
    this.textStringCount++;
    this.primitiveCount++;

    const letterWidth = 5 * scale;
    const spacing = 1 * scale;
    const totalWidth = text.length * (letterWidth + spacing);
    this.markDirty(x, y, totalWidth, 7 * scale);

    let curX = x;
    for (let i = 0; i < text.length; i++) {
      const char = text[i];
      this.drawGlyph(curX, y, char, color, scale, false);
      curX += letterWidth + spacing;
    }
  }

  // Helper: drawLargeDigit for 6-digit pairing code
  drawLargeDigit(x, y, digitChar, color, scale = 2) {
    const rows = LARGE_DIGITS[digitChar] || LARGE_DIGITS["0"];
    this.primitiveCount++;
    this.markDirty(x, y, 8 * scale, 8 * scale);

    if (this.ctx) {
      this.ctx.fillStyle = color;
      for (let r = 0; r < 8; r++) {
        const row = rows[r];
        for (let c = 0; c < 8; c++) {
          if (row[c] === "1") {
            this.ctx.fillRect(x + c * scale, y + r * scale, scale, scale);
          }
        }
      }
    }
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { PixelRenderer, BITMAP_FONT_5X7, LARGE_DIGITS };
}
