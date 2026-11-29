#!/usr/bin/env python3
"""Разбор собственных роликов: доли, кратность к медиане, проверка связей с просмотрами."""
import argparse
import math
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (DataError, PLATFORM_NAMES, clean, dump_json, finite_float, fmt_p, fnum, guard,  # noqa: E402
                    holm, map_columns, median, median_without, norm_platform, parse_date, parse_number,
                    q, read_table, spearman_perm, utc_now)

ALIASES = {
    "platform": ["platform", "платформа", "соцсеть", "network"],
    "id": ["id", "video id", "videoid", "ид", "идентификатор", "url", "ссылка", "title", "название", "видео"],
    "published": ["published", "published at", "date", "posted", "дата", "публикация", "опубликовано",
                  "дата публикации", "publish date", "create time"],
    "duration": ["duration", "длительность", "длина", "length", "video duration", "duration s", "длительность с"],
    "views": ["views", "просмотры", "просмотров", "video views", "plays", "play count", "view count"],
    "likes": ["likes", "лайки", "лайков", "like"],
    "comments": ["comments", "комментарии", "комментариев", "comment"],
    "shares": ["shares", "репосты", "репостов", "поделились", "share"],
    "saves": ["saves", "сохранения", "сохранений", "bookmarks", "favorites", "save"],
    "follows": ["follows", "new followers", "подписки", "новые подписчики", "подписчики"],
    "avg_watch": ["avg watch", "average watch time", "avg watch time", "среднее время просмотра", "средний просмотр"],
    "full_watch_pct": ["full watch pct", "full", "watched full video", "full watch", "досмотрели",
                       "досмотрели до конца", "completion rate"],
    "hold_pct": ["hold pct", "hold", "retention", "retention rate", "удержание"],
    "hold_at_s": ["hold at s", "hold at", "hold sec", "точка удержания"],
    "nonfollower_pct": ["nonfollower pct", "nonfollowers", "non followers", "не подписчики", "неподписчики",
                        "нефолловеры"],
}
KINDS = {"duration": "duration", "likes": "count", "comments": "count", "shares": "count",
         "saves": "count", "follows": "count", "avg_watch": "duration", "full_watch_pct": "pct",
         "hold_pct": "pct", "hold_at_s": "duration", "nonfollower_pct": "pct"}
PCT_FIELDS = ("full_watch_pct", "hold_pct", "nonfollower_pct")

RATES = [  # key, numerator, denominator, label
    ("shares_per_view", "shares", "views", "репосты на просмотр"),
    ("saves_per_view", "saves", "views", "сохранения на просмотр"),
    ("likes_per_view", "likes", "views", "лайки на просмотр"),
    ("comments_per_view", "comments", "views", "комментарии на просмотр"),
    ("follows_per_view", "follows", "views", "подписки на просмотр"),
    ("watch_ratio", "avg_watch", "duration", "среднее время просмотра / длительность"),
]
DIRECT = [
    ("full_watch_pct", "досмотры до конца, %"),
    ("hold_pct", "удержание в ранней точке, %"),
    ("nonfollower_pct", "доля не-подписчиков, %"),
    ("duration", "длительность"),
    ("avg_watch", "среднее время просмотра (с)"),
]
LABELS = {k: lab for k, _, _, lab in RATES}
LABELS.update(dict(DIRECT))
DIAG_KEYS = [k for k, _, _, _ in RATES] + ["full_watch_pct", "hold_pct", "nonfollower_pct"]
MIN_N = 12
MAX_VIDEOS = 2000
OLD_DAYS = 365
V_SEEN, V_MAYBE, V_NO = "связь видна", "не подтверждена после поправки (сырое p<0,10)", "не видна"
MAX_PRINTED_WARNINGS = 30


