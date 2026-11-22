/**
 * PulseBox 8-Color Palette Header (RGB565-Safe)
 * Recomputed via bitwise hardware formula:
 * rgb565 = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
 */

#ifndef PALETTE_H
#define PALETTE_H

#include <stdint.h>

#define C_VOID_OBSIDIAN 0x0882  // #0D1117 - Deep obsidian vault background / bezel
#define C_VAULT_SLATE   0x1926  // #1E2630 - Stone tile card base & unlit slots
#define C_FAIRY_MOSS    0x262B  // #22C55E - Healthy CI, sapling, green check, success deploy dots
#define C_RUNIC_CYAN    0x3DFF  // #38BDF8 - Desk pet glow, active git push slot, heartbeat pulse, spinner
#define C_VAULT_GOLD    0xF4E1  // #F59E0B - Streak campfire, intact vault chest, armed countdown bar, spike alert
#define C_HEARTH_RED    0xEA28  // #EF4444 - Failing CI, panic mascot accent, over-budget cost, error cross
#define C_PARCHMENT     0xFFDF  // #F8FAFC - Primary text strings, voxel digit faces, highlights
#define C_STONE_ASH     0x63B1  // #64748B - Dividers, inactive pips, muted text, unlit embers

#define C_BLACK         0x0000  // #000000
#define C_WHITE         0xFFFF  // #FFFFFF

#endif // PALETTE_H
