#!/usr/bin/env python3
"""Проверка прямоугольников на 1080x1920 по зонам интерфейса из data/platforms.json."""
import argparse
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (DataError, PLATFORM_NAMES, clean, dump_json, fact_note, finite_float, fnum, get_fact,  # noqa: E402
                    guard, load_platforms, norm_platform, num_value, q)

W, H = 1080, 1920
SIDES = ("top", "bottom", "left", "right")
EXTRA = ("right_lower", "right_lower_from_y")
SIDE_RU = {"top": "верхнюю", "bottom": "нижнюю", "left": "левую", "right": "правую", "right_lower": "правую нижнюю"}
MAX_COORD = 100000


def zones_for(data, platform, today):
    """Return ({side: px|None}, [notes]) for one platform."""
    zones, notes = {}, []
    for side in SIDES + EXTRA:
        f = get_fact(data, platform, f"safe_zone_{side}_px")
        v = num_value(f)
        zones[side] = v if v is not None and 0 <= v <= max(W, H) else None
        if f and zones[side] is not None:
            n = fact_note(f, today)
            if f.get("status") != "official" or f.get("applies_to") == "ads" or "УСТАРЕЛО" in n:
                n = ("для органики числа не публикуются; " if f.get("applies_to") == "ads" else "") + n
                if n not in notes:
                    notes.append(n)
    if all(zones[s] is None for s in SIDES):
        notes.append("зона для этой платформы в данных не заполнена: официально не указано, проверка невозможна")
    return zones, notes


def zone_rects(zones):
    r = {}
    if zones["top"]:
        r["top"] = (0, 0, W, zones["top"])
    if zones["bottom"]:
        r["bottom"] = (0, H - zones["bottom"], W, zones["bottom"])
    if zones["left"]:
        r["left"] = (0, 0, zones["left"], H)
    if zones["right"]:
        r["right"] = (W - zones["right"], 0, zones["right"], H)
    if zones.get("right_lower") and zones.get("right_lower_from_y") is not None:
        y0 = zones["right_lower_from_y"]
        r["right_lower"] = (W - zones["right_lower"], y0, zones["right_lower"], H - y0)
    return r