def parse_rows(headers, body, overrides, default_platform, default_hold_at):
    cols, warns = map_columns(headers, ALIASES, overrides)
    skipped = []
    miss = [c for c in ("published", "views") if c not in cols]
    if miss:
        raise DataError("нет обязательных колонок: " + ", ".join(miss) + ". Заголовок файла: "
                        + ", ".join(clean(h, 40) for h in headers[:30]))
    if len(body) > MAX_VIDEOS:
        raise DataError(f"строк больше {MAX_VIDEOS}: для такого объёма перестановочные проверки не рассчитаны")
    videos, seen = [], {}
    for ln, row in enumerate(body, start=2):
        def cell(c):
            return row[cols[c]].strip() if c in cols and cols[c] < len(row) else ""
        dt, has_time = parse_date(cell("published"))
        views, w = parse_number(cell("views"), "count")
        if w:
            warns.append(f"строка {ln}: views: {w}")
        if dt is None:
            skipped.append(f"строка {ln}: непонятная или недопустимая дата {q(cell('published'), 40)}")
            continue
        if views is None:
            skipped.append(f"строка {ln}: нет просмотров")
            continue
        if views < 0:
            skipped.append(f"строка {ln}: отрицательные просмотры")
            continue
        v = {"line": ln, "published": dt, "has_time": has_time, "views": views}
        plat = norm_platform(cell("platform")) if cell("platform") else default_platform
        if plat is None or plat == "common":
            skipped.append(f"строка {ln}: неизвестная платформа {q(cell('platform'), 30)}")
            continue
        v["platform"] = plat
        v["id"] = clean(cell("id"), 60) or f"строка {ln}"
        for c, kind in KINDS.items():
            val = None
            if c in cols:
                val, w = parse_number(cell(c), kind)
                if w:
                    warns.append(f"строка {ln}: {c}: {w}")
                if val is not None and (val < 0 or (c == "duration" and val == 0)):
                    warns.append(f"строка {ln}: {c}: значение {fnum(val)} не может быть таким, поле пропущено")
                    val = None
            v[c] = val
        if v.get("hold_pct") is not None and v.get("hold_at_s") is None:
            v["hold_at_s"] = default_hold_at
        if cell("id"):
            key = (plat, cell("id"))
            if key in seen:
                warns.append(f"строка {ln}: повтор id {q(cell('id'), 40)} (строка {seen[key][0]}), взята последняя")
                videos[seen[key][1]] = None
            seen[key] = (ln, len(videos))
        videos.append(v)
    videos = [v for v in videos if v is not None]
    for f in PCT_FIELDS:
        vals = [v[f] for v in videos if v.get(f) is not None]
        if len(vals) >= 3 and max(vals) <= 1.0:
            warns.append(f"колонка {f}: все значения ≤ 1; считаются процентами как есть (0,5 = 0,5 %). Если это доли, умножьте на 100")
    return videos, warns, skipped


def ratio(a, b):
    if a is None or not b:
        return None
    return a / b


def loo_medians(vids, key):
    """Median of the other videos for each video; None when fewer than two others."""
    vals = sorted(v[key] for v in vids if v.get(key) is not None)
    out = []
    for v in vids:
        x = v.get(key)
        out.append(median_without(vals, x) if x is not None and len(vals) >= 3 else None)
    return out


def direction(r):
    return "выше" if r > 1 else "ниже" if r < 1 else "на уровне"


