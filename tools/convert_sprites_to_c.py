import json
import os
from pathlib import Path

def convert_sprites():
    root_dir = Path(__file__).parent.parent
    sprites_file = root_dir / "simulator" / "sprites.json"
    firmware_dir = root_dir / "firmware" / "src"
    firmware_dir.mkdir(parents=True, exist_ok=True)
    header_file = firmware_dir / "mascot_sprites.h"

    if not sprites_file.exists():
        raise FileNotFoundError(f"Missing sprites file: {sprites_file}")

    with open(sprites_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    palette_565 = data.get("rgb565", {})
    width = data.get("width", 16)
    height = data.get("height", 16)
    sprites = data.get("sprites", {})

    lines = [
        "// Auto-generated from simulator/sprites.json for PulseBox ESP32 Firmware",
        "// Do not edit manually.",
        "",
        "#ifndef MASCOT_SPRITES_H",
        "#define MASCOT_SPRITES_H",
        "",
        "#include <stdint.h>",
        "",
        f"#define MASCOT_SPRITE_WIDTH  {width}",
        f"#define MASCOT_SPRITE_HEIGHT {height}",
        ""
    ]

    for mood, frames in sprites.items():
        mood_lower = mood.lower()
        for frame_key, rows in frames.items():
            array_name = f"mascot_{mood_lower}_{frame_key}"
            lines.append(f"// Mood: {mood}, {frame_key}")
            lines.append(f"const uint16_t {array_name}[{width * height}] = {{")
            
            pixels = []
            for row in rows:
                for char in row:
                    color_val = palette_565.get(char, "0x0000")
                    pixels.append(color_val)
            
            # Format 8 pixels per line
            for i in range(0, len(pixels), 8):
                chunk = ", ".join(pixels[i:i+8])
                comma = "," if i + 8 < len(pixels) else ""
                lines.append(f"    {chunk}{comma}")
            
            lines.append("};")
            lines.append("")

    lines.append("// ==========================================================================")
    lines.append("// Phase 7 UI & Telemetry Sprites (8x8)")
    lines.append("// ==========================================================================")
    lines.append("")

    phase7_sprites = data.get("phase7_sprites", {})
    for sprite_name, rows in phase7_sprites.items():
        s_w = len(rows[0]) if rows else 8
        s_h = len(rows)
        array_name = f"sprite_{sprite_name.lower()}"
        lines.append(f"// Sprite: {sprite_name} ({s_w}x{s_h})")
        lines.append(f"#define {sprite_name.upper()}_WIDTH {s_w}")
        lines.append(f"#define {sprite_name.upper()}_HEIGHT {s_h}")
        lines.append(f"const uint16_t {array_name}[{s_w * s_h}] = {{")

        pixels = []
        for row in rows:
            for char in row:
                color_val = palette_565.get(char, "0x0000")
                pixels.append(color_val)

        for i in range(0, len(pixels), 8):
            chunk = ", ".join(pixels[i:i+8])
            comma = "," if i + 8 < len(pixels) else ""
            lines.append(f"    {chunk}{comma}")

        lines.append("};")
        lines.append("")

    lines.append("#endif // MASCOT_SPRITES_H\n")

    with open(header_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"[OK] Generated {header_file} ({os.path.getsize(header_file)} bytes)")

if __name__ == "__main__":
    convert_sprites()
