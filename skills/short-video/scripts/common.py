"""Shared helpers: stdio, safe text output, table reading, number parsing, statistics, facts."""
import codecs
import csv
import io
import json
import math
import random
import re
import sys
import unicodedata
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STALE_DAYS = 120
MAX_INPUT_BYTES = 20 * 1024 * 1024
MAX_TABLE_ROWS = 100000
MAX_NUM_CHARS = 40
MAX_COUNT = 1e12


class DataError(Exception):
    pass


def setup_stdio():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------- output safety

_ESCAPE_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Cs"}


def clean(s, maxlen=120):
    """Escape control/format/separator characters and cut the length.

    I run every piece of untrusted text through this before printing, so that a
    newline in a hook or a column name can never start a line of its own.
    """
    out, size = [], 0
    for ch in str(s):
        if unicodedata.category(ch) in _ESCAPE_CATEGORIES:
            o = ord(ch)
            piece = f"\\x{o:02x}" if o < 0x100 else (f"\\u{o:04x}" if o < 0x10000 else f"\\U{o:08x}")
        else:
            piece = ch
        if size + len(piece) > maxlen:
            out.append("…")
            break
        out.append(piece)
        size += len(piece)
    return "".join(out)


def q(s, maxlen=120):
    return "«" + clean(s, maxlen) + "»"


def fnum(x, nd=2):
    """Format a number the Russian way (decimal comma, trimmed zeros)."""
    if x is None:
        return "—"
    if isinstance(x, float) and not math.isfinite(x):
        return "—"
    if isinstance(x, int) or float(x).is_integer():
        return f"{int(x):,}".replace(",", " ")
    s = f"{x:,.{nd}f}".rstrip("0").rstrip(".")
    return s.replace(",", " ").replace(".", ",")


def fmt_p(p):
    return "<0,001" if p < 0.001 else fnum(p, 3)


def dump_json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str, allow_nan=False)


def guard(fn):
    """Turn any failure into 'Ошибка: …' and exit code 2, never a traceback."""
    def wrapper(argv=None):
        setup_stdio()
        try:
            return fn(argv)
        except SystemExit:
            raise
        except KeyboardInterrupt:
            raise
        except DataError as e:
            print(f"Ошибка: {clean(e, 300)}", file=sys.stderr)
        except (OSError, ValueError, ArithmeticError, RecursionError, MemoryError, UnicodeError, csv.Error) as e:
            print(f"Ошибка: {clean(type(e).__name__ + ': ' + str(e), 300)}", file=sys.stderr)
        except Exception as e:  # last resort so that users never see a traceback
            print(f"Ошибка: внутренняя ({clean(type(e).__name__)})", file=sys.stderr)
        return 2
    wrapper.__name__ = fn.__name__
    return wrapper


def finite_float(name, lo=None, hi=None):
    """argparse type factory: a finite float inside [lo, hi]."""
    import argparse

    def conv(raw):
        try:
            v = float(raw)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{name}: не число ({clean(raw, 30)})")
        if not math.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise argparse.ArgumentTypeError(f"{name}: значение вне допустимого диапазона [{lo}, {hi}]")
        return v
    return conv


# ---------------------------------------------------------------- reading

def read_text(path, max_bytes=MAX_INPUT_BYTES):
    p = Path(path)
    if not p.is_file():
        raise DataError(f"файл не найден: {clean(path)}")
    if p.stat().st_size > max_bytes:
        raise DataError(f"файл больше {max_bytes // (1024 * 1024) or 1} МБ, это слишком много для разбора")
    data = p.read_bytes()
    if not data.strip(b"\x00 \t\r\n\xef\xbb\xbf\xff\xfe"):
        raise DataError("файл пуст")
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            raise DataError("файл в UTF-16 повреждён")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace"), "cp1251"


def norm_header(h):
    h = (h or "").strip().lower().replace("ё", "е")
    h = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", h)
    h = h.split(",")[0]
    return re.sub(r"[\s_\-./:%№#]+", "", h)