def analyse_platform(vids, n_perm, seed, as_of):
    for v in vids:
        for key, num, den, _ in RATES:
            v[key] = ratio(v.get(num), v.get(den)) if v.get(num) is not None else None
    res = {"n": len(vids), "videos": [], "correlations": [], "notes": []}
    res["median_views"] = median([v["views"] for v in vids])
    loo = {k: loo_medians(vids, k) for k in ["views"] + DIAG_KEYS}
    old = [v["id"] for v in vids if (as_of - v["published"]) > timedelta(days=OLD_DAYS)]
    if old:
        res["notes"].append(f"роликов старше {OLD_DAYS} дней: {len(old)} ({', '.join(q(i, 30) for i in old[:5])}"
                            + (", …" if len(old) > 5 else "") + "); это может быть закреплённый или давно набравший ролик, "
                            "он влияет на медиану")
    for i, v in enumerate(vids):
        m = loo["views"][i]
        r = ratio(v["views"], m)
        rec = {"id": v["id"], "published": v["published"].isoformat(sep=" ", timespec="minutes") if v["has_time"] else v["published"].date().isoformat(),
               "views": v["views"], "views_vs_median_others": r, "metrics": {}, "diagnosis": []}
        devs = []
        for k in DIAG_KEYS:
            if v.get(k) is None:
                continue
            mk = loo[k][i]
            rk = ratio(v[k], mk)
            rec["metrics"][k] = {"value": v[k], "median_others": mk, "ratio": rk}
            if rk is not None and rk > 0:
                devs.append((abs(math.log(rk)), k, rk))
        if r is not None:
            rec["diagnosis"].append(f"охват {direction(r)} медианы остальных (×{fnum(r)})")
        for _, k, rk in sorted(devs, reverse=True)[:3]:
            rec["diagnosis"].append(f"{LABELS[k]} {direction(rk)} медианы (×{fnum(rk)})")
        res["videos"].append(rec)
    res["medians"] = {k: median([v[k] for v in vids if v.get(k) is not None]) for k in DIAG_KEYS + ["duration"]
                      if any(v.get(k) is not None for v in vids)}

    if len(vids) < MIN_N:
        res["notes"].append(f"роликов {len(vids)} < {MIN_N}: корреляции не считаются, только описание (на малой выборке они ничего не доказывают)")
        return res
    hold_pts = {v["hold_at_s"] for v in vids if v.get("hold_pct") is not None and v.get("hold_at_s") is not None}
    no_pt = sum(1 for v in vids if v.get("hold_pct") is not None and v.get("hold_at_s") is None)
    hold_ok = len(hold_pts) <= 1
    if not hold_ok:
        res["notes"].append("удержание измерено в разных точках (" + ", ".join(fnum(p) for p in sorted(hold_pts)) + " с): метрика пропущена")
    elif no_pt and hold_pts:
        res["notes"].append(f"у {no_pt} роликов не указана точка удержания, принята общая ({fnum(next(iter(hold_pts)))} с)")
    elif no_pt:
        res["notes"].append("точка удержания (hold_at_s) нигде не указана: что именно измеряет hold_pct, неизвестно")
    if hold_pts and hold_ok:
        res["hold_at_s"] = next(iter(hold_pts))
    tests = []
    for key in [r[0] for r in RATES] + [d[0] for d in DIRECT]:
        if key == "hold_pct" and not hold_ok:
            continue
        pairs = [(v["views"], v[key]) for v in vids if v.get(key) is not None]
        if len(pairs) < MIN_N:
            if pairs:
                res["notes"].append(f"{LABELS[key]}: значений {len(pairs)} < {MIN_N}, не проверялась")
            continue
        xs, ys = [p[1] for p in pairs], [p[0] for p in pairs]
        rho, p = spearman_perm(xs, ys, n_perm, seed)
        if rho is None:
            res["notes"].append(f"{LABELS[key]}: все значения одинаковы, связь не проверить")
            continue
        tests.append({"metric": key, "label": LABELS[key], "n": len(pairs), "rho": rho, "p": p})
    adj = holm([t["p"] for t in tests])
    for t, a in zip(tests, adj):
        t["p_holm"] = a
        t["verdict"] = V_SEEN if a < 0.05 else V_MAYBE if t["p"] < 0.10 else V_NO
    res["correlations"] = sorted(tests, key=lambda t: t["p"])
    return res


def split_by_age(videos, as_of, as_of_has_time, min_age):
    """Keep videos old enough. A date without time may be anywhere in that day, so I assume the latest moment."""
    young, groups, future = [], {}, []
    for v in videos:
        latest = v["published"] if v["has_time"] else v["published"] + timedelta(days=1)
        if v["published"] > as_of:
            future.append(v["id"])
            young.append({"id": v["id"], "platform": v["platform"], "age_hours": None, "reason": "дата публикации позже среза"})
            continue
        age = (as_of - latest).total_seconds() / 3600
        if age < min_age:
            reason = ("время публикации не указано, ролик мог выйти позже" if not v["has_time"] else "просмотры ещё набираются")
            young.append({"id": v["id"], "platform": v["platform"], "age_hours": round(max(age, 0), 1), "reason": reason})
            continue
        groups.setdefault(v["platform"], []).append(v)
    return groups, young, future


