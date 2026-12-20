# Rebuilds static/fonts/beepub-quotes-{serif,sans}.woff2 — the quotation
# marks a chapter in a Latin script is set with (see src/lib/reader/latin.ts).
# Run with:
#   uv run --with fonttools --with brotli python scripts/build-quote-fonts.py \
#     <source-serif-4-latin-wght-normal.woff2> <source-sans-3-latin-wght-normal.woff2>
# (from the packages @fontsource-variable/source-serif-4 and source-sans-3)
#
# Noto Serif TC and Noto Sans TC draw these marks as wide as a Chinese
# character. Their Latin letters are Source Serif and Source Sans, made
# somewhat larger; the marks here are from the same two, made larger by as
# much. The line metrics are Noto's, so that a line keeps its height.
#
# The licence (static/fonts/beepub-quotes-LICENSE.txt) reserves the name
# "Source" for the originals: these go by another.
import io
import subprocess
import sys
import tempfile

from fontTools.ttLib import TTFont

UNICODES = "2018-201A,201C-201E"
# Height of the capital H in Noto over that in Source.
KINDS = (("serif", 0.723 / 0.670, 1.151, 0.286), ("sans", 0.726 / 0.660, 1.160, 0.288))

for src, (kind, scale, ascent, descent) in zip(sys.argv[1:3], KINDS):
    with tempfile.NamedTemporaryFile(suffix=".woff2") as tmp:
        subprocess.run(
            [
                sys.executable, "-m", "fontTools.subset", src,
                f"--unicodes={UNICODES}",
                "--layout-features=",
                "--name-IDs=0,1,2,3,4,5,6,13,14",
                "--flavor=woff2",
                f"--output-file={tmp.name}",
            ],
            check=True,
        )
        font = TTFont(io.BytesIO(open(tmp.name, "rb").read()))
    # The same outlines on a smaller em are a larger font.
    upm = round(font["head"].unitsPerEm / scale)
    font["head"].unitsPerEm = upm
    up, down = round(ascent * upm), round(descent * upm)
    hhea, os2 = font["hhea"], font["OS/2"]
    hhea.ascent, hhea.descent, hhea.lineGap = up, -down, 0
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = up, -down, 0
    os2.usWinAscent, os2.usWinDescent = up, down
    family = f"BeePub Quotes {kind.title()}"
    for record in font["name"].names:
        if record.nameID in (1, 3, 4):
            record.string = family
        elif record.nameID == 6:
            record.string = family.replace(" ", "")
    if "MVAR" in font:
        del font["MVAR"]
    font.flavor = "woff2"
    font.save(f"static/fonts/beepub-quotes-{kind}.woff2")
    print("wrote", kind, "upm", upm)
