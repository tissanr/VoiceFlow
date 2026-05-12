"""
Entfernt den schwarzen Hintergrund aus icon.png und erstellt icon_menubar.png
(weiße Pixel auf transparentem Hintergrund → macOS Template-Icon).

Ausführen: ~/VoiceFlow/venv/bin/python3.12 ~/VoiceFlow/resources/prepare_icon.py
"""

from pathlib import Path
import struct, zlib

SRC = Path(__file__).parent / "icon.png"
DEST = Path(__file__).parent / "icon_menubar.png"


def process():
    try:
        from PIL import Image  # type: ignore

        img = Image.open(SRC).convert("RGBA")
        pixels = img.load()
        w, h = img.size
        for y in range(h):
            for x in range(w):
                r, g, b, a = pixels[x, y]
                # Schwarze / sehr dunkle Pixel → transparent
                if r < 40 and g < 40 and b < 40:
                    pixels[x, y] = (0, 0, 0, 0)
                else:
                    # Helle Pixel → schwarz (macOS Template-Icon Konvention)
                    brightness = (r + g + b) // 3
                    pixels[x, y] = (0, 0, 0, brightness)
        img.save(DEST)
        print(f"✅ Gespeichert: {DEST}")
    except ImportError:
        print("Pillow nicht installiert. Installiere mit:")
        print("  ~/VoiceFlow/venv/bin/pip install pillow")


if __name__ == "__main__":
    process()
