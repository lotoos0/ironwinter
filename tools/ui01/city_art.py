"""Private IRONWINTER sprite pipeline. Run from repository root with Pillow 12.2.0."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFilter

CITY = Path("apps/web/src/city-trial")
OUT = Path("output/ui-03d")
REGISTRY = Path("assets/manifest.json")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf8",
        newline="\n",
    )


def clean(image):
    if image.mode != "RGBA":
        raise ValueError("review required: expected RGBA")
    alpha = image.getchannel("A")
    bounds = alpha.point(lambda a: 255 * (a > 8)).getbbox()
    if not bounds or alpha.getextrema()[0] or alpha.getextrema()[1] < 160:
        raise ValueError("review required: no usable silhouette")
    if all(
        alpha.getpixel(p) > 8
        for p in [
            (0, 0),
            (0, image.height - 1),
            (image.width - 1, 0),
            (image.width - 1, image.height - 1),
        ]
    ):
        raise ValueError("review required: possible unremoved background")
    near = alpha.filter(ImageFilter.MaxFilter(5))
    result = image.copy()
    src, dst = image.load(), result.load()
    dust = fringe = 0
    for i, (a, high) in enumerate(zip(alpha.tobytes(), near.tobytes())):
        if not 0 < a < 96:
            continue
        x, y = i % image.width, i // image.width
        if a <= 8 and high < 32:
            dst[x, y] = (0, 0, 0, 0)
            dust += 1
            continue
        r, g, b, _ = src[x, y]
        green = g > max(r, b) + 15
        if high < 160 or (not green and min(r, g, b) <= 220):
            continue
        _, rgb = min(
            ((u - x) ** 2 + (v - y) ** 2, src[u, v][:3])
            for u in range(max(0, x - 2), min(x + 3, image.width))
            for v in range(max(0, y - 2), min(y + 3, image.height))
            if src[u, v][3] >= 160
        )
        if max(rgb) < 180 or (green and rgb[1] <= max(rgb[0], rgb[2]) + 15):
            dst[x, y] = (*rgb, a)
            fringe += 1
    return result, bounds, dust, fringe


def normalized(image):
    canvas = Image.new("RGBA", (1536, 1536))
    size = tuple(round(v * 1260 / max(image.size)) for v in image.size)
    canvas.paste(
        image.resize(size, Image.Resampling.LANCZOS),
        tuple((1536 - v) // 2 for v in size),
    )
    return canvas


def process(key, cfg, layout, tmp):
    path = Path(cfg["source"])
    with Image.open(path) as src:
        if src.format != "PNG":
            raise ValueError(f"{path}: review non-PNG master")
        cleaned, bounds, dust, fringe = clean(src)
        raw = src.getchannel("A").getbbox()
    left, top, right, bottom = bounds
    crop = cleaned.crop(bounds)
    w, h = crop.size
    width = cfg["width"]
    height = width * h / w
    pivot = cfg.get("pivot") or [0.5, 1 - cfg["front"] / height]
    foot = layout["generatorFootprint" if key == "generator" else "footprint"]
    if "front" in cfg or "foundation" in cfg:
        solid = crop.getchannel("A").point(lambda a: 255 * (a > 128))
        for x in range(w):
            column = solid.crop((x, 0, x + 1, h)).getbbox()
            if (
                column
                and (
                    (column[3] - 1 - h * pivot[1])
                    + abs(x - w * pivot[0]) * foot[1] / foot[0]
                )
                * width
                / w
                > foot[1] / 2
            ):
                raise ValueError(f"{key}: front overhang, review pivot")
    master = tmp / (key + ".png")
    normalized(crop).save(master, compress_level=4)
    review = left == 0 or top == 0 or right == src.width or bottom == src.height
    record = dict(
        reference=cfg["reference"],
        source=path.as_posix(),
        sourceSize=src.size,
        sourceBytes=path.stat().st_size,
        sha256=digest(path),
        format="PNG",
        mode="RGBA",
        rawBounds=raw,
        trim=[left, top, w, h],
        pivot=pivot,
        footprint=foot,
        selection=layout[cfg["selection"]],
        render=[width, height],
        dust=dust,
        fringe=fringe,
        status="review-source-edge" if review else "processed",
        normalized=dict(
            size=[1536, 1536], bytes=master.stat().st_size, sha256=digest(master)
        ),
        files=[],
    )
    if "foundation" in cfg:
        record["foundation"] = cfg["foundation"]
    for size in [320, 640] if key == "generator" else [256, 512]:
        pad = size // 64
        inner = size - 2 * pad
        if inner > w:
            raise ValueError(f"{key}: insufficient resolution")
        resized = crop.resize((inner, round(inner * h / w)), Image.Resampling.LANCZOS)
        web = Image.new("RGBA", (size, resized.height + 2 * pad))
        web.paste(resized, (pad, pad))
        file = tmp / f"{key}--city--{size}w.webp"
        web.save(file, quality=90, alpha_quality=100, method=5)
        record["files"].append(
            dict(
                name=file.name,
                width=size,
                height=web.height,
                pad=pad,
                bytes=file.stat().st_size,
                sha256=digest(file),
            )
        )
    return record


def sheet(sprites):
    snow = Image.open("design/references/city_terrain_base_v2.png").convert("RGB")
    board = Image.new("RGB", (1920, 12 * 240), "#172731")
    for i, (key, s) in enumerate(sprites.items()):
        sprite = Image.open(CITY / "sprites" / s["files"][1]["name"])
        width = round(s["render"][0] * 64 / 62)
        sprite = sprite.resize(
            (width, round(width * sprite.height / sprite.width)),
            Image.Resampling.LANCZOS,
        )
        x, y = i // 12 * 960, i % 12 * 240
        for j, color in enumerate(["#172731", "#edf3fb", None]):
            tile = (
                Image.new("RGB", (320, 240), color)
                if color
                else snow.crop((550, 340, 870, 580))
            )
            dx, dy = s["pivot"]
            px = round(160 - width / 64 - dx * s["render"][0])
            py = round(154 - width / 64 - dy * s["render"][1])
            tile.paste(sprite, (px, py), sprite)
            draw = ImageDraw.Draw(tile)
            if j == 2:
                a, b = (v // 2 for v in s["footprint"])
                draw.polygon(
                    [(160 - a, 154), (160, 154 - b), (160 + a, 154), (160, 154 + b)],
                    outline="#af3720",
                )
                draw.line((155, 154, 165, 154), fill="red")
                draw.line((160, 149, 160, 159), fill="red")
            draw.text((6, 218), key, fill="white" if j == 0 else "black")
            board.paste(tile, (x + j * 320, y))
    board.save(OUT / "contact.png")


def export(sprites, layout):
    registry = read(REGISTRY)
    keep = [
        r
        for r in registry["assets"]
        if not r["path"].startswith((CITY / "sprites").as_posix() + "/")
    ]
    css = ["/* Generated geometry from anchors.json and measured PNGs */"]
    vw, vh = layout["viewport"]
    for p in layout["plots"]:
        n, x, y = p["number"], p["x"], p["y"]
        w, h = layout["generatorFootprint" if n == 0 else "footprint"]
        css.append(
            f'.trial-lot[data-plot="{n}"] {{ left:{(x - w / 2) * 100 / vw:.5f}%; top:{(y - h / 2) * 100 / vh:.5f}%; '
            f"width:{w * 100 / vw:.5f}%; height:{h * 100 / vh:.5f}%; --depth:{y}; }}"
        )
    for key, s in sprites.items():
        w, h = s["selection"]
        rw, rh = s["render"]
        x, y = s["pivot"]
        css.append(
            f'.trial-lot img[data-building="{key}"] {{ width:{rw * 6400 / 62 / w:.6f}%; '
            f"left:{50 - (x + 1 / 62) * rw * 100 / w:.5f}%; top:{50 - (y * rh + rw / 62) * 100 / h:.5f}%; }}"
        )
        for f in s["files"]:
            keep.append(
                dict(
                    id=f"city-{key}-{f['width']}",
                    path=(CITY / "sprites" / f["name"]).as_posix(),
                    provenance=s["source"],
                    source_sha256=s["sha256"],
                    sha256=f["sha256"],
                    license="Distribution rights pending owner confirmation",
                    attribution=None,
                    status="internal-review",
                )
            )
    registry["assets"] = keep
    save(REGISTRY, registry)
    save(CITY / "sprites.json", sprites)
    (CITY / "geometry.css").write_text(
        "\n".join(css) + "\n", encoding="utf8", newline="\n"
    )


def main():
    config = read(Path(__file__).with_name("buildings.json"))
    layout = read(CITY / "anchors.json")
    parser = argparse.ArgumentParser()
    parser.add_argument("building", nargs="?", choices=list(config))
    args = parser.parse_args()
    ids = [args.building] if args.building else list(config)
    sprites = read(CITY / "sprites.json") if args.building else {}
    OUT.mkdir(parents=True, exist_ok=True)
    (CITY / "sprites").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT) as work:
        tmp = Path(work)
        for key in ids:
            sprites[key] = process(key, config[key], layout, tmp)
            print(key, sprites[key]["status"], flush=True)
        if len({s["sha256"] for s in sprites.values()}) != len(sprites):
            raise ValueError("review duplicate sources")
        for file in tmp.iterdir():
            file.replace(
                (OUT if file.suffix == ".png" else CITY / "sprites") / file.name
            )
    export(sprites, layout)
    if not args.building:
        sheet(sprites)


if __name__ == "__main__":
    main()
