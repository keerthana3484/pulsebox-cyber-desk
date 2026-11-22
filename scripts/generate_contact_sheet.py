#!/usr/bin/env python3
"""
scripts/generate_contact_sheet.py
Renders all 11 PulseBox Desk screens in the Voxel / Fairycore Vault aesthetic:
1. Pairing Screen
2. Healthy Project Card (Core API - Green CI, Happy Mascot, Sapling, Campfire Streak, Gold Chest)
3. Failing Project Card (Web Portal - Red CI, Panic Mascot, Unlit Hearth, 5-dot strip)
4. Over-Budget Card (Auth Srv - Broken Vault Chest, Crimson Cost)
5. Stale / Null Cost Card (Docs Wiki - Lock Icon, Null Cost '--', Stale Mark)
6. Action Armed (5s Countdown Bar, Armed Slot)
7. Action In-Progress (Voxel Runic Spinner)
8. Action Success (Voxel Green Checkmark)
9. Action Failed (Voxel Error Cross, Alarm Border)
10. Offline / Resting (Sleeping Curled Mascot, Flat Pulse Line)
11. Wi-Fi Provisioning (Radio Beacon Tower, 8-digit PIN Stone Tiles)

Outputs:
- Individual 320x240 PNGs in docs/screenshots/
- Complete 3x4 Contact Sheet in docs/screenshots/contact_sheet.png
- Copies all images to the artifact directory for viewing
"""

import os
import shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# 8-Color Palette (RGB565-Safe)
# Recomputed: rgb565 = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
C_VOID_OBSIDIAN = (13, 17, 23)     # #0D1117 (0x0882)
C_VAULT_SLATE   = (30, 38, 48)     # #1E2630 (0x1926)
C_FAIRY_MOSS    = (34, 197, 94)    # #22C55E (0x262B)
C_RUNIC_CYAN    = (56, 189, 248)   # #38BDF8 (0x3DFF)
C_VAULT_GOLD    = (245, 158, 11)   # #F59E0B (0xF4E1)
C_HEARTH_RED    = (239, 68, 68)    # #EF4444 (0xEA28)
C_PARCHMENT     = (248, 250, 252)  # #F8FAFC (0xFFDF)
C_STONE_ASH     = (100, 116, 139)  # #64748B (0x63B1)

W, H = 320, 240

# Helper to draw a pixel block
def draw_voxel_rect(draw, x, y, w, h, fill_color, border_color=None):
    draw.rectangle([x, y, x + w - 1, y + h - 1], fill=fill_color, outline=border_color)

def draw_voxel_heartbeat(draw, x, y, color):
    # 12px heartbeat pulse line: --/\_--
    pts = [(x, y+2), (x+3, y+2), (x+5, y), (x+7, y+4), (x+9, y+2), (x+12, y+2)]
    for i in range(len(pts)-1):
        draw.line([pts[i], pts[i+1]], fill=color, width=1)

def draw_voxel_digit(draw, x, y, d_char, color, scale=3):
    # 3x5 font table
    FONT_3x5 = {
        '0': ["111", "101", "101", "101", "111"],
        '1': ["010", "110", "010", "010", "111"],
        '2': ["111", "001", "111", "100", "111"],
        '3': ["111", "001", "111", "001", "111"],
        '4': ["101", "101", "111", "001", "001"],
        '5': ["111", "100", "111", "001", "111"],
        '6': ["111", "100", "111", "101", "111"],
        '7': ["111", "001", "010", "010", "010"],
        '8': ["111", "101", "111", "101", "111"],
        '9': ["111", "101", "111", "001", "111"],
        '-': ["000", "000", "111", "000", "000"],
    }
    bitmap = FONT_3x5.get(d_char, FONT_3x5['0'])
    for r, row in enumerate(bitmap):
        for c, bit in enumerate(row):
            if bit == '1':
                draw.rectangle([x + c*scale, y + r*scale, x + (c+1)*scale - 1, y + (r+1)*scale - 1], fill=color)

