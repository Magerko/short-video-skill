#!/usr/bin/env python3
"""Хронометраж сценария и замечания с причинами. Это не оценка, а список мест для проверки."""
import argparse
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (DATA_DIR, DataError, clean, dump_json, finite_float, fnum, guard, median, q, quantile,  # noqa: E402
                    read_text)
from textutil import count_syllables, pause_kinds, split_sentences, text_lang  # noqa: E402

# Defaults come from one author's cut Russian takes (see references/script.md); they are a
# starting point, not a norm. Use --calibrate on your own transcripts.
DEFAULTS = {
    "sps": 6.4,
    "pause_comma": 0.06,
    "pause_dash": 0.06,
    "pause_term": 0.13,
    "pause_ellipsis": 0.13,
    "spread": 0.15,
    "hook_max_s": 3.0,
    "breath_max_s": 4.7,
}
RANGES = {"sps": (0.5, 30), "pause_comma": (0, 5), "pause_dash": (0, 5), "pause_term": (0, 5), "pause_ellipsis": (0, 5),
          "spread": (0, 1), "hook_max_s": (0.1, 120), "breath_max_s": (0.5, 120)}
PROFILE_KEYS = {
    "sps": "sps", "темп": "sps", "pause_comma": "pause_comma", "pause_term": "pause_term",
    "hook_max_s": "hook_max_s", "хук_макс_с": "hook_max_s", "breath_max_s": "breath_max_s",
    "вдох_макс_с": "breath_max_s", "spread": "spread", "banned": "banned", "запрещено": "banned",
}
MAX_SCRIPT_BYTES = 2 * 1024 * 1024
MAX_PROFILE_BYTES = 200 * 1024
MAX_PROFILE_LINE = 400
MAX_REGEX_SPAN = 3000
PHRASE_GAP_CAP = 1.5  # longer gaps are hesitations, not punctuation pauses


def load_profile(path):
    """Read 'key: value' lines from the author's profile; free-form text is left for Claude."""
    prof = {}
    p = Path(path)
    if not p.is_file():
        return prof
    text, _ = read_text(p, MAX_PROFILE_BYTES)
    for line in text.splitlines():
        if len(line) > MAX_PROFILE_LINE:
            continue
        m = re.match(r"^[\s>*+-]*([\wа-яё]+)[^:\n]*:\s*(.+?)\s*$", line, re.I)
        if m and m.group(1).lower() in PROFILE_KEYS:
            key = PROFILE_KEYS[m.group(1).lower()]
            val = m.group(2)
            if key == "banned":
                prof[key] = [x.strip().strip("«»\"'") for x in re.split(r"[;,]", val) if x.strip()][:200]
            else:
                try:
                    num = float(val.replace(",", ".").split()[0])
                except (ValueError, IndexError):
                    continue
                lo, hi = RANGES[key]
                if not math.isfinite(num) or not lo <= num <= hi:
                    raise DataError(f"профиль: {key} вне допустимого диапазона [{lo}, {hi}]")
                prof[key] = num
    return prof


