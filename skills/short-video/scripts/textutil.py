"""Syllable counting for Russian and English text, including numbers and abbreviations."""
import re

RU_VOWELS = set("аеёиоуыэюя")
EN_VOWELS = set("aeiouy")

_RU_ONES = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять",
            "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
            "семнадцать", "восемнадцать", "девятнадцать"]
_RU_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_RU_HUND = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]
_EN_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
            "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_RU_DIGIT_SYL = [2, 2, 1, 1, 3, 1, 1, 1, 2, 2]  # ноль один два три четыре пять шесть семь восемь девять
_EN_DIGIT_SYL = [2, 1, 1, 1, 1, 1, 1, 2, 1, 1]  # zero one two three four five six seven eight nine

MAX_NUMBER_DIGITS = 12


def _ru_triplet(n):
    w = [_RU_HUND[n // 100]]
    r = n % 100
    if r < 20:
        w.append(_RU_ONES[r])
    else:
        w += [_RU_TENS[r // 10], _RU_ONES[r % 10]]
    return [x for x in w if x]


_RU_SCALES = ((10 ** 9, ("миллиард", "миллиарда", "миллиардов"), False),
              (10 ** 6, ("миллион", "миллиона", "миллионов"), False),
              (1000, ("тысяча", "тысячи", "тысяч"), True))


def _ru_form(n, forms):
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def ru_number_words(n):
    if n == 0:
        return ["ноль"]
    words = []
    for scale, forms, fem in _RU_SCALES:
        part = n // scale
        if part:
            w = _ru_triplet(part)
            if fem and w and w[-1] == "один":
                w[-1] = "одна"
            elif fem and w and w[-1] == "два":
                w[-1] = "две"
            words += w + [_ru_form(part, forms)]
            n -= part * scale
    return words + _ru_triplet(n)


def _en_triplet(n):
    w = []
    if n >= 100:
        w += [_EN_ONES[n // 100], "hundred"]
    r = n % 100
    if r < 20:
        w.append(_EN_ONES[r])
    else:
        w += [_EN_TENS[r // 10], _EN_ONES[r % 10]]
    return [x for x in w if x]


def en_number_words(n):
    if n == 0:
        return ["zero"]
    words = []
    for scale, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        part = n // scale
        if part:
            words += _en_triplet(part) + [name]
            n -= part * scale
    return words + _en_triplet(n)


def count_ru(word):
    return sum(1 for c in word.lower() if c in RU_VOWELS)


def count_en(word):
    w = word.lower()
    n = len(re.findall(r"[aeiouy]+", w))
    if len(w) > 3 and w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    if len(w) > 3 and w.endswith("es") and w[-3] not in "aeiouysxzhc" and n > 1:
        n -= 1
    if len(w) > 3 and w.endswith("ed") and w[-3] not in "td" and n > 1:
        n -= 1
    return max(n, 1)


def is_cyr(w):
    return bool(re.search(r"[а-яё]", w.lower()))


def spelled_syllables(word):
    """Letter-by-letter reading: one syllable per letter, 'W' is three."""
    return sum(3 if c in "wW" else 1 for c in word)


# words my vowel rules get wrong
EN_OVERRIDES = {"nvidia": 3, "openai": 4}
# Cyrillic all-caps words that are read as words, not letter by letter
CYR_CAPS_WORDS = {"ООН", "ВОЗ", "США", "ГАЗ", "ВАЗ", "ГУМ", "ЦУМ", "НАТО"}
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+")


def word_syllables(word, lang="ru"):
    """Syllables of one alphabetic token. Returns (count, kind)."""
    if not word:
        return 0, "empty"
    if is_cyr(word):
        if word.isupper() and len(word) >= 2 and word not in CYR_CAPS_WORDS and (len(word) <= 3 or count_ru(word) == 0):
            return len(word), "spelled"
        return max(count_ru(word), 1 if len(word) > 1 else 0), "word"
    word = word.replace("'", "").replace("’", "")
    low = word.lower()
    if low in EN_OVERRIDES:
        return EN_OVERRIDES[low], "word"
    if re.fullmatch(r"[A-Z]{2,5}s", word):
        return spelled_syllables(word[:-1]), "spelled"
    if not (word.islower() or word.isupper() or word.istitle()):
        parts = _CAMEL.findall(word)
        if len(parts) > 1:
            total, kinds = 0, set()
            for part in parts:
                n, k = word_syllables(part, lang)
                total += n
                kinds.add(k)
            return total, ("spelled" if kinds == {"spelled"} else "word")
    vowels = sum(c in EN_VOWELS for c in low)
    if word.isupper() and len(word) >= 2 and (len(word) <= 3 or vowels <= 1):
        return spelled_syllables(word), "spelled"
    if vowels == 0:
        return spelled_syllables(word), "spelled"
    return count_en(word), "word"


_ABBR_SPOKEN = {"т.е.": "то есть", "т.д.": "так далее", "т.п.": "тому подобное", "т.к.": "так как", "тыс.": "тысяч",
                "руб.": "рублей", "коп.": "копеек", "др.": "другое", "см.": "смотри", "напр.": "например",
                "e.g.": "for example", "i.e.": "that is", "etc.": "et cetera", "vs.": "versus",
                "mr.": "mister", "mrs.": "missus", "dr.": "doctor"}
_ABBR_ANY = re.compile(
    r"(?<!\w)(?:т\. ?[едпк]|тыс|руб|коп|др|см|напр|e\.g|i\.e|etc|vs|mrs|mr|dr)\.", re.I)


_CAP_AFTER = re.compile(r"\s+(?-i:[А-ЯЁA-Z])")


def _protect_abbreviations(text):
    """Hide the dots of known abbreviations; a final dot before a capital still ends a sentence."""
    def sub(m):
        body, last = m.group(0)[:-1], "."
        if not _CAP_AFTER.match(m.string, m.end()):
            last = _DOT_MARK
        return body.replace(".", _DOT_MARK) + last
    return _ABBR_ANY.sub(sub, text)


def expand_abbreviations(text):
    return _ABBR_ANY.sub(lambda m: _ABBR_SPOKEN.get(re.sub(r"\s", "", m.group(0).lower()), m.group(0)) + " ", text)


_TOKEN = re.compile(
    r"(\d{1,3}(?:[   ]\d{3}(?!\d))+(?:[.,]\d+)?|\d+(?:[.,]\d+)?) ?"
    r"(%|[kкмm]\b|тыс\b|млн\b|млрд\b)?"
    r"|([^\W\d_]+(?:['’][^\W\d_]+)*)|([$₽€%])", re.I)


def _digits_syl(digits, lang):
    table = _RU_DIGIT_SYL if lang == "ru" else _EN_DIGIT_SYL
    return sum(table[int(c)] for c in digits)


def _num_syll(raw, suffix, lang):
    """Syllables of a number spoken aloud, with an optional %/K/M suffix."""
    raw = re.sub(r"[   ]", "", raw)
    words_fn = ru_number_words if lang == "ru" else en_number_words
    cnt = count_ru if lang == "ru" else count_en
    m = re.fullmatch(r"(\d+)(?:[.,](\d+))?", raw)
    whole, frac = m.group(1), m.group(2)
    if len(whole) > MAX_NUMBER_DIGITS:
        tot = _digits_syl(whole, lang)
    else:
        tot = sum(cnt(w) for w in words_fn(int(whole)))
    if frac:
        if len(frac) > MAX_NUMBER_DIGITS:
            tot += (2 if lang == "ru" else 1) + _digits_syl(frac, lang)
        elif lang == "ru":
            tot += 2 + sum(cnt(w) for w in ru_number_words(int(frac)))
            tot += {1: 3, 2: 2, 3: 3}.get(len(frac), 4)
        else:
            tot += 1 + _digits_syl(frac, lang)
    if suffix:
        s = suffix.lower()
        if s == "%":
            tot += 3 if lang == "ru" else 2
        elif s in ("k", "к", "тыс"):
            tot += 2
        elif s in ("m", "м", "млн"):
            tot += 3 if lang == "ru" else 2
        elif s == "млрд":
            tot += 3
    return tot


def text_lang(text):
    """Language by the share of words: a few English terms do not make a Russian text English."""
    words = re.findall(r"[^\W\d_]+", text)
    cyr = sum(1 for w in words if is_cyr(w))
    return "ru" if cyr >= len(words) - cyr else "en"


def count_syllables(text, lang=None):
    """Return (syllables, words, details). Numbers count as one word."""
    lang = lang or text_lang(text)
    text = expand_abbreviations(text)
    syl = words = 0
    spelled = []
    for m in _TOKEN.finditer(text):
        num, suffix, word, sym = m.groups()
        if num is not None:
            syl += _num_syll(num, suffix, lang)
            words += 1
        elif word:
            n, kind = word_syllables(word, lang)
            syl += n
            words += 1
            if kind == "spelled":
                spelled.append(word)
        elif sym:
            syl += 3 if lang == "ru" else 2
            words += 1
    return syl, words, {"lang": lang, "spelled": spelled}


_SENT = re.compile(r"[^.!?…\n]+(?:[.!?…]+|\n|$)", re.S)
_DOT_MARK, _DEC_MARK = "\u0002", "\u0001"


def split_sentences(text):
    """Split into sentences. A decimal point and a known abbreviation are not a stop."""
    text = re.sub(r"(?<=\d)\.(?=\d)", _DEC_MARK, text)
    text = _protect_abbreviations(text)
    out = []
    for m in _SENT.finditer(text):
        s = m.group(0).replace(_DEC_MARK, ".").replace(_DOT_MARK, ".").strip()
        if re.search(r"\w", s):
            out.append(s)
    return out


def pause_kinds(sentence):
    """Count pause marks inside a sentence: comma-like, dash, terminal."""
    s = re.sub(r"(?<=\d)[.,](?=\d)", "", sentence)
    s = _protect_abbreviations(s)
    commas = len(re.findall(r"[,;:]", s))
    dashes = len(re.findall(r"\s[—–-]\s|—", s))
    m = re.search(r"([.!?…]+)\s*$", s)
    term = None
    if m:
        t = m.group(1)
        term = "…" if ("…" in t or t.startswith("..")) else t[-1]
    return commas, dashes, term
