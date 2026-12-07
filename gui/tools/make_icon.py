"""Gambar logo Buck Monitor -> gui/assets/buck.ico (multi-ukuran) dan buck.png.

Motif: pulsa PWM yang di-chop lalu rata menjadi DC, yaitu kerja buck converter.
Jalankan: python gui/tools/make_icon.py
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "assets")

BG = (14, 15, 16, 255)        # palet "bg" tema gelap
RING = (44, 46, 49, 255)      # palet "line"
ACCENT = (255, 194, 14, 255)  # palet "accent"
S = 1024                      # digambar besar lalu diperkecil (antialias)


def draw():
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad, r = 40, 210
    d.rounded_rectangle((pad, pad, S - pad, S - pad), radius=r, fill=BG, outline=RING, width=14)

    w = 58                                     # tebal garis
    hi, lo, dc = 290, 690, 540                 # level atas, bawah, DC
    x = [200, 290, 400, 490, 600]              # tepi pulsa (duty sekitar 45 %)
    pts = [(x[0], lo), (x[0], hi), (x[1], hi), (x[1], lo), (x[2], lo), (x[2], hi), (x[3], hi), (x[3], lo),
           (x[4], lo), (x[4], dc), (S - 190, dc)]
    d.line(pts, fill=ACCENT, width=w, joint="curve")
    for p in (pts[0], pts[-1]):                # ujung bulat
        d.ellipse((p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2), fill=ACCENT)
    return im


def main():
    os.makedirs(OUT, exist_ok=True)
    im = draw()
    im.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "buck.png"))
    im.save(os.path.join(OUT, "buck.ico"), sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40),
                                                   (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ditulis", OUT)


if __name__ == "__main__":
    main()