@guard
def main(argv=None):
    ap = argparse.ArgumentParser(description="Разбор статистики своих роликов (TSV/CSV).")
    ap.add_argument("file")
    ap.add_argument("--as-of", help="срез: YYYY-MM-DD[ HH:MM[:SS]][Z|+03:00]; дата без времени = начало суток UTC; по умолчанию сейчас (UTC)")
    ap.add_argument("--min-age-hours", type=finite_float("--min-age-hours", 0, 24 * 3650), default=48, help="моложе — исключаются (48)")
    ap.add_argument("--platform", default=None, help="платформа для строк без колонки platform (tiktok|reels|shorts)")
    ap.add_argument("--map", action="append", default=[], metavar="поле=колонка",
                    help="явное соответствие, например hold_pct=hold3 (можно несколько раз)")
    ap.add_argument("--hold-at-s", type=finite_float("--hold-at-s", 0, 3600), default=None,
                    help="секунда, к которой относится hold_pct, если нет колонки hold_at_s")
    ap.add_argument("--perms", type=int, default=10000, help="число перестановок (5000..200000)")
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not 5000 <= a.perms <= 200000:
        ap.error("--perms от 5000 до 200000")
    overrides = {}
    for m in a.map:
        if "=" not in m:
            ap.error("--map ожидает поле=колонка")
        k, _, val = m.partition("=")
        if k.strip() not in ALIASES:
            ap.error("--map: неизвестное поле " + clean(k, 30))
        overrides[k.strip()] = val.strip()
    default_platform = norm_platform(a.platform) if a.platform else "unknown"
    if a.platform and default_platform in (None, "common"):
        ap.error("платформа: tiktok, reels или shorts")
    headers, body, info = read_table(a.file)
    videos, warns, skipped = parse_rows(headers, body, overrides, default_platform, a.hold_at_s)
    if a.as_of:
        as_of, as_of_t = parse_date(a.as_of)
        if as_of is None:
            raise DataError(f"непонятная --as-of {q(a.as_of, 40)}")
    else:
        as_of, as_of_t = utc_now(), True

    groups, young, future = split_by_age(videos, as_of, as_of_t, a.min_age_hours)
    if future:
        warns.append(f"роликов с датой позже среза: {len(future)} (исключены): " + ", ".join(q(i, 30) for i in future[:5]))
    if not groups:
        raise DataError("нет роликов для разбора (все пропущены или слишком свежие)")
    out = {"file": clean(a.file, 200), "encoding": info["encoding"],
           "as_of": as_of.isoformat(sep=" ", timespec="minutes") + " UTC",
           "as_of_date_only": not as_of_t, "min_age_hours": a.min_age_hours, "warnings": warns,
           "skipped_rows": skipped, "excluded_young": young, "platforms": {}}
    for plat, vids in groups.items():
        vids.sort(key=lambda v: v["published"])
        out["platforms"][plat] = analyse_platform(vids, a.perms, a.seed, as_of)
    if a.json:
        print(dump_json(out))
    else:
        print_report(out)
    return 0


def print_report(out):
    cut = out["as_of"] + (" (дата без времени: начало суток)" if out["as_of_date_only"] else "")
    print(f"Файл: {out['file']} (кодировка {out['encoding']}). Срез: {cut}.")
    print("Даты публикации без времени: время считается неизвестным, ролик исключается, если мог выйти менее "
          f"{fnum(out['min_age_hours'])} ч до среза; время без пояса считается UTC.")
    for w in out["warnings"][:MAX_PRINTED_WARNINGS]:
        print(f"! {w}")
    if len(out["warnings"]) > MAX_PRINTED_WARNINGS:
        print(f"! …и ещё предупреждений: {len(out['warnings']) - MAX_PRINTED_WARNINGS} (полный список в --json)")
    for s in out["skipped_rows"][:MAX_PRINTED_WARNINGS]:
        print(f"! пропущено: {s}")
    if out["excluded_young"]:
        print(f"Исключены (моложе {fnum(out['min_age_hours'])} ч или время неизвестно): "
              + ", ".join(f"{q(y['id'], 30)} ({y['reason']}" + (f", {fnum(y['age_hours'], 1)} ч)" if y["age_hours"] is not None else ")")
                          for y in out["excluded_young"][:30]))
    for plat, r in out["platforms"].items():
        print(f"\n=== {PLATFORM_NAMES.get(plat, plat)}: роликов {r['n']}, медиана просмотров {fnum(r['median_views'])} ===")
        print("(платформы считаются раздельно: просмотр определяется ими по-разному)")
        for n in r["notes"]:
            print(f"! {n}")
        print("\nКратность = просмотры / медиана остальных роликов (без самого ролика).")
        for v in r["videos"]:
            k = v["views_vs_median_others"]
            print(f"- {v['published']}  {q(v['id'], 60)}: {fnum(v['views'])} просм., ×{fnum(k) if k is not None else '—'}")
            if v["diagnosis"]:
                print("    " + "; ".join(v["diagnosis"]))
        if r["correlations"]:
            hp = f" (удержание измерено на {fnum(r['hold_at_s'])} с)" if r.get("hold_at_s") is not None else ""
            print(f"\nСвязь метрик с просмотрами (Спирмен, перестановочный p, поправка Холма на {len(r['correlations'])} метрик){hp}:")
            for t in r["correlations"]:
                print(f"  {t['label']:<44} n={t['n']:<3} ρ={fnum(t['rho'])}  p={fmt_p(t['p'])}  p(Холм)={fmt_p(t['p_holm'])}  → {t['verdict']}")
            print("Оговорки: связь не причина. Доли «на просмотр» зависят от самих просмотров (они в знаменателе). "
                  "Низкое удержание у ролика с широким охватом само по себе ничего не доказывает: это связь, не причина. "
                  "«Не видна» на малой выборке не значит «связи нет».")


if __name__ == "__main__":
    sys.exit(main())
