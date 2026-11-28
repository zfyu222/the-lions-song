"""Build replacement Molecule Engine bundles in a staging directory."""

import argparse
import hashlib
import json
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

import lz4.block
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

from extract import PROJECT, frames, game_texts, text_locator, texts, unpack
from workflow_resource_occurrences import project_resolutions

sys.path.insert(0, str(PROJECT.parents[1] / "Tools" / "image_text"))
from core import load_image, pixel_hash

FONT_HEADER = struct.Struct("<4sIII4H")
GLYPH = struct.Struct("<HHHHhhhHH")
EFFECT = re.compile(r"</>|<[A-Za-z][^<>\n]{0,50}>")
BUILD_EXE_SHA256 = "22293d70520138d8c7ff2e13979dc74e3643b66a1ca4dda860d4a19daf2f6cc7"
STEAM_EXE_SHA256 = "745ecce83e11c1f3e15dcdc4398fc4f3481aca05a56ba5e6afa51c770d35218d"
SUPPORTED_BUILDS = {BUILD_EXE_SHA256: 691, STEAM_EXE_SHA256: 683}
MAX_FONT_WIDTH = 2048
MAX_FONT_HEIGHT = 4096


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def encode_bundle(records):
    groups = []
    for group, resource, data in records:
        if not groups or groups[-1][0] != group:
            groups.append((group, []))
        groups[-1][1].append(struct.pack("<II", resource, len(data)) + data)
    raw = bytearray(struct.pack("<4sI", b" PSR", len(groups)))
    for group, entries in groups:
        raw.extend(struct.pack("<4s4sI", b"SPSR", group, len(entries)))
        raw.extend(b"".join(entries))
    compressed = lz4.block.compress(bytes(raw), store_size=False)
    return struct.pack("<II", len(raw), len(compressed)) + compressed


def translated_table(bundle, resource, entry, replacements):
    fields = list(texts(entry))
    parts = [entry[:8 + 4 * len(fields)]]
    changed = False
    for key, index, source in fields:
        locator = text_locator(bundle, resource, key, index)
        target = replacements.get(locator, source)
        if not target.strip() and source.strip():
            raise ValueError(f"Empty translation for {locator}")
        if "\0" in target or Counter(EFFECT.findall(source)) != Counter(EFFECT.findall(target)):
            raise ValueError(f"Invalid translated game markup for {locator}")
        changed |= target != source
        value = target.encode("utf-8") + b"\0"
        parts.append(struct.pack("<I", len(value)))
        parts.append(value)
    return b"".join(parts) if changed else entry


def add_glyphs(data, font_path, required):
    tag, width, height, image_size, line_height, ascent, count, pairs = FONT_HEADER.unpack_from(data)
    if tag != b"TNOF" or image_size != width * height:
        raise ValueError("Unsupported bitmap font")
    codes = struct.unpack_from(f"<{count}I", data, FONT_HEADER.size)
    glyph_start = FONT_HEADER.size + 4 * count
    pair_start = glyph_start + GLYPH.size * count
    pair_end = pair_start + 8 * pairs
    if pair_end + image_size != len(data) or tuple(sorted(set(codes))) != codes:
        raise ValueError("Invalid bitmap font tables")
    added = sorted(required.difference(codes))
    if not added:
        return data

    glyphs = {
        code: data[offset:offset + GLYPH.size]
        for code, offset in zip(codes, range(glyph_start, pair_start, GLYPH.size))
    }
    # Build 691 crashes on the 4096×4096 title font. Preserve the original
    # image and keep the appended glyphs within the tested 2048×4096 bound.
    new_width = max(width, min(MAX_FONT_WIDTH, 1024 if line_height <= 16 else 2048))
    size = max(line_height, ascent + 2)
    while True:
        masks = rasterize_glyphs(font_path, size, added)
        locations, bottom = place_glyphs(masks, new_width, height)
        if bottom <= MAX_FONT_HEIGHT:
            break
        size -= 1
        if size < 8:
            raise ValueError("New glyphs cannot fit the Build 691 font atlas")
    new_height = 1 << (bottom - 1).bit_length()
    atlas = Image.new("L", (new_width, new_height))
    atlas.paste(Image.frombytes("L", (width, height), data[pair_end:]), (0, 0))
    for (code, mask, left, top, advance), (x, y) in locations:
        glyphs[code] = GLYPH.pack(x, y, mask.width, mask.height, left, ascent + top, advance, 0, 0)
        atlas.paste(mask, (x, y))
    keys = sorted(glyphs)
    header = FONT_HEADER.pack(tag, new_width, new_height, new_width * new_height,
                              line_height, ascent, len(keys), pairs)
    return (header + struct.pack(f"<{len(keys)}I", *keys) +
            b"".join(glyphs[code] for code in keys) + data[pair_start:pair_end] + atlas.tobytes())


