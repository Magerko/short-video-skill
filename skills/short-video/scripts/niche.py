#!/usr/bin/env python3
"""Разбор собранных чужих роликов: кратность к медиане аккаунта и форма хука."""
import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (DataError, clean, dump_json, fnum, guard, map_columns, median, parse_number, q,  # noqa: E402
                    read_table)

ALIASES = {
    "account": ["account", "аккаунт", "автор", "канал", "author", "channel", "username", "user"],
    "views": ["views", "просмотры", "просмотров", "plays", "view count"],
    "hook": ["hook", "хук", "первая фраза", "text", "caption", "описание", "title", "название"],
    "url": ["url", "ссылка", "link"],
    "published": ["published", "date", "дата", "опубликовано"],
    "duration": ["duration", "длительность", "length"],
    "median": ["median", "медиана", "account median", "медиана аккаунта"],
}
MIN_ACCOUNT_VIDEOS = 8
MIN_VIDEOS = 30
MIN_ACCOUNTS = 5
NO_FORM = "не распознано"

_PROHIBIT_RU = (r"(^|\W)(никогда|нельзя|перестань\w*|хватит|прекрати\w*|не\s+вздумай\w*|ни\s+в\s+коем"
                r"|не\s+(должны|должен|должна|стоит|следует|надо|нужно|делай\w*|покупай\w*|используй\w*|ставь\w*"
                r"|открывай\w*|нажимай\w*|храни\w*|пользуйся|пользуйтесь|ешь|пей|бери\w*))(\W|$)")
_PROHIBIT_EN = r"\b(don'?t|do\s+not|never|stop|quit|avoid|no\s+one\s+should)\b"
# a product name followed by a number ("iOS 18", "GTA 6") is not a figure
_PRODUCT_NUM = re.compile(r"\b[A-Za-z][\w+#-]*\s+v?\d[\d.]*")
_NUMBER = re.compile(r"\d|[$₽€%]|\b(тысяч\w*|миллион\w*|миллиард\w*|рубл\w+|долл\w+|евро|процент\w*|thousand|million|billion|dollars?|bucks|percent)\b", re.I)
_FIRST_PERSON = re.compile(r"(^|\W)(я|мы|мне|меня|мой|моя|мои|моё|у\s+меня|нас|наш\w*)(\W|$)|\b(i|i'?ve|i'?m|my|me|we|our)\b", re.I)
_NEWS = re.compile(r"\b(вышел\w*|вышла|вышло|выпустил\w*|анонсир\w*|представил\w*|объявил\w*|только\s+что|новост\w*|срочно|релиз\w*|обновлени\w*|"
                   r"breaking|just\s+(released|dropped|announced|launched)|announced|released|launch(es|ed)?|news|update[ds]?)\b", re.I)

# several forms may match one hook
FORMS = [
    ("вопрос", r"\?|^\W*(почему|зачем|что|кто|где|когда|сколько|какой|какая|какие|можно\s+ли|неужели|why|what|who|where|when|which|do\s+you|did\s+you|is\s+it|are\s+you|can\s+you)\b"),
    ("запрет/предостережение", _PROHIBIT_RU + "|" + _PROHIBIT_EN),
    ("«как …»", r"^\W*(как|how)\b"),
    ("сравнение/замена", r"\b(лучше|хуже|вместо|против|замен\w+|аналог\w*|сравн\w+|vs\.?|versus|better\s+than|worse\s+than|instead\s+of|replace\w*|alternative\w*)\b"),
    ("разоблачение", r"никто\s+не\s+(говорит|рассказывает|знает|покажет|скажет)|скрыва\w+|правда\s+о|вся\s+правда|разоблач\w+|обман\w*|развод\w*|секрет\w*|\b(nobody|no\s+one)\s+(tells|talks|knows|says)|truth\s+about|exposed?|hidden|secrets?|scam|lies?\b|they\s+don'?t\s+want"),
]
FORM_RE = [(n, re.compile(p, re.I)) for n, p in FORMS]


def hook_forms(hook):
    h = (hook or "").strip()
    forms = [n for n, rx in FORM_RE if rx.search(h)]
    if _NUMBER.search(_PRODUCT_NUM.sub(" ", h)):
        forms.append("число/деньги")
    personal = bool(_FIRST_PERSON.search(h))
    if personal:
        forms.append("личная потеря/опыт")
    if _NEWS.search(h) and not personal:
        forms.append("новость/событие")
    return forms


