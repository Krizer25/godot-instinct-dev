#!/usr/bin/env python3
"""
godot_proof_crop.py (v12) - Check that a visual-proof screenshot is a tight crop.

The rule: a visual fix is not verified until a crop of the fixed object, at
native resolution, has the object filling at least 60 percent of the frame. A
frame where the object covers a fifth of the image proves nothing, and that is
how a still-broken fix gets reported as verified.

Two ways to measure coverage, both zero-dependency:

  --bbox x,y,w,h   exact: the box the object occupies in the crop
  (default)        estimated: the subject is everything not connected to the
                   image border through the border colour, which is what a prop
                   shot on a flat backdrop or sky gives you

An estimate that cannot be trusted (a flat frame, or a subject the border
colour merges into) reports NOT ASSESSED rather than a number.

Usage:
    python3 godot_proof_crop.py shot.png
    python3 godot_proof_crop.py shot.png --bbox 420,180,980,700 --min-fill 0.60
"""

import argparse
import json
import sys
import zlib
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PNG_SIG = b"\x89PNG\r\n\x1a\n"


class PngError(Exception):
    pass


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png(path: Path) -> Tuple[int, int, bytearray, bool]:
    """Decode a non-interlaced 8-bit PNG to RGB bytes. Returns (w, h, rgb, has_alpha)."""
    data = path.read_bytes()
    if not data.startswith(PNG_SIG):
        raise PngError("not a PNG file")
    pos = len(PNG_SIG)
    width = height = 0
    depth = colour = interlace = 0
    palette: List[Tuple[int, int, int]] = []
    idat = bytearray()
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width = int.from_bytes(body[0:4], "big")
            height = int.from_bytes(body[4:8], "big")
            depth, colour, interlace = body[8], body[9], body[12]
        elif ctype == b"PLTE":
            palette = [tuple(body[i:i + 3]) for i in range(0, len(body) - 2, 3)]  # type: ignore[misc]
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"IEND":
            break
    if depth != 8:
        raise PngError(f"unsupported bit depth {depth}; only 8-bit PNGs are read")
    if interlace:
        raise PngError("interlaced PNGs are not read; re-save without interlacing")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if channels is None:
        raise PngError(f"unsupported colour type {colour}")

    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(width * height * 3)
    prev = bytearray(stride)
    offset = 0
    has_alpha = colour in (4, 6)

    for y in range(height):
        if offset >= len(raw):
            raise PngError("truncated image data")
        ftype = raw[offset]
        offset += 1
        line = bytearray(raw[offset:offset + stride])
        offset += stride
        if len(line) < stride:
            raise PngError("truncated scanline")
        if ftype == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                upleft = prev[i - channels] if i >= channels else 0
                line[i] = (line[i] + _paeth(left, prev[i], upleft)) & 0xFF
        elif ftype != 0:
            raise PngError(f"unknown filter type {ftype} on row {y}")

        row_out = y * width * 3
        if colour == 2:
            out[row_out:row_out + width * 3] = line
        elif colour == 6:
            for x in range(width):
                out[row_out + x * 3:row_out + x * 3 + 3] = line[x * 4:x * 4 + 3]
        elif colour == 0:
            for x in range(width):
                v = line[x]
                out[row_out + x * 3:row_out + x * 3 + 3] = bytes((v, v, v))
        elif colour == 4:
            for x in range(width):
                v = line[x * 2]
                out[row_out + x * 3:row_out + x * 3 + 3] = bytes((v, v, v))
        elif colour == 3:
            for x in range(width):
                idx = line[x]
                r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                out[row_out + x * 3:row_out + x * 3 + 3] = bytes((r, g, b))
        prev = line

    return width, height, out, has_alpha


