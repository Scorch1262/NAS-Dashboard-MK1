"""Erzeugt aus web/logo.svg alle Symbole (benoetigt Playwright und Pillow)."""
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

wurzel = Path(__file__).resolve().parent.parent
svg = (wurzel / "web" / "logo.svg").read_text(encoding="utf-8")

with sync_playwright() as p:
    browser = p.chromium.launch()
    seite = browser.new_page(viewport={"width": 1024, "height": 1024})
    seite.set_content("<style>body{margin:0}svg{display:block;width:1024px;height:1024px}</style>" + svg)
    bild = Image.open(io.BytesIO(seite.screenshot())).convert("RGB")
    browser.close()

# iPad/iPhone runden selbst ab: deckend und ohne eigene Rundung
for name, groesse in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
    bild.resize((groesse, groesse), Image.LANCZOS).save(wurzel / "web" / name)
bild.resize((256, 256), Image.LANCZOS).save(wurzel / "icon.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
