#!/usr/bin/env python3
"""Подпись к ролику: длина, хэштеги, видимая часть по данным platforms.json."""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (DataError, PLATFORM_NAMES, clean, dump_json, fact_note, fnum, get_fact, guard,  # noqa: E402
                    load_platforms, norm_platform, num_value, read_text)

HASHTAG = re.compile(r"(?<![\w#])#[^\W_][\w]*", re.UNICODE)
URL = re.compile(r"https?://\S+|www\.\S+", re.I)
MENTION = re.compile(r"(?<![\w@])@[\w.]+")
# a second source that disagrees with the main value makes the limit a warning, not a rule
TWIN = {"hashtags_max": "hashtags_max_api", "caption_max_chars": "caption_max_chars_in_app"}


def text_length(text, plat):
    """TikTok counts UTF-16 code units (its API says so); a CRLF is one line break everywhere."""
    if plat == "tiktok":
        return len(text.encode("utf-16-le", errors="surrogatepass")) // 2
    return len(text)


def limit(data, plat, key, today):
    f = get_fact(data, plat, key)
    v = num_value(f)
    if f is None or v is None:
        why = "официально не указано"
        if f is not None and f.get("value") is not None:
            why += " (значение в данных не число, оно проигнорировано)"
        return {"value": None, "note": why, "firm": False}
    twin = get_fact(data, plat, TWIN.get(key, ""))
    tv = num_value(twin)
    conflict = tv is not None and tv != v
    note = fact_note(f, today) + (f"; {clean(f['note'], 200)}" if f.get("note") else "")
    if conflict:
        note += f"; источники расходятся: {fnum(tv)}"
    return {"value": v, "note": note, "firm": f.get("status") == "official" and not conflict,
            "conflict": conflict}


def analyse(text, plat, data, today):
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    n = text_length(text, plat)
    tags = [(m.group(0), m.start()) for m in HASHTAG.finditer(text)]
    rec = {"chars": n, "unit": "UTF-16" if plat == "tiktok" else "символы Unicode",
           "hashtags": [clean(t, 60) for t, _ in tags], "links": len(URL.findall(text)),
           "mentions": [clean(m, 40) for m in MENTION.findall(text)], "limits": {}, "findings": []}
    for key in ("caption_max_chars", "caption_visible_chars", "hashtags_max"):
        rec["limits"][key] = limit(data, plat, key, today)
    mx, vis, hmax = (rec["limits"][k] for k in ("caption_max_chars", "caption_visible_chars", "hashtags_max"))

    def finding(lim, msg):
        rec["findings"].append(("превышено: " if lim["firm"] else "предупреждение, лимит не подтверждён: ") + msg)

    if mx["value"] is not None and n > mx["value"]:
        finding(mx, f"длина {n} больше {fnum(mx['value'])}")
    if hmax["value"] is not None and len(tags) > hmax["value"]:
        extra = " (по справке YouTube при этом игнорируются все хэштеги)" if plat == "shorts" else ""
        finding(hmax, f"хэштегов {len(tags)} больше {fnum(hmax['value'])}{extra}")
    if vis["value"] is not None:
        v = int(vis["value"])
        rec["visible"] = clean(text[:v], 400)
        rec["cut"] = len(text) > v
        rec["hashtags_hidden"] = [clean(t, 60) for t, pos in tags if pos + len(t) > v]
        if rec["hashtags_hidden"]:
            rec["findings"].append("хэштеги за пределом видимой части: " + " ".join(rec["hashtags_hidden"]))
    if plat == "shorts":
        rec["limits"]["title_max_chars"] = limit(data, plat, "title_max_chars", today)
        first = text.splitlines()[0] if text else ""
        rec["first_line_chars"] = len(first)
        tm = rec["limits"]["title_max_chars"]
        if tm["value"] is not None and len(first) > tm["value"]:
            finding(tm, f"первая строка ({len(first)}) длиннее заголовка ({fnum(tm['value'])})")
    return rec


@guard
def main(argv=None):
    ap = argparse.ArgumentParser(description="Проверка подписи под ролик.")
    ap.add_argument("file")
    ap.add_argument("--platform", default="tiktok,reels,shorts")
    ap.add_argument("--data")
    ap.add_argument("--today")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    text, _ = read_text(a.file, 1024 * 1024)
    data = load_platforms(a.data)
    today = date.fromisoformat(a.today) if a.today else date.today()
    plats = []
    for p in a.platform.split(","):
        n = norm_platform(p)
        if not n or n == "common":
            raise DataError(f"неизвестная платформа «{clean(p, 30)}»")
        plats.append(n)
    out = {p: analyse(text, p, data, today) for p in plats}
    if a.json:
        print(dump_json(out))
        return 0
    for p, r in out.items():
        print(f"\n{PLATFORM_NAMES[p]}: {r['chars']} знаков ({r['unit']}), хэштегов {len(r['hashtags'])}: {' '.join(r['hashtags']) or '—'}")
        for k, lab in (("caption_max_chars", "максимум подписи"), ("caption_visible_chars", "видно до «ещё»"), ("hashtags_max", "максимум хэштегов")):
            L = r["limits"][k]
            print(f"  {lab}: {fnum(L['value']) if L['value'] is not None else '—'} ({L['note']})")
        if "title_max_chars" in r["limits"]:
            L = r["limits"]["title_max_chars"]
            print(f"  заголовок: {fnum(L['value']) if L['value'] is not None else '—'} ({L['note']}); первая строка {r['first_line_chars']} знаков")
        if "visible" in r:
            print("  видимая часть: «" + r["visible"] + "»" + (" …(дальше скрыто)" if r["cut"] else ""))
        for f in r["findings"]:
            print(f"  ! {f}")
        if r["links"]:
            print(f"  ссылок в тексте: {r['links']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