def read_table(path):
    """Return (headers, rows, info). Rows whose first cell starts with '#' are comments."""
    text, enc = read_text(path)
    first = ""
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            first = line
            break
    if not first:
        raise DataError("в файле нет строк данных")
    delim = "\t" if "\t" in first else (";" if ";" in first else ",")
    rows = []
    try:
        for r in csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True):
            if not any(c.strip() for c in r) or r[0].lstrip().startswith("#"):
                continue
            rows.append(r)
            if len(rows) > MAX_TABLE_ROWS:
                raise DataError(f"больше {MAX_TABLE_ROWS} строк: слишком много для разбора")
    except csv.Error as e:
        raise DataError(f"файл разобрать не удалось (кавычки или слишком длинное поле): {clean(e, 100)}")
    if len(rows) < 2:
        raise DataError("в файле только заголовок, данных нет")
    headers = [h.strip() for h in rows[0]]
    width = len(headers)
    body = [(r + [""] * width)[:max(width, len(r))] for r in rows[1:]]
    return headers, body, {"encoding": enc, "delimiter": {"\t": "tab"}.get(delim, delim)}


def map_columns(headers, aliases, overrides=None):
    """canonical -> column index. overrides: canonical -> raw header name."""
    normed = [norm_header(h) for h in headers]
    found, warns = {}, []
    for canon, names in aliases.items():
        want = {norm_header(n) for n in names} | {norm_header(canon)}
        if overrides and canon in overrides:
            want = {norm_header(overrides[canon])}
        idx = [i for i, h in enumerate(normed) if h in want]
        if idx:
            found[canon] = idx[0]
            if len(idx) > 1:
                warns.append(f"колонка «{canon}» найдена несколько раз ({', '.join(q(headers[i], 40) for i in idx)}), взята первая")
    if overrides:
        for canon, raw in overrides.items():
            if canon not in found:
                warns.append(f"колонка {q(raw, 40)} для «{canon}» не найдена в заголовке")
    used = set(found.values())
    for i, h in enumerate(headers):
        if i not in used and h.strip():
            warns.append(f"колонка {q(h, 40)} не распознана и не используется")
    return found, warns


# ---------------------------------------------------------------- numbers

NULLS = {"", "-", "—", "–", "n/a", "na", "nan", "null", "none", "нет", "н/д"}
_MULT = {
    "k": 1e3, "к": 1e3, "тыс": 1e3, "тысяч": 1e3, "thousand": 1e3,
    "m": 1e6, "м": 1e6, "млн": 1e6, "mln": 1e6, "million": 1e6,
    "b": 1e9, "млрд": 1e9,
}
# Whitespace is collapsed to single spaces and the cell is length-limited before this
# runs, so the optional spaces cannot cause catastrophic backtracking.
_NUM_RE = re.compile(
    r"(?P<num>[-+]?\d(?:[\d., ]*\d)?) ?"
    r"(?P<mult>тысяч|тыс|thousand|million|mln|млн|млрд|[kкmмb])?\.? ?"
    r"(?P<unit>%|секунд\w*|сек|sec|s|с)?\.?",
    re.I,
)
_DUR_RE = re.compile(
    r"(?:(?P<h>\d{1,4}) ?(?:h|ч)[a-zа-я]*(?: |(?=\d)|$))?(?:(?P<m>\d{1,6}) ?(?:min|m|мин|м)[a-zа-я]*(?: |(?=\d)|$))?"
    r"(?:(?P<s>\d{1,9}(?:[.,]\d{1,6})?) ?(?:sec|s|сек|с)[a-zа-я]*)?",
    re.I,
)


def _core(num, kind, has_mult):
    """Parse digits with separators. Returns (value, warning)."""
    num = num.replace(" ", "")
    sign = -1 if num.startswith("-") else 1
    num = num.lstrip("+-")
    seps = [c for c in num if c in ",."]
    if not seps:
        return sign * int(num), None
    if "," in num and "." in num:
        dec = num[max(num.rfind(","), num.rfind("."))]
        thou = "." if dec == "," else ","
        intp, _, frac = num.rpartition(dec)
        if not re.fullmatch(r"\d{1,3}(?:%s\d{3})*" % re.escape(thou), intp) or not frac.isdigit():
            return None, f"не удалось разобрать число {q(num, 40)}"
        return sign * float(intp.replace(thou, "") + "." + frac), None
    sc = seps[0]
    if len(seps) > 1:
        parts = num.split(sc)
        if all(len(p) == 3 for p in parts[1:]) and 1 <= len(parts[0]) <= 3 and not has_mult:
            return sign * int("".join(parts)), None
        return None, f"не удалось разобрать число {q(num, 40)}"
    intp, frac = num.split(sc)
    if not intp or not frac:
        return None, f"не удалось разобрать число {q(num, 40)}"
    if has_mult:
        return sign * float(f"{intp}.{frac}"), None
    if len(frac) == 3 and len(intp) <= 3 and not intp.startswith("0"):
        if kind == "count":
            # a view count cannot be fractional, so a 3-digit tail is a thousands group
            warn = None if sc == "," else f"{q(num, 40)} понято как разделитель тысяч ({intp}{frac})"
            return sign * int(intp + frac), warn
        return sign * float(f"{intp}.{frac}"), f"{q(num, 40)} неоднозначно (тысячи или дробь), принято как {intp}.{frac}"
    if kind == "count":
        return sign * float(f"{intp}.{frac}"), f"дробное значение счётчика {q(num, 40)}"
    return sign * float(f"{intp}.{frac}"), None


