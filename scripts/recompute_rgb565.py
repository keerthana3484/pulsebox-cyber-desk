#!/usr/bin/env python3
"""
scripts/recompute_rgb565.py
Recomputes RGB565 16-bit color constants from 24-bit hex colors using:
rgb565 = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
"""

PALETTE = {
    "C_VOID_OBSIDIAN": "0D1117",
    "C_VAULT_SLATE":   "1E2630",
    "C_FAIRY_MOSS":    "22C55E",
    "C_RUNIC_CYAN":    "38BDF8",
    "C_VAULT_GOLD":    "F59E0B",
    "C_HEARTH_RED":    "EF4444",
    "C_PARCHMENT":     "F8FAFC",
    "C_STONE_ASH":     "64748B",
    "C_BLACK":         "000000",
    "C_WHITE":         "FFFFFF",
}

def to_rgb565(hex_str: str) -> int:
    hex_clean = hex_str.lstrip("#")
    r = int(hex_clean[0:2], 16)
    g = int(hex_clean[2:4], 16)
    b = int(hex_clean[4:6], 16)
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)

def main():
    print(f"{'Constant':<18} {'Hex':<8} {'RGB565':<8}")
    print("-" * 38)
    for name, hex_code in PALETTE.items():
        rgb565 = to_rgb565(hex_code)
        print(f"{name:<18} #{hex_code}   0x{rgb565:04X}")

if __name__ == "__main__":
    main()