def overlap(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return max(0, x1 - x0) * max(0, y1 - y0), (x0, y0, x1, y1)


def check_box(box, zones):
    hits = []
    for side, rect in zone_rects(zones).items():
        area, _ = overlap(box, rect)
        if area:
            hits.append({"zone": side, "area_px": area, "share_of_box": area / (box[2] * box[3])})
    return hits


# ---------------------------------------------------------------- PNG

def _chunk(tag, data):
    c = struct.pack(">I", len(data)) + tag + data
    return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def write_png(path, rows, w, h):
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    png = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def draw_overlay(path, zones, boxes):
    """Semi-transparent zone fill plus opaque outlines of the checked boxes."""
    rows = [bytearray(W * 4) for _ in range(H)]

    def fill(rect, rgba):
        x, y, w, h = rect
        x0, x1 = max(0, int(x)), min(W, int(x + w))
        y0, y1 = max(0, int(y)), min(H, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        seg = bytes(rgba) * (x1 - x0)
        for yy in range(y0, y1):
            rows[yy][x0 * 4:x1 * 4] = seg

    for rect in zone_rects(zones).values():
        fill(rect, (255, 0, 60, 110))
    for (x, y, w, h) in boxes:
        t = 4
        col = (0, 200, 255, 255)
        fill((x, y, w, t), col)
        fill((x, y + h - t, w, t), col)
        fill((x, y, t, h), col)
        fill((x + w - t, y, t, h), col)
    write_png(path, rows, W, H)


# ---------------------------------------------------------------- files and ffmpeg

def find_ffmpeg():
    """Look in PATH only; a binary lying in the current folder is never used."""
    cwd = Path.cwd().resolve()
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry or entry == os.curdir:
            continue
        d = Path(entry)
        try:
            if d.resolve() == cwd:
                continue
            cand = d / name
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand.resolve())
        except OSError:
            continue
    raise DataError("ffmpeg не найден в PATH (папка запуска не проверяется): наложение на кадр недоступно, --overlay работает без него")


def run_ffmpeg(args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def probe(ff, video):
    r = run_ffmpeg([ff, "-nostdin", "-hide_banner", "-protocol_whitelist", "file", "-i", str(video)])
    dur = re.search(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", r.stderr)
    size = re.search(r"Video:.*?[ ,](\d{2,5})x(\d{2,5})", r.stderr)
    seconds = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else None
    return seconds, (int(size.group(1)), int(size.group(2))) if size else None


def temp_beside(target):
    fd, name = tempfile.mkstemp(dir=str(Path(target).parent), prefix=".svz-", suffix=".png")
    os.close(fd)
    return Path(name)


def check_target(path, force, forbidden):
    p = Path(path)
    if p.suffix.lower() != ".png":
        raise DataError(f"выходной файл должен иметь расширение .png: {q(path, 80)}")
    if not p.parent.is_dir():
        raise DataError(f"папки для результата нет: {q(p.parent, 80)}")
    real = os.path.realpath(p)
    if real in forbidden:
        raise DataError(f"результат {q(path, 80)} совпадает с входным файлом")
    if p.exists() and not force:
        raise DataError(f"файл уже существует: {q(path, 80)} (добавьте --force, чтобы заменить)")


def suffixed(path, plat, multi):
    p = Path(path)
    return p.with_name(f"{p.stem}_{plat}{p.suffix}") if multi else p


def parse_box(s):
    try:
        x, y, w, h = [float(v) for v in s.replace(";", ",").split(",")]
    except ValueError:
        raise DataError(f"--box ожидает x,y,w,h, получено {q(s, 60)}")
    if not all(math.isfinite(v) and abs(v) <= MAX_COORD for v in (x, y, w, h)):
        raise DataError("--box: числа должны быть конечными и не больше 100000 по модулю")
    if w <= 0 or h <= 0:
        raise DataError("--box: ширина и высота должны быть положительными")
    return x, y, w, h


def fix_argv(argv):
    """argparse takes '-50,10,..' for an option; glue such values to their flag."""
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("--box", "--label") and i + 1 < len(argv) and argv[i + 1].startswith("-"):
            out.append(f"{a}={argv[i + 1]}")
            i += 2
            continue
        out.append(a)
        i += 1
    return out


@guard
def main(argv=None):
    argv = fix_argv(list(sys.argv[1:] if argv is None else argv))
    ap = argparse.ArgumentParser(description="Зоны интерфейса платформ на кадре 1080x1920.")
    ap.add_argument("--platform", default="tiktok,reels,shorts", help="список через запятую; common — общая консервативная зона")
    ap.add_argument("--box", action="append", default=[], help="x,y,w,h в пикселях 1080x1920 (можно несколько раз; отрицательное: --box=-50,0,100,100)")
    ap.add_argument("--label", action="append", default=[], help="подпись к каждому --box, по порядку")
    ap.add_argument("--overlay", help="сохранить PNG-разметку 1080x1920 (при нескольких платформах — файл на каждую)")
    ap.add_argument("--frame", help="видео, из которого взять кадр")
    ap.add_argument("--at", type=finite_float("--at", 0, 1e6), default=0.0, help="секунда кадра для --frame")
    ap.add_argument("--out", help="куда сохранить кадр с разметкой, .png (для --frame)")
    ap.add_argument("--force", action="store_true", help="заменять существующие файлы")
    ap.add_argument("--data", help="путь к platforms.json")
    ap.add_argument("--today", help="дата для проверки устаревания (YYYY-MM-DD)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    data = load_platforms(a.data)
    today = date.fromisoformat(a.today) if a.today else date.today()
    plats = []
    for p in a.platform.split(","):
        n = norm_platform(p)
        if not n:
            raise DataError(f"неизвестная платформа {q(p, 30)} (tiktok, reels, shorts, common)")
        if n not in plats:
            plats.append(n)
    boxes = [parse_box(b) for b in a.box]
    multi = len(plats) > 1
    forbidden = set()
    video = None
    if a.frame:
        video = Path(a.frame)
        if not video.is_file():
            raise DataError(f"видео не найдено: {q(a.frame, 80)}")
        video = video.resolve()
        forbidden.add(os.path.realpath(video))
        if not a.out:
            raise DataError("для --frame нужен --out")
    targets = []
    if a.overlay:
        targets += [suffixed(a.overlay, p, multi) for p in plats]
    if a.frame:
        targets += [suffixed(a.out, p, multi) for p in plats]
    reals = [os.path.realpath(t) for t in targets]
    if len(set(reals)) != len(reals):
        raise DataError("--overlay и --out указывают на один и тот же файл")
    for t in targets:
        check_target(t, a.force, forbidden)
    ff, warnings = None, []
    if a.frame:
        ff = find_ffmpeg()
        seconds, size = probe(ff, video)
        if seconds is not None and a.at > seconds:
            raise DataError(f"--at {fnum(a.at)} с за концом ролика (длительность {fnum(seconds, 1)} с)")
        if size and size[0] > size[1]:
            warnings.append(f"видео горизонтальное ({size[0]}x{size[1]}): оно вписано в 1080x1920 с полями, зоны относятся к вертикальному кадру")

    result = {"canvas": [W, H], "platforms": {}, "warnings": warnings}
    written = []
    for plat in plats:
        zones, notes = zones_for(data, plat, today)
        rec = {"zones_px": zones, "notes": notes, "boxes": []}
        for i, b in enumerate(boxes):
            label = clean(a.label[i], 60) if i < len(a.label) else f"блок {i + 1}"
            outside = b[0] < 0 or b[1] < 0 or b[0] + b[2] > W or b[1] + b[3] > H
            rec["boxes"].append({"label": label, "box": list(b), "outside_canvas": outside, "hits": check_box(b, zones)})
        result["platforms"][plat] = rec
        if a.overlay:
            tmp = temp_beside(suffixed(a.overlay, plat, multi))
            try:
                draw_overlay(tmp, zones, boxes)
                os.replace(tmp, suffixed(a.overlay, plat, multi))
            finally:
                tmp.unlink(missing_ok=True)
            written.append(str(suffixed(a.overlay, plat, multi)))
        if a.frame:
            target = suffixed(a.out, plat, multi)
            with tempfile.TemporaryDirectory() as td:
                ov = Path(td) / "ov.png"
                draw_overlay(ov, zones, boxes)
                tmp = temp_beside(target)
                try:
                    graph = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2[b];"
                             "[b][1:v]overlay=0:0")
                    r = run_ffmpeg([ff, "-nostdin", "-y", "-loglevel", "error", "-ss", repr(float(a.at)),
                                    "-protocol_whitelist", "file", "-i", str(video),
                                    "-protocol_whitelist", "file", "-i", str(ov),
                                    "-filter_complex", graph, "-frames:v", "1", "-f", "image2", str(tmp)])
                    if r.returncode != 0:
                        raise DataError("ffmpeg не смог собрать кадр: " + clean((r.stderr.strip().splitlines() or ["без сообщения"])[-1], 200))
                    if tmp.stat().st_size == 0:
                        raise DataError(f"на {fnum(a.at)} с в ролике нет кадра (проверьте --at)")
                    os.replace(tmp, target)
                finally:
                    tmp.unlink(missing_ok=True)
            written.append(str(target))
    if a.json:
        print(dump_json(result))
        return 0
    for w in warnings:
        print(f"! {w}")
    for plat, rec in result["platforms"].items():
        shown = ", ".join(f"{s} {fnum(v)}" if v is not None else f"{s} не указано"
                          for s, v in rec["zones_px"].items() if s in SIDES or (s == "right_lower" and v is not None))
        print(f"\n{PLATFORM_NAMES[plat]}: зоны (px от края, холст {W}x{H}): {shown}")
        for n in rec["notes"]:
            print(f"  ! {n}")
        for b in rec["boxes"]:
            x, y, w, h = b["box"]
            tag = f"{q(b['label'], 60)} (x={x:g} y={y:g} w={w:g} h={h:g})"
            if b["outside_canvas"]:
                print(f"  {tag}: выходит за пределы кадра")
            if b["hits"]:
                for hit in b["hits"]:
                    print(f"  {tag}: перекрывает {SIDE_RU[hit['zone']]} зону, {fnum(hit['share_of_box'] * 100, 0)} % площади блока")
            elif all(rec["zones_px"][s] is None for s in SIDES):
                print(f"  {tag}: проверить нельзя, зона не заполнена")
            else:
                print(f"  {tag}: заданные зоны не перекрывает")
    if written:
        print("\nСохранено: " + ", ".join(clean(w, 200) for w in written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