def draw_voxel_mascot(draw, x, y, mood="HAPPY", anim_frame=0):
    # 16x16 voxel desk pet
    # Palette index mapping:
    # 0: transparent, 1: PARCHMENT, 2: FAIRY_MOSS, 3: RUNIC_CYAN, 4: HEARTH_RED, 5: VAULT_SLATE, 6: STONE_ASH
    COLOR_MAP = {
        '1': C_PARCHMENT,
        '2': C_FAIRY_MOSS,
        '3': C_RUNIC_CYAN,
        '4': C_HEARTH_RED,
        '5': C_VAULT_SLATE,
        '6': C_STONE_ASH,
    }
    
    bob_y = y - 2 if (anim_frame % 2 == 1) else y
    scale = 3

    # Mascot bitmaps (16x16)
    if mood == "HAPPY":
        sprite = [
            "0011000000001100",
            "0122100000012210",
            "0122111111112210",
            "1222222222222221",
            "1221122222211221",
            "1215512222155121",
            "1215512222155121",
            "1221122112211221",
            "1222221331222221",
            "0122222112222210",
            "0011222222221100",
            "0012222222222100",
            "0122122222212210",
            "0121011221101210",
            "0110000110000110",
            "0000000000000000"
        ]
    elif mood == "PANIC":
        sprite = [
            "0011000000001100",
            "0144100000014410",
            "0144111111114410",
            "1444444444444441",
            "1441144444411441",
            "1415514444155141",
            "1415514444155141",
            "1441144114411441",
            "1444441551444441",
            "0144415555144410",
            "0011441111441100",
            "0014444444444100",
            "0144144444414410",
            "0141011441101410",
            "0110000110000110",
            "0000000000000000"
        ]
    elif mood == "CAUTIOUS":
        sprite = [
            "0011000000001100",
            "0133100000013310",
            "0133111111113310",
            "1333333333333331",
            "1331133333311331",
            "1315513333155131",
            "1315513333155131",
            "1331133333311331",
            "1333331111333331",
            "0133333333333310",
            "0011333333331100",
            "0013333333333100",
            "0133133333313310",
            "0131011331101310",
            "0110000110000110",
            "0000000000000000"
        ]
    else: # SLEEPING
        sprite = [
            "0000000000000000",
            "0011000000001100",
            "0166111111116610",
            "1666666666666661",
            "1666666666666661",
            "1661166666611661",
            "1615516666155161",
            "1661166666611661",
            "1666666666666661",
            "0166661111666610",
            "0011666666661100",
            "0016666666666100",
            "0166166666616610",
            "0161011661101610",
            "0110000110000110",
            "0000000000000000"
        ]

    for r, row in enumerate(sprite):
        for c, ch in enumerate(row):
            if ch in COLOR_MAP:
                draw.rectangle([
                    x + c * scale,
                    bob_y + r * scale,
                    x + (c + 1) * scale - 1,
                    bob_y + (r + 1) * scale - 1
                ], fill=COLOR_MAP[ch])

def draw_voxel_sprout(draw, x, y, state="GROWN"):
    # 8x8 fairy sprout
    if state == "SAPLING":
        pts = [(x+3, y+7), (x+4, y+7), (x+3, y+4), (x+4, y+4), (x+1, y+3), (x+2, y+2), (x+5, y+2), (x+6, y+3)]
        for px, py in pts:
            draw.rectangle([px, py, px+1, py+1], fill=C_FAIRY_MOSS)
    elif state == "GROWN":
        # Chunky oak/bonsai
        draw.rectangle([x+1, y+1, x+6, y+4], fill=C_FAIRY_MOSS)
        draw.rectangle([x+2, y, x+5, y+2], fill=C_FAIRY_MOSS)
        draw.rectangle([x+3, y+5, x+4, y+7], fill=C_VAULT_SLATE)
    else: # WILTED
        draw.rectangle([x+2, y+2, x+4, y+4], fill=C_STONE_ASH)
        draw.rectangle([x+3, y+5, x+4, y+7], fill=C_STONE_ASH)