def load_json_data(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def estimate(text, cfg, lang=None):
    lang = lang or text_lang(text)
    t = 0.0
    sents = []
    for s in split_sentences(text):
        syl, words, _ = count_syllables(s, lang)
        commas, dashes, term = pause_kinds(s)
        inner = commas * cfg["pause_comma"] + dashes * cfg["pause_dash"]
        tp = {"…": cfg["pause_ellipsis"], None: 0.0}.get(term, cfg["pause_term"])
        dur = syl / cfg["sps"] + inner
        sents.append({"text": s, "syllables": syl, "words": words, "start": t, "end": t + dur, "pause_after": tp})
        t += dur + tp
    syl = sum(x["syllables"] for x in sents)
    return {"lang": lang, "syllables": syl, "words": sum(x["words"] for x in sents), "total": t, "sentences": sents}


def rng(t, spread):
    return t * (1 - spread), t * (1 + spread)


def mmss(t):
    return f"{int(t // 60)}:{t % 60:04.1f}".replace(".", ",")


NUMWORDS = re.compile(
    r"\b(ноль|нуль|один|одна|одно|одну|одного|два|две|двух|двое|три|трёх|трех|трое|четыре|четырёх|четырех|пять|пяти|шесть|шести|"
    r"семь|семи|восемь|восьми|девять|девяти|десять|десяти|одиннадцать|двенадцать|тринадцать|четырнадцать|пятнадцать|"
    r"шестнадцать|семнадцать|восемнадцать|девятнадцать|двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|"
    r"девяносто|сто|двести|триста|четыреста|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|тысяч\w*|миллион\w*|миллиард\w*|"
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen)\b", re.I)
# common sentence openers: a capital letter on them says nothing about a name
STARTERS = set(("всем привет здравствуйте друзья ребята hey hello hi welcome привет я мы ты вы он она оно они это этот эта эти тот вот как что кто почему зачем где когда сколько какой какая какие "
                "если но и а да нет вам вас тебе мне все всё вообще сегодня сейчас теперь вчера иногда часто никогда всегда "
                "представьте смотрите знаете послушайте стоп хватит нельзя можно нужно надо есть был была были будет "
                "мой моя мои наш ваш твой там тут здесь вся весь вечером утром ночью недавно только просто очень "
                "the this that these those how what why who when where if but and so just now today here there i we you he she it "
                "they my your our is are do does did can will stop never always imagine look watch").split())


def _common_opener(w):
    lw = w.lower()
    return lw in STARTERS or re.search(r"(ите|ьте|йте|ишь|ешь|ется|ются)$", lw) is not None


def has_concrete(sentence, include_first=False):
    sentence = sentence[:MAX_REGEX_SPAN]
    if re.search(r"\d", sentence) or NUMWORDS.search(sentence) or re.search(r"[«“\"][^»”\"]{1,200}[»”\"]", sentence):
        return True
    ru = text_lang(sentence) == "ru"
    for i, w in enumerate(re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", sentence)):
        if ru and re.search(r"[A-Za-z]", w):
            return True  # a Latin token inside Russian text is almost always a name or a term
        if len(w) < 2:
            continue
        if w.isupper() or re.search(r"[a-zа-яё][A-ZА-ЯЁ]", w):
            return True
        if w[0].isupper() and (i > 0 or (include_first and not _common_opener(w))):
            return True
    return False


def stems(text):
    return {w[:5] for w in re.findall(r"[^\W\d_]{4,}", text.lower())}


def remarks(text, est, cfg, profile):
    out = []
    sents = est["sentences"]
    if not sents:
        return [{"where": "весь текст", "text": "в тексте нет предложений"}]
    g = load_json_data("cliches.json")
    first = sents[0]
    hook_end = first["end"]

    def add(where, msg, t=None):
        out.append({"where": where, "time": None if t is None else round(t, 1), "text": msg})

    head = " ".join(s["text"] for s in sents[:2])[:MAX_REGEX_SPAN]
    if any(re.search(p, head, re.I) for p in g["greeting"]):
        add("хук", "начало с приветствия или «в этом видео» отодвигает суть. "
                   "Проверьте на своей статистике (audit.py), держатся ли у вас ролики с таким зачином.", 0)
    lo, hi = rng(hook_end, cfg["spread"])
    if lo > cfg["hook_max_s"]:
        add("хук", f"первое предложение займёт ≈{fnum(lo, 1)}–{fnum(hi, 1)} с, порог хука {fnum(cfg['hook_max_s'])} с "
                   "(даже нижняя граница диапазона выше порога; порог условный: задаётся в профиле или --hook-max, не данные платформы).", 0)
    if not has_concrete(first["text"], True):
        add("хук", "в первом предложении не нашлось числа, имени или названия. Проверьте, можно ли начать с факта "
                   "(слово с заглавной в начале предложения считается именем, если не похоже на обычный зачин).", 0)
    elif not any(has_concrete(s["text"], True) for s in sents):
        add("весь текст", "нигде нет числа, имени или названия.")
    for s in sents:
        for fr in re.split(r"[,;:—–]|\s-\s", s["text"]):
            sec = count_syllables(fr, est["lang"])[0] / cfg["sps"]
            if sec > cfg["breath_max_s"]:
                add(f"{mmss(s['start'])}", f"фрагмент без пауз ≈{fnum(sec, 1)} с (порог {fnum(cfg['breath_max_s'])} с): на одном вдохе трудно, "
                    f"поставьте паузу или разбейте: {q(fr.strip(), 70)}", s["start"])
    flags = []
    for s in sents:
        flags.append({c["key"] for c in g["cta"] if re.search(c["p"], s["text"][:MAX_REGEX_SPAN], re.I)})
    for i, k in enumerate(flags):
        if len(k) >= 2:
            add(mmss(sents[i]["start"]), f"в одном предложении несколько призывов ({', '.join(sorted(k))}): "
                "несколько просьб размывают главную; оставьте одну, если цель — одно действие.", sents[i]["start"])
    i = 0
    while i < len(flags):
        if flags[i]:
            j = i
            while j + 1 < len(flags) and flags[j + 1]:
                j += 1
            if j > i:
                add(mmss(sents[i]["start"]), f"{j - i + 1} предложения подряд с призывами к действию: оставьте один, главный.", sents[i]["start"])
            i = j + 1
        else:
            i += 1
    if first["text"].rstrip().endswith("?") and len(sents) >= 3:
        rest = " ".join(s["text"] for s in sents[1:])
        qs = stems(first["text"])
        if qs and not (qs & stems(rest)):
            add("хук", "вопрос из хука, похоже, не получает ответа: в остальном тексте нет общих с ним слов. "
                       "Если ответ есть, но другими словами, проигнорируйте.", 0)
    low = text.lower()
    seen = set()
    for c in g["cliches"]:
        m = re.search(c["p"], low, re.I)
        if m and m.group(0) not in seen:
            seen.add(m.group(0))
            add(q(m.group(0), 40), c["note"])
    for b in profile.get("banned", []):
        if re.search(r"(?<!\w)" + re.escape(b) + r"(?!\w)", low, re.I):
            add(q(b, 40), "эта формулировка запрещена в вашем профиле.")
    return out


# ---------------------------------------------------------------- calibration

def _walk_words(o, out):
    if isinstance(o, dict):
        if isinstance(o.get("words"), list):
            for w in o["words"]:
                _walk_words(w, out)
            return
        t = next((o[k] for k in ("word", "w", "text") if isinstance(o.get(k), str)), None)
        s = next((o[k] for k in ("start", "s") if isinstance(o.get(k), (int, float)) and not isinstance(o.get(k), bool)), None)
        e = next((o[k] for k in ("end", "e") if isinstance(o.get(k), (int, float)) and not isinstance(o.get(k), bool)), None)
        if t is not None and s is not None and e is not None and len(t.split()) <= 1:
            if math.isfinite(s) and math.isfinite(e) and 0 <= s <= e < 86400:
                out.append((t.strip(), float(s), float(e)))
            return
        for v in o.values():
            _walk_words(v, out)
    elif isinstance(o, list):
        for v in o:
            _walk_words(v, out)


def load_words(path):
    text, _ = read_text(path)
    out = []
    _walk_words(json.loads(text), out)
    out = [w for w in out if w[0]]
    out.sort(key=lambda w: w[1])
    return out


def _class(token):
    ch = token[-1:]
    if ch in ".!?":
        return "term"
    if ch == "…":
        return "ellipsis"
    if ch in ",;:":
        return "comma"
    if ch in "—–":
        return "dash"
    return None


def calibrate(paths, long_pause=0.6):
    files, skipped, warnings = [], [], []
    syl_tot = speech_tot = 0.0
    words_tot = 0
    gaps = {"comma": [], "dash": [], "term": [], "ellipsis": []}
    long_gaps, frags = [], []
    for p in paths:
        try:
            w = load_words(p)
        except (OSError, ValueError, DataError, RecursionError) as e:
            skipped.append(f"{clean(p, 80)}: {clean(e, 100)}")
            continue
        if len(w) < 5:
            skipped.append(f"{clean(p, 80)}: меньше 5 слов с временами")
            continue
        span = w[-1][2] - w[0][1]
        if span <= 0:
            skipped.append(f"{clean(p, 80)}: нулевая или отрицательная длительность")
            continue
        syl = sum(count_syllables(x[0])[0] for x in w)
        punct_gap = 0.0
        file_gaps, file_frags, file_long = [], [], []
        frag_start = w[0][1]
        for a, b in zip(w, w[1:]):
            g = max(0.0, b[1] - a[2])
            c = _class(a[0])
            if g > long_pause:
                file_long.append(g)
            if c and g <= PHRASE_GAP_CAP:
                file_gaps.append((c, g))
                punct_gap += g
            if c:
                file_frags.append(a[2] - frag_start)
                frag_start = b[1]
        file_frags.append(w[-1][2] - frag_start)
        speech = span - punct_gap
        if speech <= 0 or syl <= 0:
            skipped.append(f"{clean(p, 80)}: нет речи для подсчёта темпа")
            continue
        for c, g in file_gaps:
            gaps[c].append(g)
        long_gaps += file_long
        frags += file_frags
        syl_tot += syl
        speech_tot += speech
        words_tot += len(w)
        files.append({"file": clean(p, 200), "words": len(w), "syllables": syl, "span_s": round(span, 2), "sps": round(syl / speech, 2)})
    if not files:
        raise DataError("нет пригодных расшифровок: " + "; ".join(skipped[:5]))
    if len(files) < 5 or words_tot < 300:
        warnings.append(f"выборка мала: {len(files)} расшифровок, {words_tot} слов; темп может быть неточным "
                        "(для надёжной калибровки нужно хотя бы 5 дублей и 300 слов, лучше из разных роликов)")
    return {
        "files": len(files), "words": words_tot, "sps": round(syl_tot / speech_tot, 2),
        "sps_per_file_median": round(median([f["sps"] for f in files]), 2),
        "sps_per_file_p10_p90": [round(quantile([f["sps"] for f in files], .1), 2), round(quantile([f["sps"] for f in files], .9), 2)],
        "pauses_mean": {k: round(sum(v) / len(v), 3) for k, v in gaps.items() if v},
        "pauses_n": {k: len(v) for k, v in gaps.items()},
        "long_pauses_over_s": long_pause, "long_pauses_count": len(long_gaps),
        "long_pauses_mean": round(sum(long_gaps) / len(long_gaps), 2) if long_gaps else None,
        "fragment_between_marks_p50_p90_p95": [round(quantile(frags, q_), 2) for q_ in (.5, .9, .95)],
        "warnings": warnings, "skipped": skipped, "per_file": files,
    }


def evaluate(paths, cfg):
    errs, rows, skipped = [], [], []
    for p in paths:
        try:
            w = load_words(p)
        except (OSError, ValueError, DataError, RecursionError) as e:
            skipped.append(f"{clean(p, 80)}: {clean(e, 100)}")
            continue
        if len(w) < 5:
            skipped.append(f"{clean(p, 80)}: меньше 5 слов")
            continue
        actual = w[-1][2] - w[0][1]
        if actual <= 0:
            skipped.append(f"{clean(p, 80)}: нулевая длительность")
            continue
        est = estimate(" ".join(x[0] for x in w), cfg, "ru")
        e = (est["total"] - actual) / actual
        errs.append(e)
        rows.append({"file": clean(p, 200), "actual_s": round(actual, 2), "estimated_s": round(est["total"], 2), "error": round(e, 3)})
    if not errs:
        raise DataError("нет пригодных расшифровок")
    ae = [abs(x) for x in errs]
    return {"takes": len(errs), "median_abs_error": round(median(ae), 3), "p90_abs_error": round(quantile(ae, .9), 3),
            "mean_signed_error": round(sum(errs) / len(errs), 3), "skipped": skipped, "rows": rows}


@guard
def main(argv=None):
    ap = argparse.ArgumentParser(description="Хронометраж и замечания к тексту ролика.")
    ap.add_argument("file", nargs="?", help="текст сценария (UTF-8/cp1251)")
    ap.add_argument("--sps", type=finite_float("--sps", 0.5, 30), help="темп, слогов в секунду (иначе из профиля или по умолчанию)")
    ap.add_argument("--profile", default="profile.md", help="файл профиля автора (полный путь; если файла нет, пропускается)")
    ap.add_argument("--hook-max", type=finite_float("--hook-max", 0.1, 120), help="порог длины хука, с")
    ap.add_argument("--breath-max", type=finite_float("--breath-max", 0.5, 120), help="порог фрагмента без пауз, с")
    ap.add_argument("--lang", choices=["ru", "en"], help="язык (иначе по доле слов)")
    ap.add_argument("--calibrate", nargs="+", metavar="WHISPER_JSON", help="темп и паузы автора по расшифровкам с пословными временами")
    ap.add_argument("--evaluate", nargs="+", metavar="WHISPER_JSON", help="ошибка оценки длительности на расшифровках (темп из --sps/профиля)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    cfg = dict(DEFAULTS)
    src = "по умолчанию (по данным одного автора, см. references/script.md)"
    profile = load_profile(a.profile)
    if profile:
        for k in cfg:
            if k in profile:
                cfg[k] = profile[k]
        if "sps" in profile:
            src = f"профиль {clean(a.profile, 80)}"
    if a.sps:
        cfg["sps"], src = a.sps, "--sps"
    if a.hook_max:
        cfg["hook_max_s"] = a.hook_max
    if a.breath_max:
        cfg["breath_max_s"] = a.breath_max

    if a.calibrate:
        res = calibrate(a.calibrate)
        if a.json:
            print(dump_json(res))
            return 0
        print(f"Расшифровок: {res['files']}. Темп: {fnum(res['sps'])} слогов/с (по файлам: медиана {fnum(res['sps_per_file_median'])}, "
              f"10–90%: {fnum(res['sps_per_file_p10_p90'][0])}–{fnum(res['sps_per_file_p10_p90'][1])}).")
        for w in res["warnings"]:
            print(f"! {w}")
        print("Средние паузы после знаков, с: " + ", ".join(f"{k} {fnum(v, 3)} (n={res['pauses_n'][k]})" for k, v in res["pauses_mean"].items()))
        print(f"Пауз длиннее {fnum(res['long_pauses_over_s'])} с: {res['long_pauses_count']}, среднее {fnum(res['long_pauses_mean'])} с")
        r = res["fragment_between_marks_p50_p90_p95"]
        print(f"Фрагмент речи между знаками препинания, с: медиана {fnum(r[0])}, p90 {fnum(r[1])}, p95 {fnum(r[2])}")
        for s in res["skipped"][:20]:
            print(f"! пропущено: {s}")
        print("\nДля profile.md:\n  sps: " + fnum(res["sps"]).replace(",", ".").replace(" ", ""))
        return 0
    if a.evaluate:
        res = evaluate(a.evaluate, cfg)
        if a.json:
            print(dump_json(res))
        else:
            print(f"Дублей: {res['takes']}, темп {fnum(cfg['sps'])} слогов/с. Ошибка длительности: медиана {fnum(res['median_abs_error'] * 100, 1)} %, "
                  f"p90 {fnum(res['p90_abs_error'] * 100, 1)} %, смещение {fnum(res['mean_signed_error'] * 100, 1)} % (плюс = переоценка).")
        return 0
    if not a.file:
        ap.error("нужен файл сценария (или --calibrate / --evaluate)")
    text, _ = read_text(a.file, MAX_SCRIPT_BYTES)

    est = estimate(text, cfg, a.lang)
    rem = remarks(text, est, cfg, profile)
    lo, hi = rng(est["total"], cfg["spread"])
    notes = []
    if est["lang"] == "en" and src.startswith("по умолчанию"):
        notes.append("темп по умолчанию снят на русской речи; для английского задайте --sps или откалибруйте --calibrate")
    if est["syllables"] == 0:
        notes.append("в тексте нет произносимых слов")
    out = {"lang": est["lang"], "words": est["words"], "syllables": est["syllables"], "sps": cfg["sps"], "sps_source": src,
           "duration_s": round(est["total"], 1), "range_s": [round(lo, 1), round(hi, 1)], "spread": cfg["spread"],
           "sentences": [{k: (round(v, 2) if isinstance(v, float) else (clean(v, 300) if k == "text" else v)) for k, v in s.items()}
                         for s in est["sentences"]],
           "remarks": rem, "notes": notes}
    if a.json:
        print(dump_json(out))
        return 0
    print(f"Язык: {est['lang']}. Слов {est['words']}, слогов {est['syllables']}. Темп {fnum(cfg['sps'])} слогов/с — {src}.")
    print(f"Оценка длительности: {fnum(lo, 1)}–{fnum(hi, 1)} с (середина {fnum(est['total'], 1)} с; разброс ±{fnum(cfg['spread'] * 100, 0)} %, он взят из ошибки на отложенных дублях).")
    for n in notes:
        print(f"! {n}")
    print("\nПо предложениям:")
    for s in est["sentences"][:200]:
        print(f"  {mmss(s['start'])}  {q(s['text'], 90)}")
    print("\nЗамечания (это места для проверки, а не оценка):" if rem else "\nЗамечаний нет.")
    for r in rem:
        print(f"  [{r['where']}] {r['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