def analyse(videos, include_unreliable=False):
    by_acc = defaultdict(list)
    for v in videos:
        by_acc[v["account"]].append(v)
    accounts = {}
    for acc, vs in by_acc.items():
        given = [v["median"] for v in vs if v.get("median")]
        n = len(vs)
        if given:
            med, src, reliable = given[0], "колонка median", True
        else:
            med, src = median([v["views"] for v in vs]), "собранные ролики"
            reliable = n >= MIN_ACCOUNT_VIDEOS
        accounts[acc] = {"videos": n, "median": med, "median_source": src, "median_reliable": reliable}
        for v in vs:
            v["ratio"] = v["views"] / med if med else None
            v["forms"] = hook_forms(v["hook"])
    res = {"accounts": accounts, "videos": [], "notes": []}
    for v in videos:
        res["videos"].append({"account": v["account"], "views": v["views"], "ratio": v["ratio"], "hook": clean(v["hook"], 200),
                              "url": clean(v.get("url") or "", 200), "forms": v["forms"] or [NO_FORM],
                              "median_reliable": accounts[v["account"]]["median_reliable"]})
    unrec = sum(1 for v in videos if not v["forms"])
    res["unrecognised_share"] = unrec / len(videos)
    res["form_counts"] = dict(Counter(f for v in videos for f in (v["forms"] or [NO_FORM])))
    pool = [v for v in videos if v["ratio"] is not None and (include_unreliable or accounts[v["account"]]["median_reliable"])]
    res["compared"] = len(pool)
    res["excluded_unreliable"] = 0 if include_unreliable else sum(1 for v in videos if not accounts[v["account"]]["median_reliable"])
    k = len(pool) // 3
    if k >= 1:
        pool.sort(key=lambda v: v["ratio"])
        low, top = pool[:k], pool[-k:]

        def cnt(group):
            return dict(Counter(f for v in group for f in (v["forms"] or [NO_FORM])))
        res["top"] = {"n": len(top), "min_ratio": top[0]["ratio"], "forms": cnt(top)}
        res["bottom"] = {"n": len(low), "max_ratio": low[-1]["ratio"], "forms": cnt(low)}
    n_acc = len({v["account"] for v in pool})
    if len(pool) < MIN_VIDEOS or n_acc < MIN_ACCOUNTS:
        res["notes"].append(f"выборка мала: в сравнении {len(pool)} роликов из {n_acc} аккаунтов (нужно не меньше {MIN_VIDEOS} и {MIN_ACCOUNTS}). "
                            "Различия верхней и нижней трети нельзя считать закономерностью: это счётчики, по ним можно подобрать примеры для просмотра глазами")
    return res


def fmt_counts(d):
    return ", ".join(f"{k} {n}" for k, n in sorted(d.items(), key=lambda x: -x[1]))


@guard
def main(argv=None):
    ap = argparse.ArgumentParser(description="Разбор собранных роликов ниши (TSV/CSV).")
    ap.add_argument("file")
    ap.add_argument("--include-unreliable", action="store_true", help="включать аккаунты с ненадёжной медианой в сравнение третей")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    headers, body, info = read_table(a.file)
    cols, warns = map_columns(headers, ALIASES)
    miss = [c for c in ("account", "views", "hook") if c not in cols]
    if miss:
        raise DataError("нет обязательных колонок: " + ", ".join(miss) + ". Заголовок: " + ", ".join(clean(h, 40) for h in headers[:30]))
    videos, skipped = [], []
    for ln, row in enumerate(body, start=2):
        def cell(c):
            return row[cols[c]].strip() if c in cols and cols[c] < len(row) else ""
        views, w = parse_number(cell("views"), "count")
        if w:
            warns.append(f"строка {ln}: views: {w}")
        if views is None or views < 0 or not cell("account"):
            skipped.append(f"строка {ln}: нет аккаунта или просмотров (или они отрицательные)")
            continue
        med, w = parse_number(cell("median"), "count")
        if w:
            warns.append(f"строка {ln}: median: {w}")
        if med is not None and med <= 0:
            med = None
        videos.append({"account": clean(cell("account").lstrip("@"), 60), "views": views, "hook": cell("hook"), "url": cell("url"),
                       "published": cell("published"), "median": med})
    if not videos:
        raise DataError("нет пригодных строк")
    res = analyse(videos, a.include_unreliable)
    res["warnings"], res["skipped_rows"] = warns, skipped
    if a.json:
        print(dump_json(res))
        return 0
    for w in warns[:30]:
        print(f"! {w}")
    for s in skipped[:30]:
        print(f"! пропущено: {s}")
    print(f"Роликов {len(videos)}, аккаунтов {len(res['accounts'])}.\n\nАккаунты (кратность = просмотры / медиана аккаунта):")
    for acc, r in res["accounts"].items():
        flag = "" if r["median_reliable"] else f"  ! медиана ненадёжна: роликов {r['videos']} < {MIN_ACCOUNT_VIDEOS}"
        print(f"  {q(acc, 60)}: роликов {r['videos']}, медиана {fnum(r['median'])} ({r['median_source']}){flag}")
    print("\nРолики по кратности:")
    for v in sorted(res["videos"], key=lambda v: -(v["ratio"] or 0)):
        r = f"×{fnum(v['ratio'])}" if v["ratio"] is not None else "—"
        print(f"  {r:>8}  {q(v['account'], 40)}  {fnum(v['views'])}  [{', '.join(v['forms'])}]  {q(v['hook'], 70)}")
    print("\nФормы хука (метки пересекаются): " + fmt_counts(res["form_counts"]))
    print(f"Не распознано: {fnum(res['unrecognised_share'] * 100, 0)} % хуков: для них форма не определена, это не «без формы».")
    if "top" in res:
        print(f"\nВерхняя треть ({res['top']['n']} роликов, кратность от {fnum(res['top']['min_ratio'])}): {fmt_counts(res['top']['forms'])}")
        print(f"Нижняя треть ({res['bottom']['n']} роликов, кратность до {fnum(res['bottom']['max_ratio'])}): {fmt_counts(res['bottom']['forms'])}")
        if res["excluded_unreliable"]:
            print(f"(из сравнения исключены {res['excluded_unreliable']} роликов с ненадёжной медианой)")
    for n in res["notes"]:
        print(f"! {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
