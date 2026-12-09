#!/usr/bin/env python3
"""Export the approved launcher SVG; never recreate retired design studies."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'assets/idea-icons'
NAME = 'hello-mosaico'
SIZES = (56, 64, 96, 108, 512)


def write(path, data):
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def png(image, **options):
    output = io.BytesIO()
    image.save(output, format='PNG', optimize=True, **options)
    return output.getvalue()


def rasterize(renderer, source, size):
    from PIL import Image
    tree = ET.fromstring(source)
    tile = next(item for item in tree if item.attrib.get('id') == 'tile')
    tile.set('rx', str(10 * 108 / 56 if size == 56 else 18 * 108 / 96 if size == 96 else 18))
    result = subprocess.run([renderer, '-w', str(size * 4), '-h', str(size * 4)],
                            input=ET.tostring(tree), check=True, stdout=subprocess.PIPE)
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)


def device_icon(image):
    from PIL import Image
    image = image.quantize(colors=16, method=Image.Quantize.FASTOCTREE,
                           dither=Image.Dither.NONE).convert('RGBA')
    colors = set(image.getdata())
    remap = {}
    for color in ((32, 35, 38, 255), (240, 242, 241, 255), (255, 100, 57, 255)):
        nearest = min(colors, key=lambda item: sum((a - b) ** 2 for a, b in zip(item, color)))
        remap[nearest] = color
    image.putdata([remap.get(pixel, pixel) for pixel in image.getdata()])
    return image


def check(output):
    manifest = json.loads((output / (NAME + '-manifest.json')).read_text())
    for name, expected in manifest['files_sha256'].items():
        if hashlib.sha256((output / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Icon differs from its manifest: ' + name)


def export(renderer, output):
    output.mkdir(parents=True, exist_ok=True)
    source = (ROOT / (NAME + '.svg')).read_bytes()
    paths = [output / (NAME + '.svg')]
    write(paths[0], source)
    for size in SIZES:
        image = rasterize(renderer, source, size)
        path = output / (NAME + '-' + str(size) + '.png')
        write(path, png(image))
        paths.append(path)
        if size == 64:
            device = output / (NAME + '-device.png')
            write(device, png(device_icon(image), compress_level=9))
    paths.append(device)
    manifest = json.loads((ROOT / (NAME + '-manifest.json')).read_text())
    manifest['device_export']['bytes'] = device.stat().st_size
    manifest['files_sha256'] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in paths}
    write(output / (NAME + '-manifest.json'),
          (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode())
    check(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--renderer', default=shutil.which('rsvg-convert'))
    parser.add_argument('--output', type=Path, default=ROOT)
    parser.add_argument('--check', action='store_true', help='Check existing exports without rendering')
    args = parser.parse_args()
    if args.check:
        check(args.output)
    else:
        if not args.renderer:
            parser.error('Set --renderer to the existing rsvg-convert installation')
        export(args.renderer, args.output)
    print('PASS Hello Mosaico icon exports')


if __name__ == '__main__':
    main()