def draw_voxel_flame(draw, x, y, lit=True):
    # 8x8 campfire flame
    if lit:
        draw.rectangle([x+2, y+3, x+5, y+7], fill=C_HEARTH_RED)
        draw.rectangle([x+3, y+2, x+4, y+6], fill=C_VAULT_GOLD)
        draw.rectangle([x+3, y+4, x+4, y+5], fill=C_PARCHMENT)
    else:
        draw.rectangle([x+2, y+5, x+5, y+7], fill=C_STONE_ASH)

def draw_voxel_chest(draw, x, y, state="NORMAL"):
    # 8x8 treasure vault chest
    color = C_VAULT_GOLD if state in ("NORMAL", "CRACKED") else C_HEARTH_RED
    draw.rectangle([x+1, y+2, x+6, y+7], fill=color, outline=C_VAULT_SLATE)
    draw.rectangle([x+3, y+4, x+4, y+5], fill=C_PARCHMENT)
    if state == "CRACKED":
        draw.line([x+2, y+3, x+4, y+6], fill=C_STONE_ASH)

def draw_voxel_check(draw, x, y):
    pts = [(x+1, y+4), (x+2, y+5), (x+3, y+6), (x+4, y+5), (x+5, y+3), (x+6, y+1)]
    for px, py in pts:
        draw.rectangle([px, py, px+1, py+1], fill=C_FAIRY_MOSS)

def draw_voxel_cross(draw, x, y):
    for i in range(6):
        draw.rectangle([x+1+i, y+1+i, x+2+i, y+2+i], fill=C_HEARTH_RED)
        draw.rectangle([x+6-i, y+1+i, x+7-i, y+2+i], fill=C_HEARTH_RED)

def draw_common_statusbar(draw, title_time="12:00", active_dot=0, total_dots=5, alert="NONE"):
    # Height 20
    draw.rectangle([0, 0, W, 20], fill=C_VOID_OBSIDIAN)
    draw.line([0, 20, W, 20], fill=C_STONE_ASH)
    
    # 1. Time (Text String 1)
    draw.text((12, 4), title_time, fill=C_PARCHMENT)
    
    # Heartbeat Pulse Line
    draw_voxel_heartbeat(draw, 56, 6, C_RUNIC_CYAN)

    # Project Index Pips
    if total_dots > 0:
        start_x = (W - (total_dots * 10)) // 2
        for i in range(total_dots):
            col = C_RUNIC_CYAN if i == active_dot else C_STONE_ASH
            draw.rectangle([start_x + i * 10, 8, start_x + i * 10 + 4, 12], fill=col)

    # Alert Pip
    if alert == "SPIKE":
        draw.rectangle([W - 54, 6, W - 46, 14], fill=C_VAULT_GOLD)
    elif alert == "ZOMBIE":
        draw.rectangle([W - 54, 6, W - 46, 14], fill=C_HEARTH_RED)

    # Signal bars
    for b in range(4):
        col = C_PARCHMENT if b < 3 else C_STONE_ASH
        draw.rectangle([W - 28 + b * 4, 16 - (b + 1) * 3, W - 28 + b * 4 + 2, 16], fill=col)

