"""Extract Build 691 text tables and game textures without changing the install."""

import argparse
import json
import struct
import sys
from collections import Counter
from pathlib import Path

import lz4.block
from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT.parents[1] / "Tools" / "localization"))
from workflow_resource_occurrences import export_occurrences


def unpack(path):
    data = path.read_bytes()
    size, compressed = struct.unpack_from("<II", data)
    if len(data) != compressed + 8:
        raise ValueError(f"Invalid compressed length: {path}")
    blob = lz4.block.decompress(data[8:], uncompressed_size=size)
    magic, groups = struct.unpack_from("<4sI", blob)
    if magic != b" PSR" or len(blob) != size:
        raise ValueError(f"Invalid bundle: {path}")
    offset = 8
    for _ in range(groups):
        magic, group, count = struct.unpack_from("<4s4sI", blob, offset)
        if magic != b"SPSR":
            raise ValueError(f"Invalid group: {path} at {offset}")
        offset += 12
        for _ in range(count):
            resource, length = struct.unpack_from("<II", blob, offset)
            offset += 8
            entry = blob[offset:offset + length]
            if len(entry) != length:
                raise ValueError(f"Truncated entry: {path} at {offset}")
            yield group, resource, entry
            offset += length
    if offset != len(blob):
        raise ValueError(f"Unexpected trailing data: {path}")


def texts(entry):
    count, = struct.unpack_from("<I", entry, 4)
    keys = struct.unpack_from(f"<{count}I", entry, 8)
    offset = 8 + 4 * count
    seen = Counter()
    for key in keys:
        size, = struct.unpack_from("<I", entry, offset)
        raw = entry[offset + 4:offset + 4 + size]
        if len(raw) != size or not raw.endswith(b"\0") or b"\0" in raw[:-1]:
            raise ValueError(f"Invalid text field {key:08x}")
        yield key, seen[key], raw[:-1].decode("utf-8")
        seen[key] += 1
        offset += 4 + size
    if offset != len(entry):
        raise ValueError("Unexpected trailing text table data")


def text_locator(bundle, resource, key, index):
    return f"{bundle}#TEXT/{resource:08x}/{key:08x}/{index}"


def game_texts(game):
    scenes = sorted({path.name.rsplit(".", 2)[0] for path in game.glob("*.bundle")})
    for scene in scenes:
        effective = {}
        for language in ("base", "en"):
            bundle = game / f"{scene}.{language}.bundle"
            if not bundle.is_file():
                continue
            for group, resource, entry in unpack(bundle):
                if group != b"EMAG" or entry[:4] != b"TXET":
                    continue
                for key, index, source in texts(entry):
                    locator = text_locator(bundle.name, resource, key, index)
                    effective[resource, key, index] = (locator, source, language)
        for locator, source, language in effective.values():
            if source.strip():
                yield scene, locator, source, language


def frames(entry):
    if entry[:4] == b" XET":
        format_id, width, height, levels, size = struct.unpack_from("<5I", entry, 4)
        if (format_id, levels, size, len(entry)) != (29, 1, width * height * 4, 24 + size):
            raise ValueError("Unsupported texture format")
        yield 0, Image.frombytes("RGBA", (width, height), entry[24:])
        return
    width, height, frame_count, colors = struct.unpack_from("<4I", entry, 4)
    offset = 20 + 4 * colors
    palette = entry[20:offset]
    for index in range(frame_count):
        duration, size = struct.unpack_from("<fI", entry, offset)
        offset += 8
        pixels = lz4.block.decompress(entry[offset:offset + size], uncompressed_size=width * height)
        if len(pixels) != width * height or max(pixels) >= colors:
            raise ValueError(f"Invalid palette frame: {index}, duration {duration}")
        image = Image.frombytes("P", (width, height), pixels)
        image.putpalette(palette, rawmode="RGBA")
        yield index, image.convert("RGBA")
        offset += size
    if offset != len(entry):
        raise ValueError("Unexpected trailing atlas data")


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=PROJECT / "Game")
    parser.add_argument("kind", choices=("text", "images"))
    args = parser.parse_args()
    bundles = sorted((*args.game.glob("*.base.bundle"), *args.game.glob("*.en.bundle")))
    if not bundles:
        raise ValueError("Game directory contains no bundles")
    if args.kind == "text":
        rows, context = [], {}
        for scene, locator, source, language in game_texts(args.game):
            rows.append(dict(resource=locator, source=source))
            note = "英语资源" if language == "en" else "基础资源回退，可能为德语、英语或专名"
            context[str(len(rows))] = dict(group=scene, scene=scene, resource=locator, note=note)
        prefix = f"{PROJECT.name}_text"
        count = export_occurrences(rows, PROJECT / f"{prefix}.csv", PROJECT / f"{prefix}.mapping.json")
        context_dir = PROJECT / "TranslateFiles" / "extraction"
        context_dir.mkdir(parents=True, exist_ok=True)
        write_json(context_dir / "context.json", context)
        print(f"Extracted {count} text occurrences")
    else:
        provenance = {}
        image_dir = PROJECT / "ImageText" / "exported"
        image_dir.mkdir(parents=True)
        for bundle in bundles:
            for group, resource, entry in unpack(bundle):
                tag = entry[:4]
                if group != b" XFG" or tag not in (b" XET", b"XETA"):
                    continue
                kind = tag[::-1].decode().strip()
                for index, image in frames(entry):
                    name = f"{bundle.name}--{kind}-{resource:08x}-{index:04d}.png"
                    if name in provenance:
                        raise ValueError(f"Duplicate texture identity: {name}")
                    image.save(image_dir / name, compress_level=1)
                    provenance[name] = dict(bundle=bundle.name, kind=kind,
                                            resource=f"{resource:08x}", frame=index)
        write_json(image_dir.parent / "provenance.json", provenance)
        print(f"Exported {len(provenance)} texture frames")


if __name__ == "__main__":
    main()
