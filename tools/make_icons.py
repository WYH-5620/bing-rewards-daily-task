from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "ui" / "assets"
source = Image.open(ASSETS / "icon-source.jpg").convert("RGB")
source = source.crop((65, 45, 1190, 1215)).resize((900, 900), Image.Resampling.LANCZOS)


def circular(image: Image.Image, size: int) -> Image.Image:
    image = image.resize((size, size), Image.Resampling.LANCZOS).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    image.putalpha(mask)
    return image


def avatar(name: str, ring: str, inside: str) -> None:
    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((43, 48, 469, 474), fill=(67, 45, 120, 65))
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    canvas.alpha_composite(shadow)
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((28, 28, 484, 484), fill=ring)
    draw.ellipse((46, 46, 466, 466), fill=inside)
    canvas.alpha_composite(circular(source, 396), (58, 58))
    canvas.save(ASSETS / name, optimize=True)


avatar("icon-light.png", "#FFFFFF", "#EEE9FF")
avatar("icon-dark.png", "#4B426F", "#242131")

size = 1024
icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
gradient = Image.new("RGBA", (size, size))
pixels = gradient.load()
for y in range(size):
    t = y / (size - 1)
    for x in range(size):
        u = x / (size - 1)
        pixels[x, y] = (
            int(238 - 56 * t - 12 * u),
            int(231 - 72 * t - 18 * u),
            int(255 - 8 * t),
            255,
        )
mask = Image.new("L", (size, size), 0)
ImageDraw.Draw(mask).rounded_rectangle((30, 30, 994, 994), radius=226, fill=255)
icon = Image.composite(gradient, icon, mask)
shadow = Image.new("RGBA", icon.size, (0, 0, 0, 0))
ImageDraw.Draw(shadow).ellipse((132, 142, 900, 910), fill=(38, 20, 80, 75))
icon.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(28)))
draw = ImageDraw.Draw(icon)
draw.ellipse((112, 112, 912, 912), fill="#FFFFFF", outline="#D8C9FF", width=14)
icon.alpha_composite(circular(source, 720), (152, 152))
# A restrained highlight keeps the icon legible on both light and dark taskbars.
draw.arc((112, 112, 912, 912), start=200, end=332, fill="#FFFFFF", width=12)
icon.save(ASSETS / "app-icon.png", optimize=True)
icon.save(
    ASSETS / "app-icon.ico",
    format="ICO",
    sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)],
)
icon.resize((64, 64), Image.Resampling.LANCZOS).save(ASSETS / "favicon.png", optimize=True)
print("Icons written to", ASSETS)
