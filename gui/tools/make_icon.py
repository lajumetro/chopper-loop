"""Generate Buck Monitor icon -> gui/assets/buck.ico (multi-size) and buck.png.

Motif: chopped PWM pulses averaged down to DC, representing buck converter operation.
Run: python gui/tools/make_icon.py
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "assets")

BG = (14, 15, 16, 255)        # dark theme "bg" palette
RING = (44, 46, 49, 255)      # "line" palette
ACCENT = (255, 194, 14, 255)  # "accent" palette
S = 1024                      # drawn large and downsampled (antialias)


def draw():
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad, r = 40, 210
    d.rounded_rectangle((pad, pad, S - pad, S - pad), radius=r, fill=BG, outline=RING, width=14)

    w = 58                                     # line thickness
    hi, lo, dc = 290, 690, 540                 # high, low, and DC levels
    x = [200, 290, 400, 490, 600]              # pulse edges (~45% duty)
    pts = [(x[0], lo), (x[0], hi), (x[1], hi), (x[1], lo), (x[2], lo), (x[2], hi), (x[3], hi), (x[3], lo),
           (x[4], lo), (x[4], dc), (S - 190, dc)]
    d.line(pts, fill=ACCENT, width=w, joint="curve")
    for p in (pts[0], pts[-1]):                # rounded endpoints
        d.ellipse((p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2), fill=ACCENT)
    return im


def main():
    os.makedirs(OUT, exist_ok=True)
    im = draw()
    im.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "buck.png"))
    im.save(os.path.join(OUT, "buck.ico"), sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40),
                                                   (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT)


if __name__ == "__main__":
    main()
