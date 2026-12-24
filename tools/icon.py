"""Erzeugt icon.ico (benoetigt Pillow)."""
from PIL import Image, ImageDraw

bild = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
z = ImageDraw.Draw(bild)
z.rounded_rectangle((0, 0, 1023, 1023), 200, fill="#0b0e11")
z.polygon([(512, 150), (874, 512), (512, 874), (150, 512)], outline="#f5a524", width=52)
z.polygon([(512, 370), (654, 512), (512, 654), (370, 512)], fill="#f5a524")
bild.resize((256, 256), Image.LANCZOS).save("icon.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
