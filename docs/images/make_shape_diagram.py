#!/usr/bin/env python3
"""
make_shape_diagram.py -- draw the LFO Shape Mod diagram in the README.

Uses the design's formulas, not the firmware's code. Writes lfo_shape_mod_light.svg and
lfo_shape_mod_dark.svg next to itself, because GitHub shows whichever suits the reader's theme.

Usage: python3 docs/images/make_shape_diagram.py
"""

import math
import os

SETTINGS = (-63, -32, 0, 32, 63)
LEVELS = (-0.35, 0.7, -0.8, 0.25, 0.95, -0.15, -0.6)        # an example of random values
THEMES = {
	"light": {"bg": "#ffffff", "ink": "#1b1817", "soft": "#5f5856", "line": "#ddd6d3", "old": "#a59c98", "new": "#c9211e", "mid": "#f4f0ee"},
	"dark": {"bg": "#161413", "ink": "#f4efec", "soft": "#b3aaa6", "line": "#3a3533", "old": "#7d7470", "new": "#ff6f61", "mid": "#211e1c"},
}
WIDTH, MARGIN, GAP, TOP, ROW, HEIGHT, POINTS = 1100, 30, 12, 142, 206, 100, 480
CELL = (WIDTH - 2 * MARGIN - 4 * GAP) / 5


def bend(x, m):
	"""
	Round (m below 0) or clip (above 0) a level between -1 and 1.

	Shared by the triangle and both saws.
	"""
	if m < 0:
		return x + (math.sin(math.pi * x / 2) - x) * -m / 63
	return max(-1, min(1, x * (1 + 3 * m / 63)))


def duty(m):
	"""
	The share of a cycle that the square is high.

	2% to 98%, so it never disappears.
	"""
	return 0.5 + m * 0.48 / 63


def glide(t, m):
	"""
	Random: six steps across the picture, each reached by a glide.

	The setting decides how much of the step the glide takes.
	"""
	step = min(5, int(t * 6))
	f, share, a, b = t * 6 - step, abs(m) / 63, LEVELS[step], LEVELS[step + 1]
	if not share or f >= share:
		return b
	u = f / share
	return a + (b - a) * (u * u * (3 - 2 * u) if m < 0 else u)


SAW_CAPTIONS = ("S-curve", "slight curve", "normal", "clipped", "steep ramp")
WAVES = (       # name, note, cycles shown, function, captions
	("Triangle", "Rounds toward a sine, or clips toward a trapezoid.", 2,
		lambda p, m: bend(4 * p - 1 if p < 0.5 else 3 - 4 * p, m), ("sine", "rounder", "normal", "clipped", "trapezoid")),
	("Saw", "The ramp bends into an S-curve, or clips flat at both ends.", 2, lambda p, m: bend(2 * p - 1, m), SAW_CAPTIONS),
	("Reverse saw", "The same as saw, running downward.", 2, lambda p, m: bend(1 - 2 * p, m), SAW_CAPTIONS),
	("Square", "The high part of the cycle gets narrower or wider.", 2,
		lambda p, m: -1 if p < 1 - duty(m) else 1, ["%d%% high" % round(duty(m) * 100) for m in SETTINGS]),
	("Random", "The same random levels every time. Only the travel between them changes.", 1, glide,
		("curved glide", "curve, then hold", "hard steps", "line, then hold", "straight glide")),
)


def curve(wave, cycles, m, left, top):
	"""
	The path of one wave, with jumps drawn as vertical lines.

	Points in the middle of a straight stretch are dropped to keep the file small.
	"""
	points, last = [], None
	for i in range(POINTS + 1):
		t = min(i / POINTS, 0.999999)
		v = wave(t if cycles == 1 else t * cycles % 1, m)
		x, y = left + CELL * i / POINTS, lambda level: top + HEIGHT * (0.5 - 0.42 * level)
		if last is not None and abs(v - last) > 0.2:
			points.append((x, y(last)))
		points.append((x, y(v)))
		last = v
	kept = [points[0]]
	for here, after in zip(points[1:], points[2:]):
		(x0, y0), (x1, y1), (x2, y2) = kept[-1], here, after
		if abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)) > 0.02 * (abs(x2 - x0) + abs(y2 - y0)):
			kept.append(here)
	return "M" + "L".join("%.1f %.1f" % p for p in [*kept, points[-1]])


def draw(theme):
	"""
	The whole diagram as SVG text.

	Only system fonts, because images on GitHub cannot load others.
	"""
	total = TOP + ROW * len(WAVES)
	out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="Helvetica, Arial, sans-serif">' % (WIDTH, total),
		"<title>What Shape Mod does to each LFO wave</title>",
		"<style>text{fill:%(ink)s}.s{fill:%(soft)s}path{fill:none;stroke-linejoin:round}.z{stroke:%(line)s}"
		".o{stroke:%(old)s;stroke-width:1.5}.n{stroke:%(new)s;stroke-width:2.5}</style>" % theme,
		'<rect width="%d" height="%d" fill="%s"/>' % (WIDTH, total, theme["bg"])]

	def text(x, y, size, words, extra=""):
		"""
		Append one line of text.

		`extra` holds further attributes.
		"""
		out.append('<text x="%.1f" y="%.1f" font-size="%d" %s>%s</text>' % (x, y, size, extra, words))

	text(MARGIN, 48, 34, "What Shape Mod does to each LFO wave", 'font-weight="700"')
	text(MARGIN, 78, 17, "Left is fully negative, right is fully positive. The middle column is 0 and is always the stock wave.")
	for x, kind, label in ((MARGIN, "n", "With Shape Mod"), (MARGIN + 190, "o", "Stock wave")):
		out.append('<path class="%s" d="M%d 106h26"/>' % (kind, x))
		text(x + 34, 112, 16, label, 'class="s"')
	for row, (name, note, cycles, wave, captions) in enumerate(WAVES):
		top = TOP + ROW * row
		out.append('<path class="z" d="M%d %dH%d"/>' % (MARGIN, top, WIDTH - MARGIN))
		out.append('<text x="%d" y="%d" font-size="23" font-weight="700">%s<tspan class="s" dx="14" font-size="16" font-weight="400">%s</tspan></text>' % (
			MARGIN, top + 32, name, note))
		for column, m in enumerate(SETTINGS):
			left, box = MARGIN + column * (CELL + GAP), top + 46
			if not m:
				out.append('<rect x="%.1f" y="%d" width="%.1f" height="152" fill="%s"/>' % (left, box, CELL, theme["mid"]))
			out.append('<path class="z" d="M%.1f %dh%.1f"/>' % (left, box + HEIGHT // 2, CELL))
			if m:
				out.append('<path class="o" d="%s"/>' % curve(wave, cycles, 0, left, box))
			out.append('<path class="n" d="%s"/>' % curve(wave, cycles, m, left, box))
			text(left + CELL / 2, box + 122, 16, ("%+d" % m).replace("-", "\u2212") if m else "0", 'text-anchor="middle" font-weight="700"')
			text(left + CELL / 2, box + 141, 14, captions[column], 'text-anchor="middle"')
	return "\n".join(out) + "\n</svg>\n"


def main():
	"""
	Write one file per theme.

	The colours are the only difference.
	"""
	folder = os.path.dirname(os.path.abspath(__file__))
	for name, theme in THEMES.items():
		with open(os.path.join(folder, "lfo_shape_mod_%s.svg" % name), "w", encoding="utf-8") as fh:
			fh.write(draw(theme))


if __name__ == "__main__":
	main()