def rasterize_glyphs(font_path, size, codes):
    font = ImageFont.truetype(str(font_path), size=size)
    masks = []
    for code in codes:
        char = chr(code)
        left, top, right, bottom = font.getbbox(char, anchor="ls")
        mask = Image.new("L", (max(1, right - left), max(1, bottom - top)))
        ImageDraw.Draw(mask).text((-left, -top), char, font=font, fill=255, anchor="ls")
        masks.append((code, mask, left, top, max(1, round(font.getlength(char)))))
    return masks


def place_glyphs(masks, width, height):
    x, y, row_height = 1, height + 1, 0
    locations = []
    for item in sorted(masks, key=lambda item: item[1].height, reverse=True):
        mask = item[1]
        if x + mask.width + 1 > width:
            x, y, row_height = 1, y + row_height + 2, 0
        locations.append((item, (x, y)))
        x += mask.width + 2
        row_height = max(row_height, mask.height)
    return locations, y + row_height + 1


def image_replacements(manifest_path):
    replacements = defaultdict(dict)
    if manifest_path is None:
        return replacements
    root = manifest_path.resolve().parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest.get("mode") != "texture" or manifest.get("status") != "ready_for_engine_adapter"
            or manifest.get("stage") != "final"
            or manifest.get("visual_review", {}).get("status") != "static_pass"):
        raise ValueError("A visually verified final texture manifest is required")
    image_csv = PROJECT / f"{PROJECT.name}_images_text_translated.csv"
    if hashlib.sha256(image_csv.read_bytes()).hexdigest() != manifest["translation_csv_sha256"]:
        raise ValueError("Image translation changed after visual review")
    provenance = {}
    for entry in manifest["entries"]:
        key = entry["image_id"]
        if provenance.setdefault(key, entry["sources"]) != entry["sources"]:
            raise ValueError(f"Conflicting source provenance: {key}")
    for row in manifest["files"]:
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"Invalid rendered texture: {path}")
        image = load_image(path)
        if row["visual_evidence"]["decision"]["decision"] != "pass":
            raise ValueError(f"Texture failed visual review: {path}")
        for source in provenance[row["image_id"]]:
            metadata = source["provenance"]
            name = metadata["bundle"]
            key = (metadata["kind"], int(metadata["resource"], 16), metadata["frame"])
            if Path(name).name != name or not name.endswith(".bundle") or key in replacements[name]:
                raise ValueError(f"Invalid or duplicate texture locator: {name} {key}")
            replacements[name][key] = (row["image_id"], image)
    return replacements


