#!/usr/bin/env python3
"""Build a tiny original symbol font for the nine factory modules."""
import argparse
from pathlib import Path
import math

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


class Symbol:
    def __init__(self):
        self.pen = TTGlyphPen(None)

    def polygon(self, points, hole=False):
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
        if (area > 0) == hole:
            points = list(reversed(points))
        coordinates = [(round(x * 1000 / 32), round((32 - y) * 1000 / 32)) for x, y in points]
        self.pen.moveTo(coordinates[0])
        for point in coordinates[1:]:
            self.pen.lineTo(point)
        self.pen.closePath()

    def circle(self, x, y, radius, stroke=0, fill=False):
        outer = radius if fill else radius + stroke / 2
        steps = 24 if outer >= 3 else 16
        self.polygon([(x + outer * math.cos(t * math.tau / steps), y + outer * math.sin(t * math.tau / steps)) for t in range(steps)])
        if not fill and radius > stroke / 2:
            inner = radius - stroke / 2
            self.polygon([(x + inner * math.cos(t * math.tau / steps), y + inner * math.sin(t * math.tau / steps)) for t in range(steps)], hole=True)

    def line(self, a, b, width=1.7):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        nx, ny = -dy * width / (2 * length), dx * width / (2 * length)
        self.polygon([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
        self.circle(*a, width / 2, fill=True)
        self.circle(*b, width / 2, fill=True)

    def path(self, points, width=1.7):
        for a, b in zip(points, points[1:]):
            self.line(a, b, width)

    def rect(self, x, y, width, height, radius=2, stroke=1.7, fill=False):
        def contour(xx, yy, ww, hh, rr, hole=False):
            points = []
            for cx, cy, angle in [(xx + ww - rr, yy + rr, -90), (xx + ww - rr, yy + hh - rr, 0), (xx + rr, yy + hh - rr, 90), (xx + rr, yy + rr, 180)]:
                points.extend((cx + rr * math.cos(math.radians(angle + t * 90 / 8)), cy + rr * math.sin(math.radians(angle + t * 90 / 8))) for t in range(9))
            self.polygon(points, hole)
        if fill:
            contour(x, y, width, height, radius)
        else:
            half = stroke / 2
            contour(x - half, y - half, width + stroke, height + stroke, radius + half)
            contour(x + half, y + half, width - stroke, height - stroke, max(.1, radius - half), True)

    def arc(self, cx, cy, radius, begin, end):
        angles = [math.radians(begin + i * (end - begin) / 32) for i in range(33)]
        self.polygon([(cx + (radius + .85) * math.cos(t), cy + (radius + .85) * math.sin(t)) for t in angles] +
                     [(cx + (radius - .85) * math.cos(t), cy + (radius - .85) * math.sin(t)) for t in reversed(angles)])
        for t in (angles[0], angles[-1]):
            self.circle(cx + radius * math.cos(t), cy + radius * math.sin(t), .85, fill=True)

    def glyph(self):
        result = self.pen.glyph()
        if result.numberOfContours > 0:
            result.flags[0] |= 0x40  # OVERLAP_SIMPLE: strokes share rounded caps.
        return result


def symbols(index):
    base, accent = Symbol(), Symbol()
    if index == 0:  # Camera silhouette and focus point.
        base.path([(3, 25), (3, 11), (9, 11), (12, 6), (20, 6), (23, 11), (29, 11), (29, 25), (3, 25)])
        base.circle(16, 17, 5, 1.8)
        accent.circle(16, 17, 1.7, fill=True)
    elif index == 1:  # Physical button and indicator LED.
        base.rect(3, 5, 26, 22, 3)
        base.circle(11, 16, 4.5, 1.8)
        base.circle(23, 16, 3.2, 1.6)
        accent.circle(23, 16, 1.7, fill=True)
    elif index == 2:  # Sensing hub with outward sensing arcs.
        base.arc(16, 20, 12, 210, 330)
        base.arc(16, 20, 7.5, 210, 330)
        base.circle(16, 20, 3, 1.7)
        base.line((16, 24), (16, 28))
        base.line((11, 28), (21, 28))
        accent.circle(16, 20, 1.3, fill=True)
    elif index == 3:  # Optical ranging head between distance markers.
        base.path([(7, 7), (4, 7), (4, 25), (7, 25)])
        base.path([(25, 7), (28, 7), (28, 25), (25, 25)])
        base.rect(10, 10, 12, 12, 3)
        base.line((5, 16), (9, 16))
        base.line((23, 16), (27, 16))
        accent.circle(16, 16, 2, fill=True)
    elif index == 4:  # Nine-pixel matrix with a colored center pixel.
        base.rect(3, 3, 26, 26, 4)
        for x in (10, 16, 22):
            for y in (10, 16, 22):
                if (x, y) != (16, 16):
                    base.circle(x, y, 1.4, fill=True)
        accent.circle(16, 16, 1.7, fill=True)
    elif index == 5:  # Thermal probe and hot bulb.
        base.path([(12, 20), (12, 7), (13, 4), (19, 4), (20, 7), (20, 20)])
        base.arc(16, 23, 6, -32, 212)
        for y in (8, 13, 18):
            base.line((24, y), (27, y))
        accent.line((16, 11), (16, 24), 2)
        accent.circle(16, 23, 2.6, fill=True)
    elif index == 6:  # Open relay contacts.
        base.rect(3, 5, 26, 22, 3)
        base.circle(9, 17, 2.2, 1.6)
        base.circle(24, 17, 2.2, 1.6)
        base.line((11, 16), (22, 10))
        base.line((4, 17), (6, 17))
        accent.circle(24, 17, 1, fill=True)
    elif index == 7:  # Expansion pins and IO test core.
        base.rect(8, 6, 16, 20, 3)
        base.rect(12, 11, 8, 10, 1.4)
        for y in (11, 16, 21):
            base.line((4, y), (8, y))
            base.line((24, y), (28, y))
        accent.rect(14.5, 14.5, 3, 3, .5, fill=True)
    elif index == 8:  # Square interaction board, oriented like its inserted position.
        base.rect(3, 3, 26, 26, 3)
        for y in (6, 19):
            base.rect(6, y, 9, 7, 1)
            base.rect(7.4, y + 1.4, 2.5, 2, .2, fill=True)
        base.circle(23, 16, 3.3, 1.5)
        base.circle(23, 25, 1.4, 1.2)
        accent.circle(23, 7, 1.8, fill=True)
    elif index == 9:  # Microphone capsule and stand.
        base.rect(11, 3, 10, 17, 5)
        base.path([(6, 15), (6, 18), (8, 23), (12, 26), (20, 26), (24, 23), (26, 18), (26, 15)])
        base.line((16, 26), (16, 30))
        accent.line((14, 9), (18, 9))
    else:  # Speaker cone and a sound wave.
        base.path([(4, 12), (10, 12), (18, 6), (18, 26), (10, 20), (4, 20), (4, 12)])
        base.arc(18, 16, 10, -45, 45)
        accent.arc(18, 16, 6, -40, 40)
    return base.glyph(), accent.glyph()


def build(output):
    order = ['.notdef', 'space', 'question'] + [f'base_{i}' for i in range(11)] + [f'accent_{i}' for i in range(11)]
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(order)
    glyphs = {'.notdef': Symbol().glyph(), 'space': Symbol().glyph()}
    fallback = Symbol()
    fallback.circle(16, 16, 11, 1.7)
    fallback.path([(12, 11), (14, 8), (18, 8), (21, 11), (20, 14), (16, 17), (16, 19)])
    fallback.circle(16, 23, 1, fill=True)
    glyphs['question'] = fallback.glyph()
    cmap = {32: 'space', 63: 'question'}
    for index in range(11):
        base, accent = symbols(index)
        glyphs[f'base_{index}'], glyphs[f'accent_{index}'] = base, accent
        cmap[ord('A') + index], cmap[ord('a') + index] = f'base_{index}', f'accent_{index}'
    builder.setupCharacterMap(cmap)
    builder.setupGlyf(glyphs)
    metrics = {}
    for name, glyph in glyphs.items():
        glyph.recalcBounds(glyphs)
        metrics[name] = (1000, getattr(glyph, 'xMin', 0))
    builder.setupHorizontalMetrics(metrics)
    builder.setupHorizontalHeader(ascent=1000, descent=0)
    builder.setupOS2(sTypoAscender=1000, sTypoDescender=0, usWinAscent=1000, usWinDescent=0)
    builder.setupNameTable({'familyName': 'Mosaico Modules', 'styleName': 'Regular', 'uniqueFontIdentifier': 'Mosaico Modules 1.0', 'fullName': 'Mosaico Modules', 'psName': 'MosaicoModules', 'version': 'Version 1.0', 'licenseDescription': 'Original project-generated geometric symbols. Apache-2.0.'})
    builder.setupPost()
    builder.setupMaxp()
    builder.font['head'].created = builder.font['head'].modified = 2082844800
    builder.font.recalcTimestamp = False
    builder.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    build(args.output)
    print(f'Generated module symbols: {args.output.stat().st_size} bytes')


if __name__ == '__main__':
    main()
