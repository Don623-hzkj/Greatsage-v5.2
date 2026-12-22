"""Generate a minimal Great Sage app icon (rounded teal tile + flux surfaces)."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

def make(size=1024):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = size // 5
    # background rounded square (dark teal)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=(11, 79, 71, 255))
    # nested flux surfaces
    cx, cy = size * 0.5, size * 0.54
    for i, (w, alpha) in enumerate([(0.34, 235), (0.25, 200), (0.16, 160)]):
        rx, ry = size * w, size * w * 0.62
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry],
                  outline=(255, 255, 255, alpha), width=max(6, size // 90))
    # plasma center dot (amber)
    d.ellipse([cx - size * 0.045, cy - size * 0.045,
               cx + size * 0.045, cy + size * 0.045], fill=(180, 105, 14, 255))
    # small white "S" mark bottom-right? skip: keep minimal
    return img

def main(out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    base = make(1024)
    sizes = [16, 32, 32, 64, 128, 256, 256, 512, 512, 1024]
    names = ["icon_16x16.png", "icon_16x16@2x.png", "icon_32x32.png",
             "icon_32x32@2x.png", "icon_128x128.png", "icon_128x128@2x.png",
             "icon_256x256.png", "icon_256x256@2x.png", "icon_512x512.png",
             "icon_512x512@2x.png"]
    for name, s in zip(names, sizes):
        base.resize((s, s), Image.LANCZOS).save(out_dir / name)
    print(f"iconset -> {out_dir}")

if __name__ == "__main__":
    main(Path(sys.argv[1]))
