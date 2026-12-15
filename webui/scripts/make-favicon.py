"""Generate the favicon set from the bench-instrument design tokens.

The mark is the rail's segmented meter quoted as a glyph: four ascending
amber bars on the blue-steel panel — signal strength (the product's
subject) that also reads as a level meter (the instrument identity).

Tokens come from webui/src/theme.ts / styles.css; keep them in sync.

Run (repo root):  python webui/scripts/make-favicon.py
Outputs into webui/public/ — Vite copies public/ verbatim into dist/.
"""

from pathlib import Path

from PIL import Image, ImageDraw

PANEL = (26, 35, 44, 255)  # --bg-panel  #1A232C
AMBER = (245, 165, 36, 255)  # --amber     #F5A524
SS = 8  # supersample factor for crisp downscales

# Geometry in 64-space: baseline y, bar width/gap, ascending heights.
BASE, WIDTH, GAP = 50, 9, 6
HEIGHTS = (14, 22, 30, 38)

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def master(size: int) -> Image.Image:
    """Render one square icon at `size` px (drawn at SS× then downsampled).

    Geometry is authored in 64-space (BASE/WIDTH/HEIGHTS) and scaled to
    the target size, so every size gets the same composition.
    """
    k = size / 64 * SS  # 64-space unit → device px (incl. supersample)
    s = size * SS
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(size * 0.22 * SS), fill=PANEL)

    total = len(HEIGHTS) * WIDTH + (len(HEIGHTS) - 1) * GAP  # in 64-space
    x0 = (64 - total) / 2
    for i, h in enumerate(HEIGHTS):
        x = x0 + i * (WIDTH + GAP)
        d.rounded_rectangle(
            [x * k, (BASE - h) * k, (x + WIDTH) * k, BASE * k],
            radius=max(1, int(WIDTH / 2 * k)),
            fill=AMBER,
        )
    return im.resize((size, size), Image.LANCZOS)


def main() -> None:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for n in (16, 32):
        master(n).save(PUBLIC / f"favicon-{n}x{n}.png")
    # ICO carries 16/32/48 for legacy callers that request /favicon.ico.
    imgs = [master(n) for n in (16, 32, 48)]
    imgs[2].save(
        PUBLIC / "favicon.ico",
        format="ICO",
        append_images=imgs[:2],
        sizes=[(16, 16), (32, 32), (48, 48)],
    )
    with Image.open(PUBLIC / "favicon.ico") as ico:
        print(f"favicon.ico sizes: {sorted(ico.info.get('sizes', []))}")
    for p in sorted(PUBLIC.glob("favicon*")):
        print(f"  {p.name} ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
