# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Package Bina's emblem for Web, PWA, Windows and Android.

The transparent master artwork is in ui/art/bina-emblem.png. Regenerate with:
    uv run ui/scripts/make_icons.py
"""

from base64 import b64encode
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

UI = Path(__file__).resolve().parents[1]
PUBLIC = UI / "public"
SIZE = 768


def gold(source: Image.Image) -> Image.Image:
    """The glass ב in Bina's gold (26.11 palette): its light and shade kept, the mint and ice-blue turned to
    amber, from deep honey in the shadows to a warm white in the highlights."""
    alpha = source.getchannel("A")
    light = ImageOps.autocontrast(source.convert("L"), cutoff=1)
    tinted = ImageOps.colorize(light, black="#5a2c00", mid="#f2a93b", white="#fff4d6").convert("RGBA")
    tinted.putalpha(alpha)
    return tinted


def artwork() -> Image.Image:
    source = Image.open(UI / "art" / "bina-emblem.png").convert("RGBA")
    bounds = source.getchannel("A").point(lambda alpha: 255 if alpha >= 24 else 0).getbbox()
    if not bounds:
        raise ValueError("The emblem has no visible artwork")
    return gold(source.crop(bounds))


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
    mark = artwork()
    plate = ImageOps.colorize(Image.radial_gradient("L").resize((SIZE, SIZE)),
                              "#3a2a1c", "#0f0d13").convert("RGBA")
    full = Image.alpha_composite(plate, place(mark, .64))
    maskable = Image.alpha_composite(plate, place(mark, .55))
    rounded = masked(full, "rounded")
    for size in (192, 512):
        png(full, size, PUBLIC / f"icon-{size}.png")
    png(maskable, 512, PUBLIC / "icon-maskable-512.png")
    rounded.save(PUBLIC / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    with BytesIO() as favicon:
        rounded.resize((192, 192), Image.Resampling.LANCZOS).save(favicon, "WEBP", quality=88, method=6)
        encoded = b64encode(favicon.getvalue()).decode("ascii")
    (PUBLIC / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192">'
        f'<image width="192" height="192" href="data:image/webp;base64,{encoded}"/></svg>\n',
        encoding="utf-8",
    )
    place(mark, .84).resize((512, 512), Image.Resampling.LANCZOS).save(
        PUBLIC / "bina-emblem.webp", quality=88, method=6,
    )

    round_icon = masked(full, "circle")
    foreground = place(mark, .55)
    res = UI / "android" / "app" / "src" / "main" / "res"
    for density, scale in {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}.items():
        folder = res / f"mipmap-{density}"
        png(full, round(48 * scale), folder / "ic_launcher.png")
        png(round_icon, round(48 * scale), folder / "ic_launcher_round.png")
        png(foreground, round(108 * scale), folder / "ic_launcher_foreground.png")
    print("Packaged Bina's app icons and transparent emblem.")


if __name__ == "__main__":
    main()
