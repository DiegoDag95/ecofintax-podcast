# -*- coding: utf-8 -*-
"""Genera docs/portada.png (3000x3000) con la marca EcoFinTax. Se ejecuta una sola vez en GitHub Actions."""
import glob
import math
import os
import subprocess
import tempfile

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

from .core import DOCS


def fuente(paquete, archivo, destino):
    tmp = tempfile.mkdtemp()
    subprocess.run(["npm", "pack", paquete, "--silent"], cwd=tmp, check=True, capture_output=True)
    tgz = glob.glob(os.path.join(tmp, "*.tgz"))[0]
    subprocess.run(["tar", "xzf", tgz, "-C", tmp], check=True)
    f = TTFont(os.path.join(tmp, "package", "files", archivo))
    f.flavor = None
    f.save(destino)
    return destino


def main():
    ruta = os.path.join(DOCS, "portada.png")
    if os.path.exists(ruta):
        return
    fr_ttf = fuente("@fontsource/fraunces", "fraunces-latin-800-normal.woff2", "/tmp/fraunces.ttf")
    ps_ttf = fuente("@fontsource/public-sans", "public-sans-latin-600-normal.woff2", "/tmp/publicsans.ttf")
    S, PET, MENTA, HUESO, GRIS = 3000, (14, 42, 50), (77, 217, 192), (245, 243, 238), (159, 184, 189)
    im = Image.new("RGB", (S, S), PET)
    d = ImageDraw.Draw(im)
    cx = S // 2
    for i in range(-24, 25):
        h = int(120 + 300 * abs(math.sin(i * 0.55)) * math.exp(-abs(i) / 14))
        x = cx + i * 58
        d.rounded_rectangle([x - 16, 2390 - h // 2, x + 16, 2390 + h // 2], radius=16,
                            fill=MENTA if abs(i) <= 2 else (36, 74, 82))
    u, top = 90, 430
    d.rectangle([cx - u // 2, top, cx + u // 2, top + 950], fill=HUESO)
    d.rectangle([cx - 360, top, cx + 360, top + u], fill=HUESO)
    d.rectangle([cx, top + 430, cx + 290, top + 430 + u], fill=MENTA)
    d.rectangle([cx, top + 950 - u, cx + 360, top + 950], fill=HUESO)
    for texto, ttf, tam, y, color in [("EcoFinTax", fr_ttf, 380, 1480, HUESO), ("Podcast", ps_ttf, 170, 1910, MENTA),
                                      ("Fiscalidad y finanzas en idioma humano", ps_ttf, 110, 2700, GRIS)]:
        f = ImageFont.truetype(ttf, tam)
        d.text((cx - d.textlength(texto, font=f) / 2, y), texto, font=f, fill=color)
    im.save(ruta, optimize=True)


if __name__ == "__main__":
    main()