def _border_colour(width: int, height: int, rgb: bytearray) -> Tuple[int, int, int]:
    """Median colour of the one-pixel border, per channel."""
    samples: List[Tuple[int, int, int]] = []
    for x in range(width):
        for y in (0, height - 1):
            i = (y * width + x) * 3
            samples.append((rgb[i], rgb[i + 1], rgb[i + 2]))
    for y in range(height):
        for x in (0, width - 1):
            i = (y * width + x) * 3
            samples.append((rgb[i], rgb[i + 1], rgb[i + 2]))
    channels = []
    for c in range(3):
        values = sorted(s[c] for s in samples)
        channels.append(values[len(values) // 2])
    return channels[0], channels[1], channels[2]


def _is_bg(rgb: bytearray, i: int, base: Tuple[int, int, int], tol: int) -> bool:
    return (abs(rgb[i] - base[0]) <= tol and abs(rgb[i + 1] - base[1]) <= tol
            and abs(rgb[i + 2] - base[2]) <= tol)


def measure_coverage(path: Path, bbox: Optional[Tuple[int, int, int, int]] = None,
                     min_fill: float = 0.60, tolerance: int = 10) -> Dict[str, object]:
    """Return the coverage report for one screenshot."""
    width, height, rgb, _has_alpha = read_png(path)
    total = width * height
    result: Dict[str, object] = {
        "path": str(path),
        "width": width,
        "height": height,
        "min_fill": min_fill,
    }

    if bbox is not None:
        bx, by, bw, bh = bbox
        if bw <= 0 or bh <= 0 or bx < 0 or by < 0 or bx + bw > width or by + bh > height:
            result.update({"method": "bbox", "ok": None, "coverage": None,
                           "note": f"bbox {bx},{by},{bw},{bh} does not fit a {width}x{height} image"})
            return result
        coverage = (bw * bh) / float(total)
        result.update({
            "method": "bbox",
            "subject_bbox": [bx, by, bw, bh],
            "coverage": coverage,
            "ok": coverage >= min_fill,
            "note": "object box given explicitly",
        })
        return result

    base = _border_colour(width, height, rgb)
    seen = bytearray(total)
    queue: deque = deque()
    for x in range(width):
        for y in (0, height - 1):
            idx = y * width + x
            if not seen[idx] and _is_bg(rgb, idx * 3, base, tolerance):
                seen[idx] = 1
                queue.append(idx)
    for y in range(height):
        for x in (0, width - 1):
            idx = y * width + x
            if not seen[idx] and _is_bg(rgb, idx * 3, base, tolerance):
                seen[idx] = 1
                queue.append(idx)

    while queue:
        idx = queue.popleft()
        y, x = divmod(idx, width)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if nx < 0 or ny < 0 or nx >= width or ny >= height:
                continue
            nidx = ny * width + nx
            if seen[nidx]:
                continue
            if _is_bg(rgb, nidx * 3, base, tolerance):
                seen[nidx] = 1
                queue.append(nidx)

    subject = total - sum(seen)
    if subject <= 0:
        result.update({"method": "border-flood", "ok": None, "coverage": 0.0, "subject_pixels": 0,
                       "border_colour": list(base),
                       "note": "no subject found: every pixel is within tolerance of the border colour, "
                               "so the crop cannot be measured. Pass --bbox with the object's box."})
        return result

    xs: List[int] = []
    ys: List[int] = []
    for idx in range(total):
        if not seen[idx]:
            y, x = divmod(idx, width)
            xs.append(x)
            ys.append(y)
    bx, by = min(xs), min(ys)
    bw, bh = max(xs) - bx + 1, max(ys) - by + 1
    coverage = subject / float(total)
    result.update({
        "method": "border-flood",
        "subject_bbox": [bx, by, bw, bh],
        "subject_pixels": subject,
        "coverage": coverage,
        "border_colour": list(base),
        "ok": coverage >= min_fill,
        "note": "subject estimated as the pixels not connected to the border colour",
    })
    if coverage > 0.985:
        result["note"] = ("the subject fills the frame, which is as tight as a crop gets; the estimate is "
                          "an upper bound because the backdrop may not be separable")
    return result


def format_line(report: Dict[str, object]) -> str:
    """One human line for a coverage report."""
    if report.get("ok") is None:
        return f"[NOT ASSESSED] Visual proof crop {report['path']}: {report.get('note', '')}"
    pct = 100.0 * float(report["coverage"])  # type: ignore[arg-type]
    floor = 100.0 * float(report["min_fill"])  # type: ignore[arg-type]
    box = report.get("subject_bbox")
    where = f" object box {box[0]},{box[1]},{box[2]},{box[3]}" if box else ""
    if report.get("ok"):
        return (f"[OK] Visual proof crop {report['path']} ({report['width']}x{report['height']}): "
                f"object covers {pct:.0f}% of the frame (floor {floor:.0f}%).{where}")
    return (f"[ERROR] Visual proof crop {report['path']} ({report['width']}x{report['height']}): "
            f"object covers only {pct:.0f}% of the frame, under the {floor:.0f}% floor.{where} "
            "Re-capture closer or crop to the object: a fix shown on a fifth of the frame proves nothing.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check that a visual-proof screenshot is a tight crop (v12).")
    parser.add_argument("screenshot", help="Path to the screenshot PNG")
    parser.add_argument("--bbox", help="Object box in pixels: x,y,w,h")
    parser.add_argument("--min-fill", type=float, default=0.60, help="Minimum object coverage (default 0.60)")
    parser.add_argument("--tolerance", type=int, default=10, help="Border-colour tolerance for the estimate (default 10)")
    parser.add_argument("--json", action="store_true", help="Emit the report as JSON")
    args = parser.parse_args()

    bbox = None
    if args.bbox:
        try:
            parts = [int(p) for p in args.bbox.split(",")]
            if len(parts) != 4:
                raise ValueError
            bbox = (parts[0], parts[1], parts[2], parts[3])
        except ValueError:
            print(f"[ERROR] --bbox must be x,y,w,h in pixels, got {args.bbox!r}", file=sys.stderr)
            return 2

    try:
        report = measure_coverage(Path(args.screenshot), bbox, args.min_fill, args.tolerance)
    except (OSError, PngError) as exc:
        print(f"[ERROR] {args.screenshot}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_line(report))
    if report.get("ok") is None:
        return 2
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
