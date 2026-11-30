#!/usr/bin/env python3
"""Paylaşım görsellerini ve simgeleri yeniden üretir (Google Chrome gerekir):
static/img/og-en.jpg, static/img/og-tr.jpg, static/favicon-32.png, static/apple-touch-icon.png

    python3 tools/gorseller.py
"""
import pathlib
import subprocess
import tempfile

from jinja2 import Environment, FileSystemLoader
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TAGLINE = {"en": "Traditional Turkish recipes from a home kitchen", "tr": "Evde pişen geleneksel Türk yemekleri"}
env = Environment(loader=FileSystemLoader([ROOT / "tools", ROOT / "templates"]))


def shot(out_png: pathlib.Path, w: int, h: int, **context) -> None:
    html = env.get_template("kart.html").render(
        css=(ROOT / "static/css/site.css").as_uri(), all_categories=[], w=w, h=h, **context)
    with tempfile.TemporaryDirectory() as tmp:
        page = pathlib.Path(tmp) / "kart.html"
        page.write_text(html, encoding="utf-8")
        args = [CHROME, "--headless=new", "--hide-scrollbars", "--no-first-run", "--disable-extensions",
                f"--user-data-dir={tmp}/profil", f"--window-size={w},{h}", "--virtual-time-budget=10000",
                f"--screenshot={out_png}"]
        if context.get("kind") == "favicon":
            args.append("--default-background-color=00000000")
        subprocess.run(args + [page.as_uri()], check=True, capture_output=True, timeout=120)


def main() -> None:
    img = ROOT / "static" / "img"
    img.mkdir(parents=True, exist_ok=True)
    for lang, tagline in TAGLINE.items():
        png = img / f"og-{lang}.png"
        shot(png, 1200, 630, kind="og", lang=lang, tagline=tagline)
        Image.open(png).convert("RGB").save(img / f"og-{lang}.jpg", quality=88, optimize=True, progressive=True)
        png.unlink()
    big = img / "ikon.png"
    shot(big, 512, 512, kind="touch", lang="en")
    Image.open(big).convert("RGB").resize((180, 180), Image.LANCZOS).save(ROOT / "static/apple-touch-icon.png", optimize=True)
    shot(big, 512, 512, kind="favicon", lang="en")
    Image.open(big).convert("RGBA").resize((32, 32), Image.LANCZOS).save(ROOT / "static/favicon-32.png", optimize=True)
    big.unlink()
    for name in ("static/img/og-en.jpg", "static/img/og-tr.jpg", "static/apple-touch-icon.png", "static/favicon-32.png"):
        with Image.open(ROOT / name) as im:
            print(f"✓ {name}  {im.size[0]}×{im.size[1]}")


if __name__ == "__main__":
    main()
