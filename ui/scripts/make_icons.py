# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Bina's icon for Web, PWA, Windows and Android (30.11): a white guilloche rosette on a blue sky.

The owner didn't like the glass ב ("I don't understand what that letter is"), so the mark is the rosette the app
already uses (ui/src/engraving.ts), drawn here from the same math with fewer, thicker lines so it still reads at
launcher size. Regenerate with:
    uv run ui/scripts/make_icons.py
"""

import math
from base64 import b64encode
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

UI = Path(__file__).resolve().parents[1]
PUBLIC = UI / "public"
SIZE = 768
SKY_TOP, SKY_BOTTOM = (23, 58, 110), (92, 162, 224)  # deep sky blue at the top, open sky below


def rosette(size: int, curves: int = 12, width: float = 3.2) -> Image.Image:
    """White rosette on transparent, drawn 3× and scaled down for clean anti-aliased lines."""
    big = size * 3
    layer = Image.new("RGBA", (big, big))
    draw = ImageDraw.Draw(layer)
    c = big / 2
    for i in range(curves):
        phase = i / curves * 2 * math.pi
        points = []
        for t in range(0, 361, 2):
            a = math.radians(t)
            r = (30 + 9 * math.sin(7 * a + phase) + 4 * math.sin(3 * a - phase)) / 50 * c * .98
            points.append((c + r * math.cos(a), c + r * math.sin(a)))
        draw.line(points, fill=(255, 255, 255, 235), width=round(width * 3 * size / 512), joint="curve")
    return layer.resize((size, size), Image.Resampling.LANCZOS)


def sky() -> Image.Image:
    top, bottom = SKY_TOP, SKY_BOTTOM
    column = Image.new("RGBA", (1, SIZE))
    for y in range(SIZE):
        k = y / (SIZE - 1)
        column.putpixel((0, y), tuple(round(top[i] + (bottom[i] - top[i]) * k) for i in range(3)) + (255,))
    return column.resize((SIZE, SIZE))


def place(mark: Image.Image, width: float) -> Image.Image:
    layer = Image.new("RGBA", (SIZE, SIZE))
    mark = ImageOps.contain(mark, (round(width * SIZE), round(width * SIZE)), Image.Resampling.LANCZOS)
    layer.alpha_composite(mark, ((SIZE - mark.width) // 2, (SIZE - mark.height) // 2))
    return layer


def masked(frame: Image.Image, shape: str) -> Image.Image:
    mask = Image.new("L", frame.size)
    draw = ImageDraw.Draw(mask)
    box = (0, 0, SIZE - 1, SIZE - 1)
    if shape == "circle":
        draw.ellipse(box, fill=255)
    else:
        draw.rounded_rectangle(box, radius=round(SIZE * .22), fill=255)
    output = frame.copy()
    output.putalpha(mask)
    return output


def png(image: Image.Image, size: int, destination: Path) -> None:
    image.resize((size, size), Image.Resampling.LANCZOS).save(destination, optimize=True)


def main() -> None:
    mark = rosette(SIZE)
    plate = sky()
    full = Image.alpha_composite(plate, place(mark, .66))
    maskable = Image.alpha_composite(plate, place(mark, .56))
    rounded = masked(full, "rounded")
    for size in (192, 512):
        png(full, size, PUBLIC / f"icon-{size}.png")
    png(maskable, 512, PUBLIC / "icon-maskable-512.png")
    rounded.save(PUBLIC / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    png(rounded, 512, UI / "art" / "bina-icon.png")  # the README's picture
    with BytesIO() as favicon:
        rounded.resize((192, 192), Image.Resampling.LANCZOS).save(favicon, "WEBP", quality=88, method=6)
        encoded = b64encode(favicon.getvalue()).decode("ascii")
    (PUBLIC / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192">'
        f'<image width="192" height="192" href="data:image/webp;base64,{encoded}"/></svg>\n',
        encoding="utf-8",
    )

    round_icon = masked(full, "circle")
    foreground = place(mark, .56)
    res = UI / "android" / "app" / "src" / "main" / "res"
    for density, scale in {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}.items():
        folder = res / f"mipmap-{density}"
        png(full, round(48 * scale), folder / "ic_launcher.png")
        png(round_icon, round(48 * scale), folder / "ic_launcher_round.png")
        png(foreground, round(108 * scale), folder / "ic_launcher_foreground.png")
    print("Packaged Bina's sky icons.")


if __name__ == "__main__":
    main()
