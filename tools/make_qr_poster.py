"""Make a printable "scan to play" QR poster (A4 PNG) for any address.

Usage:
    pip install segno pillow
    python tools/make_qr_poster.py https://YOUR-APP.onrender.com/arena.html
    python tools/make_qr_poster.py https://YOUR-APP.onrender.com/arena.html --league K7QX2
    python tools/make_qr_poster.py https://claude.ai/artifact/... --title "Twin Architect" --subtitle "Practice mode"

Writes qr-poster.png (A4 at 150 dpi) and qr-code.png (the code alone, for slides).
Always test the code with your own phone before class.
"""
from __future__ import annotations

import argparse
import io
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

import segno
from PIL import Image, ImageDraw, ImageFont

W, H = 1240, 1754                      # A4 at 150 dpi
INK, MUTED, ACCENT, BG = (10, 15, 30), (90, 100, 125), (14, 165, 190), (255, 255, 255)


def font(size: int, bold: bool = False):
    names = (["DejaVuSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf", "Helvetica-Bold.ttf"] if bold
             else ["DejaVuSans.ttf", "Arial.ttf", "arial.ttf", "Helvetica.ttf"])
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def with_league(url: str, league: str | None) -> str:
    if not league:
        return url
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    q["league"] = league.strip().upper()
    return urlunparse(p._replace(query=urlencode(q)))


def wrap(draw, text, f, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        test = (line + " " + w).strip()
        if draw.textlength(test, font=f) <= width:
            line = test
        else:
            lines.append(line)
            line = w
    lines.append(line)
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", help="address players should open, e.g. https://your-app.onrender.com/arena.html")
    ap.add_argument("--league", help="league code to put in the link (optional)")
    ap.add_argument("--title", default="Twin Arena")
    ap.add_argument("--subtitle", default="Legal issues and ethics of digital twins")
    ap.add_argument("--mode", choices=["arena", "practice", "ward"], default="arena", help="which play instructions to print")
    ap.add_argument("--out", default="qr-poster.png")
    a = ap.parse_args()
    if not a.url.startswith(("https://", "http://")):
        ap.error("the address must start with https://")
    url = with_league(a.url, a.league)

    qr = segno.make(url, error="h")                    # high error correction: still scans if printed small or smudged
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=24, border=2, dark="#0A0F1E")
    code = Image.open(buf).convert("RGB")
    code.save("qr-code.png")

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 18], fill=ACCENT)
    d.rectangle([0, H - 18, W, H], fill=ACCENT)
    y = 150
    d.text((W / 2, y), "SCAN TO PLAY", font=font(44, True), fill=ACCENT, anchor="mm")
    y += 95
    d.text((W / 2, y), a.title, font=font(96, True), fill=INK, anchor="mm")
    y += 80
    d.text((W / 2, y), a.subtitle, font=font(36), fill=MUTED, anchor="mm")
    side = 820
    code = code.resize((side, side), Image.NEAREST)
    y += 60
    img.paste(code, ((W - side) // 2, y))
    y += side + 40
    if a.league:
        d.text((W / 2, y), f"League code: {a.league.strip().upper()}", font=font(52, True), fill=INK, anchor="mm")
        y += 70
    steps = (["1. Scan the code with your phone camera.",
              "2. Type a gamer tag (not your real name).",
              "3. 25 seconds per decision. Highest score wins."] if a.mode == "arena" else
             ["1. Scan the code with your phone camera.",
              "2. Pick a twin and build it with 70 credits.",
              "3. Survive 12 months, then compare scores."] if a.mode == "practice" else
             ["1. Scan the code with your phone camera.",
              "2. Pick your group number and your role.",
              "3. Argue your case, then check it against the law."])
    f = font(40)
    x0 = (W - max(d.textlength(s, font=f) for s in steps)) / 2
    for s in steps:
        d.text((x0, y), s, font=f, fill=INK)
        y += 64
    y += 20
    for line in wrap(d, url, font(28), W - 200):
        d.text((W / 2, y), line, font=font(28), fill=MUTED, anchor="mm")
        y += 38
    d.text((W / 2, H - 70), "Educational game. Not legal advice.", font=font(26), fill=MUTED, anchor="mm")
    img.save(a.out, dpi=(150, 150))
    print(f"Wrote {a.out} and qr-code.png for {url}")


if __name__ == "__main__":
    main()