def parse_number(raw, kind="count"):
    """kind: count | float | pct | duration. Returns (value|None, warning|None)."""
    if raw is None:
        return None, None
    s = re.sub(r"\s+", " ", str(raw).replace("−", "-")).strip()
    if s.lower() in NULLS:
        return None, None
    if len(s) > MAX_NUM_CHARS:
        return None, f"значение слишком длинное для числа ({len(s)} знаков)"
    if kind == "duration":
        if ":" in s:
            try:
                parts = [float(p.replace(",", ".")) for p in s.split(":")]
            except ValueError:
                return None, f"не удалось разобрать время {q(raw, 40)}"
            if len(parts) > 3 or any(p < 0 or not math.isfinite(p) for p in parts):
                return None, f"не удалось разобрать время {q(raw, 40)}"
            tot = 0.0
            for p in parts:
                tot = tot * 60 + p
            return (int(tot) if tot.is_integer() else tot), None
        m = _DUR_RE.fullmatch(s)
        if m and (m.group("h") or m.group("m")):
            tot = int(m.group("h") or 0) * 3600 + int(m.group("m") or 0) * 60
            tot += float((m.group("s") or "0").replace(",", "."))
            return tot, None
    m = _NUM_RE.fullmatch(s)
    if not m:
        return None, f"не удалось разобрать число {q(raw, 40)}"
    mult = m.group("mult")
    unit = m.group("unit")
    if mult and unit is None and kind == "duration" and mult.lower() in ("m", "м"):
        return None, f"не удалось разобрать время {q(raw, 40)}"
    val, warn = _core(m.group("num"), kind, bool(mult))
    if val is None:
        return None, warn
    if mult:
        val = val * _MULT[mult.lower()]
        val = int(round(val)) if abs(val - round(val)) < 1e-6 else val
    if not math.isfinite(val) or abs(val) > MAX_COUNT:
        return None, f"число вне допустимого диапазона {q(raw, 40)}"
    return val, warn


_DATE_RE = re.compile(
    r"(?P<y>\d{4})-(?P<mo>\d{1,2})-(?P<d>\d{1,2})"
    r"(?:[T ]+(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2}))?(?:\.\d{1,9})? ?(?P<tz>Z|[+-]\d{2}:?\d{2})?)?"
)
_DATE_RU_RE = re.compile(
    r"(?P<d>\d{1,2})\.(?P<mo>\d{1,2})\.(?P<y>\d{4})(?:[, ]+(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2}))?)?"
)


def parse_date(raw):
    """Return (naive UTC datetime, has_time) or (None, None).

    A time without a zone is taken as UTC; a zone, if given, is converted.
    Years outside 1990..2100 are rejected.
    """
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s or len(s) > 40:
        return None, None
    m = _DATE_RE.fullmatch(s) or _DATE_RU_RE.fullmatch(s)
    if not m:
        return None, None
    g = m.groupdict()
    try:
        if not 1990 <= int(g["y"]) <= 2100:
            return None, None
        dt = datetime(int(g["y"]), int(g["mo"]), int(g["d"]), int(g["h"] or 0), int(g["mi"] or 0), int(g["s"] or 0))
        tz = g.get("tz")
        if tz and tz != "Z":
            sign = 1 if tz[0] == "+" else -1
            digits = tz[1:].replace(":", "")
            dt -= sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
    except (ValueError, OverflowError):
        return None, None
    return dt, g["h"] is not None


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- stats