def rewrite_texture(entry, resource, replacements):
    kind = entry[:4][::-1].decode().strip()
    pending = {index: replacement for (tag, key, index), replacement in replacements.items()
               if (tag, key) == (kind, resource)}
    if not pending:
        return entry
    updated = {}
    for index, original in frames(entry):
        if index not in pending:
            continue
        image_id, image = pending.pop(index)
        if pixel_hash(original) != image_id or image.size != original.size:
            raise ValueError(f"Source texture mismatch: {kind}/{resource:08x}/{index}")
        updated[index] = image
        del replacements[kind, resource, index]
    if pending:
        raise ValueError(f"Missing source texture frames: {sorted(pending)}")
    if kind == "TEX":
        return entry[:24] + updated[0].tobytes()

    width, height, frame_count, color_count = struct.unpack_from("<4I", entry, 4)
    offset = 20 + color_count * 4
    palette = [entry[i:i + 4] for i in range(20, offset, 4)]
    indices = {color: i for i, color in enumerate(palette)}
    block_parts = []
    for index in range(frame_count):
        size, = struct.unpack_from("<I", entry, offset + 4)
        end = offset + 8 + size
        if index not in updated:
            block_parts.append(entry[offset:end])
        else:
            raw = updated[index].tobytes()
            original = lz4.block.decompress(entry[offset + 8:end], uncompressed_size=width * height)
            pixels = bytearray(original)
            for i, old in enumerate(original):
                color = raw[i * 4:i * 4 + 4]
                if color == palette[old] or color[3] == palette[old][3] == 0:
                    continue
                if color not in indices:
                    if len(palette) == 256:
                        raise ValueError(f"Palette capacity exceeded: ATEX/{resource:08x}/{index}")
                    indices[color] = len(palette)
                    palette.append(color)
                pixels[i] = indices[color]
            block = lz4.block.compress(bytes(pixels), store_size=False)
            block_parts.append(entry[offset:offset + 4] + struct.pack("<I", len(block)) + block)
        offset = end
    result = entry[:16] + struct.pack("<I", len(palette)) + b"".join(palette + block_parts)
    for index, image in frames(result):
        if index in updated and pixel_hash(image) != pixel_hash(updated[index]):
            raise ValueError(f"Patched palette frame mismatch: ATEX/{resource:08x}/{index}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=PROJECT / "Game")
    parser.add_argument("--translated", type=Path, required=True)
    parser.add_argument("--validation", type=Path)
    parser.add_argument("--font", type=Path, required=True)
    parser.add_argument("--image-manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = PROJECT / f"{PROJECT.name}_text.csv"
    exe_sha256 = sha256(args.game / "TLS.exe")
    build = SUPPORTED_BUILDS.get(exe_sha256)
    if build is None:
        raise ValueError("Expected Epic Build 691 or Steam Build 683")
    if args.validation:
        report = json.loads(args.validation.read_text(encoding="utf-8"))
        if (report.get("status") != "passed" or report.get("semantic_review") != "full"
                or report.get("polish") is not True
                or report.get("source_sha256") != sha256(source)
                or report.get("translation_sha256") != sha256(args.translated)):
            raise ValueError("Expected a formal validation report for the supplied text")
    resolver = project_resolutions(PROJECT, source, args.translated)
    replacements = defaultdict(dict)
    for _, locator, original, _ in game_texts(args.game):
        bundle = locator.split("#", 1)[0]
        replacements[bundle][locator] = resolver.resolve(locator, original)
    resolver.finish()
    required = {ord(char) for original, target in zip(resolver.sources, resolver.targets)
                if target != original for char in target
                if ord(char) >= 32 and not char.isspace()}
    with TTFont(args.font, lazy=True) as font:
        supported = set(font.getBestCmap())
    images = image_replacements(args.image_manifest)
    candidates = sorted(set(replacements) | set(images) |
                        {p.name for p in args.game.glob("*.base.bundle")})
    args.out.mkdir(parents=True)
    files = []
    for name in candidates:
        original = list(unpack(args.game / name))
        result = []
        for group, resource, entry in original:
            if group == b"EMAG" and entry[:4] == b"TXET" and name in replacements:
                entry = translated_table(name, resource, entry, replacements[name])
            if group == b" XFG" and entry[:4] == b"TNOF":
                glyph_count = FONT_HEADER.unpack_from(entry)[-2]
                present = set(struct.unpack_from(f"<{glyph_count}I", entry, FONT_HEADER.size))
                missing = required - present - supported
                if missing:
                    raise ValueError(f"Font does not cover {name}: {sorted(missing)}")
                entry = add_glyphs(entry, args.font, required)
            if group == b" XFG" and entry[:4] in (b" XET", b"XETA") and images.get(name):
                entry = rewrite_texture(entry, resource, images[name])
            result.append((group, resource, entry))
        if images.get(name):
            raise ValueError(f"Unmatched textures in {name}: {sorted(images[name])}")
        if original != result:
            output = args.out / name
            output.write_bytes(encode_bundle(result))
            if list(unpack(output)) != result:
                raise ValueError(f"Bundle validation failed: {name}")
            files.append({"name": name, "original_sha256": sha256(args.game / name),
                          "patched_sha256": sha256(output)})
    if args.validation:
        manifest = {"schema": 1, "build": build, "exe_sha256": exe_sha256,
                    "text_sha256": sha256(args.translated), "records": len(resolver.seen),
                    "image_manifest_sha256": sha256(args.image_manifest) if args.image_manifest else None,
                    "files": files}
        (args.out / "BUILD_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
    print(f"Verified {len(resolver.seen)} text records; staged {len(files)} bundles")


if __name__ == "__main__":
    main()