def draw_action_bar(draw, mode="GITHUB_ONLY", state="IDLE", slot_progress=0.0):
    draw.rectangle([0, 196, W, 240], fill=C_VOID_OBSIDIAN)
    draw.line([0, 196, W, 196], fill=C_STONE_ASH)

    if mode == "VIEW_ONLY":
        # Centered Lock
        draw.rectangle([W//2 - 6, 212, W//2 + 6, 224], fill=C_STONE_ASH)
        draw.rectangle([W//2 - 4, 207, W//2 + 4, 212], outline=C_STONE_ASH)
        return

    # Push Slot
    slot_x = 36 if mode == "GITHUB_AWS" else 96
    slot_w = 110 if mode == "GITHUB_AWS" else 128
    
    if state == "ARMED":
        draw_voxel_rect(draw, slot_x, 202, slot_w, 32, C_HEARTH_RED, C_VAULT_GOLD)
        # Shrinking countdown bar
        bar_w = int((slot_w - 8) * (1.0 - slot_progress))
        draw.rectangle([slot_x + 4, 228, slot_x + 4 + max(2, bar_w), 231], fill=C_VAULT_GOLD)
        # Push icon
        draw.rectangle([slot_x + slot_w//2 - 6, 206, slot_x + slot_w//2 + 6, 218], fill=C_PARCHMENT)
    elif state == "IN_PROGRESS":
        draw_voxel_rect(draw, slot_x, 202, slot_w, 32, C_VAULT_SLATE, C_RUNIC_CYAN)
        # Spinner
        draw.rectangle([slot_x + slot_w//2 - 6, 210, slot_x + slot_w//2 + 6, 222], fill=C_RUNIC_CYAN)
    elif state == "SUCCESS":
        draw_voxel_rect(draw, slot_x, 202, slot_w, 32, C_FAIRY_MOSS, C_PARCHMENT)
        draw_voxel_check(draw, slot_x + slot_w//2 - 4, 210)
    elif state == "FAILED":
        draw_voxel_rect(draw, slot_x, 202, slot_w, 32, C_HEARTH_RED, C_PARCHMENT)
        draw_voxel_cross(draw, slot_x + slot_w//2 - 4, 210)
    else:
        # Normal Idle
        draw_voxel_rect(draw, slot_x, 202, slot_w, 32, C_VAULT_SLATE, C_RUNIC_CYAN)
        # Git branch glyph
        cx = slot_x + slot_w // 2
        draw.line([cx - 4, 210, cx - 4, 224], fill=C_RUNIC_CYAN, width=2)
        draw.line([cx - 4, 216, cx + 4, 212], fill=C_RUNIC_CYAN, width=2)
        draw.line([cx + 4, 212, cx + 4, 218], fill=C_RUNIC_CYAN, width=2)
        draw.rectangle([cx - 6, 208, cx - 2, 212], fill=C_RUNIC_CYAN)
        draw.rectangle([cx + 2, 216, cx + 6, 220], fill=C_RUNIC_CYAN)

    if mode == "GITHUB_AWS":
        # AWS Slot
        deploy_x = 174
        draw_voxel_rect(draw, deploy_x, 202, slot_w, 32, C_VAULT_SLATE, C_VAULT_GOLD)
        # Rocket icon
        cx = deploy_x + slot_w // 2
        draw.polygon([(cx, 206), (cx - 4, 218), (cx + 4, 218)], fill=C_VAULT_GOLD)
        draw.rectangle([cx - 2, 218, cx + 2, 222], fill=C_HEARTH_RED)

# --- Screen Generators ---

def render_screen_pairing():
    img = Image.new("RGB", (W, H), C_VOID_OBSIDIAN)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "12:00", 0, 0)

    # Header / Prompt (Text String 2)
    draw.text((W // 2 - 48, 28), "PAIR DESK PET", fill=C_PARCHMENT)
    draw.line([30, 44, W - 30, 44], fill=C_STONE_ASH)

    # Cautious Mascot peering out
    draw_voxel_mascot(draw, 136, 52, mood="CAUTIOUS")

    # Instruction (Text String 3)
    draw.text((W // 2 - 76, 108), "ENTER PIN ON DASHBOARD", fill=C_STONE_ASH)

    # 6 Stone Digit Tiles
    pin = "294257"
    start_x = (W - (6 * 28 + 5 * 8)) // 2
    for i, ch in enumerate(pin):
        bx = start_x + i * 36
        draw_voxel_rect(draw, bx, 126, 28, 36, C_VAULT_SLATE, C_STONE_ASH)
        draw_voxel_digit(draw, bx + 7, 134, ch, C_RUNIC_CYAN, scale=3)

    # Host Pill (Text String 4)
    draw.text((W // 2 - 58, 178), "pulsebox.local:5000", fill=C_RUNIC_CYAN)
    return img

def render_screen_healthy_card():
    img = Image.new("RGB", (W, H), C_VAULT_SLATE)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "14:32", active_dot=0, total_dots=5)

    # Card Body: Project Name (Text String 2)
    draw.text((20, 28), "Core API", fill=C_PARCHMENT)
    draw.rectangle([18, 44, 80, 46], fill=C_FAIRY_MOSS)

    # Mascot on left desk shelf
    draw_voxel_mascot(draw, 136, 44, mood="HAPPY")

    # Tree / Sprout
    draw_voxel_sprout(draw, 22, 60, state="GROWN")

    # Lower shelf metrics
    # Campfire + Streak (Text String 3)
    draw_voxel_flame(draw, 20, 96, lit=True)
    draw.text((36, 94), "14d", fill=C_PARCHMENT)

    # Vault Chest + Cost (Text String 4)
    draw_voxel_chest(draw, 20, 128, state="NORMAL")
    draw.text((36, 126), "$78.50", fill=C_PARCHMENT)

    # 5-Dot Deploy Strip
    deploy_x = 20
    for d in range(5):
        draw.rectangle([deploy_x + d * 14, 164, deploy_x + d * 14 + 8, 172], fill=C_FAIRY_MOSS)

    # Action Bar: GITHUB_AWS
    draw_action_bar(draw, mode="GITHUB_AWS", state="IDLE")
    return img

def render_screen_failing_card():
    img = Image.new("RGB", (W, H), C_VAULT_SLATE)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "15:04", active_dot=1, total_dots=5)

    # Project Name (Text String 2)
    draw.text((20, 28), "Web Portal", fill=C_PARCHMENT)
    draw.rectangle([18, 44, 90, 46], fill=C_HEARTH_RED)

    # Mascot in PANIC
    draw_voxel_mascot(draw, 136, 44, mood="PANIC")

    # Wilted Sprout
    draw_voxel_sprout(draw, 22, 60, state="WILTED")

    # Unlit Campfire + Streak 0d (Text String 3)
    draw_voxel_flame(draw, 20, 96, lit=False)
    draw.text((36, 94), "0d", fill=C_STONE_ASH)

    # Vault Chest + Cost (Text String 4)
    draw_voxel_chest(draw, 20, 128, state="NORMAL")
    draw.text((36, 126), "$92.00", fill=C_PARCHMENT)

    # 5-Dot Deploy Strip with failing slot 5
    deploy_x = 20
    for d in range(4):
        draw.rectangle([deploy_x + d * 14, 164, deploy_x + d * 14 + 8, 172], fill=C_FAIRY_MOSS)
    draw.rectangle([deploy_x + 4 * 14, 164, deploy_x + 4 * 14 + 8, 172], fill=C_HEARTH_RED)

    draw_action_bar(draw, mode="GITHUB_AWS", state="IDLE")
    return img

def render_screen_over_budget():
    img = Image.new("RGB", (W, H), C_VAULT_SLATE)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "16:20", active_dot=2, total_dots=5, alert="SPIKE")

    # Project Name (Text String 2)
    draw.text((20, 28), "Auth Service", fill=C_PARCHMENT)
    draw.rectangle([18, 44, 100, 46], fill=C_VAULT_GOLD)

    draw_voxel_mascot(draw, 136, 44, mood="CAUTIOUS")
    draw_voxel_sprout(draw, 22, 60, state="GROWN")

    draw_voxel_flame(draw, 20, 96, lit=True)
    draw.text((36, 94), "5d", fill=C_PARCHMENT)

    # Broken Chest + Crimson Cost (Text String 4)
    draw_voxel_chest(draw, 20, 128, state="BROKEN")
    draw.text((36, 126), "$142.00", fill=C_HEARTH_RED)

    deploy_x = 20
    for d in range(5):
        draw.rectangle([deploy_x + d * 14, 164, deploy_x + d * 14 + 8, 172], fill=C_FAIRY_MOSS)

    draw_action_bar(draw, mode="GITHUB_ONLY", state="IDLE")
    return img

def render_screen_stale_cost():
    img = Image.new("RGB", (W, H), C_VAULT_SLATE)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "17:15", active_dot=3, total_dots=5)

    # Project Name (Text String 2)
    draw.text((20, 28), "Docs Wiki", fill=C_PARCHMENT)
    draw.rectangle([18, 44, 85, 46], fill=C_STONE_ASH)

    draw_voxel_mascot(draw, 136, 44, mood="HAPPY")
    draw_voxel_sprout(draw, 22, 60, state="SAPLING")

    draw_voxel_flame(draw, 20, 96, lit=True)
    draw.text((36, 94), "2d", fill=C_PARCHMENT)

    # Null Cost '--' with Stale Dot (Text String 4)
    draw_voxel_chest(draw, 20, 128, state="CRACKED")
    draw.text((36, 126), "--", fill=C_STONE_ASH)
    draw.rectangle([60, 130, 64, 134], fill=C_VAULT_GOLD)

    deploy_x = 20
    for d in range(5):
        draw.rectangle([deploy_x + d * 14, 164, deploy_x + d * 14 + 8, 172], fill=C_STONE_ASH)

    draw_action_bar(draw, mode="VIEW_ONLY", state="IDLE")
    return img

def render_screen_action_armed():
    img = render_screen_healthy_card()
    draw = ImageDraw.Draw(img)
    # Armed Push Slot with 5s Countdown
    draw_action_bar(draw, mode="GITHUB_AWS", state="ARMED", slot_progress=0.4)
    return img

def render_screen_action_in_progress():
    img = render_screen_healthy_card()
    draw = ImageDraw.Draw(img)
    draw_action_bar(draw, mode="GITHUB_AWS", state="IN_PROGRESS")
    return img

def render_screen_action_success():
    img = render_screen_healthy_card()
    draw = ImageDraw.Draw(img)
    draw_action_bar(draw, mode="GITHUB_AWS", state="SUCCESS")
    return img

def render_screen_action_failed():
    img = render_screen_healthy_card()
    draw = ImageDraw.Draw(img)
    # Alarm border on screen
    draw.rectangle([0, 0, W-1, H-1], outline=C_HEARTH_RED, width=2)
    draw_action_bar(draw, mode="GITHUB_AWS", state="FAILED")
    return img

def render_screen_offline():
    img = Image.new("RGB", (W, H), C_VOID_OBSIDIAN)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "22:00", 0, 0)

    # Header (Text String 2)
    draw.text((W // 2 - 32, 28), "RESTING", fill=C_STONE_ASH)
    draw.line([40, 44, W - 40, 44], fill=C_STONE_ASH)

    # Sleeping Loaf Mascot
    draw_voxel_mascot(draw, 136, 56, mood="SLEEPING")

    # Floating Z z z
    draw.text((192, 52), "z", fill=C_STONE_ASH)
    draw.text((202, 42), "Z", fill=C_RUNIC_CYAN)

    # Status Message (Text String 3)
    draw.text((W // 2 - 42, 126), "OFFLINE LINK", fill=C_STONE_ASH)

    # Flat pulse line
    draw.line([W//2 - 60, 150, W//2 + 60, 150], fill=C_STONE_ASH, width=2)

    # Host Info (Text String 4)
    draw.text((W // 2 - 58, 172), "pulsebox.local:5000", fill=C_STONE_ASH)
    return img

def render_screen_wifi_setup():
    img = Image.new("RGB", (W, H), C_VOID_OBSIDIAN)
    draw = ImageDraw.Draw(img)
    draw_common_statusbar(draw, "SETUP", 0, 0)

    # Header (Text String 2)
    draw.text((W // 2 - 56, 24), "PulseBox-Setup", fill=C_PARCHMENT)
    draw.line([30, 40, W - 30, 40], fill=C_STONE_ASH)

    # Voxel Radio Beacon Tower
    cx, cy = W // 2, 82
    draw.rectangle([cx - 4, cy + 4, cx + 4, cy + 24], fill=C_VAULT_SLATE, outline=C_STONE_ASH)
    draw.rectangle([cx - 2, cy - 6, cx + 2, cy + 4], fill=C_RUNIC_CYAN)
    # Radiating wave arcs
    draw.arc([cx - 18, cy - 14, cx + 18, cy + 14], start=210, end=330, fill=C_RUNIC_CYAN, width=2)
    draw.arc([cx - 28, cy - 22, cx + 28, cy + 22], start=210, end=330, fill=C_RUNIC_CYAN, width=2)

    # WPA2 PIN (Text String 3)
    draw.text((W // 2 - 52, 118), "WPA2 PIN CODE", fill=C_STONE_ASH)

    # 8-Digit Stone Tiles
    pin = "59182304"
    start_x = (W - (8 * 24 + 7 * 6)) // 2
    for i, ch in enumerate(pin):
        bx = start_x + i * 30
        draw_voxel_rect(draw, bx, 134, 24, 32, C_VAULT_SLATE, C_STONE_ASH)
        draw_voxel_digit(draw, bx + 5, 142, ch, C_VAULT_GOLD, scale=3)

    # Gateway IP (Text String 4)
    draw.text((W // 2 - 36, 184), "192.168.4.1", fill=C_RUNIC_CYAN)
    return img

def main():
    screens = {
        "01_screen_pairing.png": render_screen_pairing(),
        "02_healthy_core_api.png": render_screen_healthy_card(),
        "03_failing_web_portal.png": render_screen_failing_card(),
        "04_over_budget_auth.png": render_screen_over_budget(),
        "05_stale_cost_docs.png": render_screen_stale_cost(),
        "06_action_armed.png": render_screen_action_armed(),
        "07_action_in_progress.png": render_screen_action_in_progress(),
        "08_action_success.png": render_screen_action_success(),
        "09_action_failed.png": render_screen_action_failed(),
        "10_offline.png": render_screen_offline(),
        "11_wifi_provisioning.png": render_screen_wifi_setup()
    }

    out_dir = Path("docs/screenshots")
    out_dir.mkdir(parents=True, exist_ok=True)
    
    brain_dir = Path(r"C:\Users\ASUS\.gemini\antigravity\brain\9921e6ae-bd16-44a8-aa04-61c02b1a8e4b\screenshots")
    brain_dir.mkdir(parents=True, exist_ok=True)

    print(f"Rendering {len(screens)} screens at 320x240...")
    for filename, img in screens.items():
        p = out_dir / filename
        img.save(p)
        shutil.copy(p, brain_dir / filename)
        print(f"  Saved: {p}")

    # Build Contact Sheet (3 columns x 4 rows)
    cols = 3
    rows = 4
    pad = 16
    label_h = 24
    cell_w = W
    cell_h = H + label_h

    sheet_w = cols * cell_w + (cols + 1) * pad
    sheet_h = rows * cell_h + (rows + 1) * pad

    sheet = Image.new("RGB", (sheet_w, sheet_h), (8, 12, 16))
    sheet_draw = ImageDraw.Draw(sheet)

    screen_list = list(screens.items())
    for idx, (filename, img) in enumerate(screen_list):
        c = idx % cols
        r = idx // cols
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + pad)

        # Label above image
        title = filename.replace(".png", "").replace("_", " ").upper()
        sheet_draw.text((x + 4, y + 4), title, fill=(148, 163, 184))
        sheet.paste(img, (x, y + label_h))

    contact_path = out_dir / "contact_sheet.png"
    sheet.save(contact_path)
    shutil.copy(contact_path, brain_dir / "contact_sheet.png")
    print(f"\n✅ Contact sheet generated: {contact_path} ({sheet_w}x{sheet_h})")

if __name__ == "__main__":
    main()