def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def median_without(sorted_xs, value):
    """Median of a sorted list with one occurrence of value removed (O(log n))."""
    n = len(sorted_xs)
    if n < 2:
        return None
    p = bisect_left(sorted_xs, value)
    if p >= n or sorted_xs[p] != value:
        return None

    def at(k):
        return sorted_xs[k if k < p else k + 1]
    m = n - 1
    return at(m // 2) if m % 2 else (at(m // 2 - 1) + at(m // 2)) / 2


def quantile(xs, q_):
    xs = sorted(xs)
    if not xs:
        return None
    pos = (len(xs) - 1) * q_
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def ranks(xs):
    """Average ranks (1-based); ties share the mean of their positions."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = r
        i = j + 1
    return out


def _pearson(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    if sa == 0 or sb == 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def spearman(x, y):
    return _pearson(ranks(x), ranks(y))


def spearman_perm(x, y, n_perm=10000, seed=20261129):
    """Spearman rho and a two-sided permutation p-value (fixed seed)."""
    rho = spearman(x, y)
    if rho is None:
        return None, None
    rx, ry = ranks(x), ranks(y)
    n = len(rx)
    mx = sum(rx) / n
    cx = [v - mx for v in rx]
    my = sum(ry) / n
    cy = [v - my for v in ry]
    den = math.sqrt(sum(v * v for v in cx)) * math.sqrt(sum(v * v for v in cy))
    rng = random.Random(seed)
    obs = abs(rho)
    hits = 0
    for _ in range(n_perm):
        rng.shuffle(cy)
        r = sum(a * b for a, b in zip(cx, cy)) / den
        if abs(r) >= obs - 1e-12:
            hits += 1
    return rho, (hits + 1) / (n_perm + 1)


def holm(pvals):
    """Holm step-down adjusted p-values, in the input order."""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [0.0] * m
    run = 0.0
    for k, i in enumerate(order):
        run = max(run, min(1.0, (m - k) * pvals[i]))
        adj[i] = run
    return adj


# ---------------------------------------------------------------- platform facts

def load_platforms(path=None):
    p = Path(path) if path else DATA_DIR / "platforms.json"
    try:
        data = json.loads(read_text(p, 2 * 1024 * 1024)[0])
    except json.JSONDecodeError as e:
        raise DataError(f"platforms.json не разобрать: {clean(e, 100)}")
    except RecursionError:
        raise DataError("platforms.json слишком вложен")
    if not isinstance(data, dict) or not isinstance(data.get("platforms"), dict):
        raise DataError("platforms.json: нет объекта platforms")
    groups = [data["platforms"]]
    if "derived" in data:
        if not isinstance(data["derived"], dict):
            raise DataError("platforms.json: derived должен быть объектом")
        groups.append(data["derived"])
    for grp in groups:
        for name, body in grp.items():
            if not isinstance(body, dict) or not isinstance(body.get("facts"), dict):
                raise DataError(f"platforms.json: у {clean(name, 30)} facts должен быть объектом")
            for k, f in body["facts"].items():
                if not isinstance(f, dict):
                    raise DataError(f"platforms.json: факт {clean(name, 30)}.{clean(k, 40)} должен быть объектом")
    return data


PLATFORM_ALIASES = {
    "tiktok": "tiktok", "tt": "tiktok", "тикток": "tiktok", "тик-ток": "tiktok",
    "reels": "reels", "instagram": "reels", "ig": "reels", "инстаграм": "reels", "рилс": "reels",
    "shorts": "shorts", "youtube": "shorts", "yt": "shorts", "ютуб": "shorts", "шортс": "shorts",
    "common": "common", "общая": "common",
}
PLATFORM_NAMES = {"tiktok": "TikTok", "reels": "Instagram Reels", "shorts": "YouTube Shorts",
                  "common": "Общая консервативная зона"}


def norm_platform(s):
    return PLATFORM_ALIASES.get(str(s).strip().lower())


def fact_note(fact, today=None):
    """Short provenance line for a fact: status, check date, staleness, URL."""
    today = today or date.today()
    bits = []
    if fact.get("applies_to") == "ads":
        bits.append("официально только для рекламы")
    st = fact.get("status")
    if st != "official":
        bits.append({"derived": "наш пересчёт/вывод из официальных данных",
                     "unconfirmed": "не подтверждено официально"}.get(st, f"статус {clean(st, 20)}"))
    chk = fact.get("checked")
    try:
        age = (today - date.fromisoformat(chk)).days
        bits.append(f"УСТАРЕЛО: проверено {chk}, {age} дн. назад" if age > STALE_DAYS else f"проверено {chk}")
    except (TypeError, ValueError):
        bits.append("дата проверки не указана")
    if fact.get("url"):
        bits.append(clean(fact["url"], 200))
    return "; ".join(bits)


def get_fact(data, platform, key):
    body = data.get("platforms", {}).get(platform) or data.get("derived", {}).get(platform) or {}
    f = body.get("facts", {}).get(key)
    return f if isinstance(f, dict) else None


def num_value(fact):
    """A fact's value if it is a finite real number, else None."""
    v = fact.get("value") if fact else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v
