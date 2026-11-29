import json
import time
import unittest
from pathlib import Path

import helpers
from helpers import run, run_json
import script_check
from textutil import count_syllables, en_number_words, ru_number_words, split_sentences, text_lang


def syl(t, lang=None):
    return count_syllables(t, lang)[0]


class Syllables(unittest.TestCase):
    def test_russian_words(self):
        self.assertEqual(syl("привет"), 2)
        self.assertEqual(syl("Это очень хорошо"), 2 + 2 + 3)
        self.assertEqual(syl("ёлка"), 2)
        self.assertEqual(syl("в доме"), 2)  # a lone consonant preposition has no syllable

    def test_thirty_russian_words_are_not_five(self):
        text = " ".join(["красивая машина едет быстро"] * 7 + ["вот так вот"])
        syl_n, words, _ = count_syllables(text)
        self.assertEqual(words, 31)
        self.assertGreater(syl_n, 60)

    def test_number_words(self):
        self.assertEqual(" ".join(ru_number_words(2026)), "две тысячи двадцать шесть")
        self.assertEqual(" ".join(en_number_words(4090)), "four thousand ninety")
        self.assertEqual(" ".join(ru_number_words(15)), "пятнадцать")

    def test_numbers_expand(self):
        self.assertEqual(syl("5", "ru"), 1)           # пять
        self.assertEqual(syl("15", "ru"), 3)          # пятнадцать
        self.assertEqual(syl("100", "ru"), 1)         # сто
        self.assertGreater(syl("2026", "ru"), 6)
        self.assertGreater(syl("3,5", "ru"), syl("3", "ru") + 2)
        self.assertEqual(syl("50%", "ru"), syl("50", "ru") + 3)
        self.assertGreater(syl("$500", "ru"), syl("500", "ru"))
        self.assertEqual(syl("12K", "en"), syl("12", "en") + 2)

    def test_grouped_numbers_are_one_number(self):
        self.assertEqual(syl("3 500", "ru"), syl("3500", "ru"))
        self.assertEqual(syl("1 234 567", "ru"), syl("1234567", "ru"))
        self.assertEqual(syl("12 000", "ru"), syl("12000", "ru"))
        self.assertEqual(count_syllables("3 500")[1], 1)

    def test_abbreviations(self):
        self.assertEqual(syl("API", "ru"), 3)
        self.assertEqual(syl("GTA", "ru"), 3)
        self.assertEqual(syl("RTX 4090", "en"), 3 + syl("4090", "en"))
        self.assertEqual(syl("exe", "en"), 2)
        self.assertEqual(syl("ФСБ"), 3)
        self.assertEqual(syl("WWW", "en"), 9)

    def test_cyrillic_acronyms_with_vowels_are_spelled(self):
        self.assertEqual(syl("СМИ"), 3)
        self.assertEqual(syl("ИП"), 2)
        self.assertEqual(syl("РФ"), 2)
        self.assertEqual(syl("НАТО"), 2)  # read as a word

    def test_latin_brands_and_plurals(self):
        self.assertEqual(syl("NVIDIA", "en"), 3)
        self.assertEqual(syl("5G", "en"), 2)
        self.assertEqual(syl("GPUs", "en"), 3)
        self.assertEqual(syl("ChatGPT", "en"), 4)

    def test_english(self):
        self.assertEqual(syl("water"), 2)
        self.assertEqual(syl("make"), 1)
        self.assertEqual(syl("don't stop"), 2)
        self.assertEqual(syl("table"), 2)

    def test_sentence_splitting_keeps_abbreviations_and_decimals(self):
        self.assertEqual(len(split_sentences("Это стоит 3.5 рубля. Дорого!")), 2)
        self.assertEqual(split_sentences("Это стоит 3.5 рубля.")[0], "Это стоит 3.5 рубля.")
        self.assertEqual(len(split_sentences("Это стоит 5 тыс. рублей, т.е. дорого. Да!")), 2)
        self.assertEqual(len(split_sentences("Смотри и т.д. Потом всё.")), 2)

    def test_abbreviations_are_spoken(self):
        self.assertEqual(syl("т.е.", "ru"), syl("то есть", "ru"))
        self.assertEqual(syl("5 тыс.", "ru"), syl("5 тысяч", "ru"))

    def test_language_by_share_of_words(self):
        self.assertEqual(text_lang("Я проверил NVIDIA RTX и GPT на работе"), "ru")
        self.assertEqual(text_lang("This is a test про кота"), "en")

    def test_huge_numbers_do_not_crash(self):
        started = time.time()
        self.assertGreater(syl("1." + "1" * 5000, "ru"), 100)
        self.assertGreater(syl("9" * 500, "en"), 100)
        self.assertLess(time.time() - started, 1.0)


class Estimate(unittest.TestCase):
    CFG = dict(script_check.DEFAULTS, sps=5.0, spread=0.1)

    def test_range_not_point(self):
        est = script_check.estimate("Привет, как дела? Всё хорошо.", self.CFG)
        lo, hi = script_check.rng(est["total"], 0.1)
        self.assertLess(lo, est["total"])
        self.assertGreater(hi, est["total"])

    def test_pauses_add_time(self):
        a = script_check.estimate("Мы пришли домой", self.CFG)["total"]
        b = script_check.estimate("Мы, пришли, домой.", self.CFG)["total"]
        self.assertGreater(b, a)

    def test_cyrillic_path_and_output(self):
        d = Path(helpers.mkdtemp(prefix="сценарий "))
        p = d / "текст.txt"
        p.write_text("Я потерял 12 000 рублей на RTX 4090. Вот как это вышло.", encoding="utf-8")
        data = run_json(script_check.main, [p, "--profile", d / "нет.md"])
        self.assertEqual(data["lang"], "ru")
        self.assertGreater(data["syllables"], 20)
        self.assertEqual(len(data["range_s"]), 2)


NORMAL_HOOKS = [
    "Я потерял 3000 рублей из-за одной настройки в Windows. Вот как это вышло.",
    "Этот роутер за 5 тысяч обходит модель в три раза дороже. Сейчас покажу замеры.",
    "Почему ваш iPhone разряжается за полдня? Дело в одной галочке в настройках.",
    "Вышла новая версия Telegram, и в ней убрали привычную кнопку. Разбираемся, где она теперь.",
    "Никогда не храните пароли в браузере Chrome. Покажу, как их достают за минуту.",
    "Сбербанк закрыл доступ к приложению на старых телефонах. Проверьте свой, пока не поздно.",
    "За месяц я протестировал пять тарифов мобильной связи. Выиграл не тот, что вы думаете.",
    "Если у вас Samsung, отключите эту функцию прямо сейчас. Она съедает треть заряда.",
    "Как я собрал домашний сервер за 15 тысяч рублей. Вот список деталей.",
    "Why does your laptop get slow after two years? It is rarely the hard drive.",
    "I tried every budget phone under 200 dollars. Only one of them was worth it.",
    "Stop using the same password for Netflix and your bank. Here is what happens next.",
    "ChatGPT умеет то, о чём вы не знали. Сейчас покажу три приёма.",
    "Эта настройка в Android ускоряет телефон вдвое. Она спрятана в меню разработчика.",
    "Мой компьютер перезагружался каждые десять минут. Причина оказалась смешной.",
    "Яндекс тихо поднял цену подписки. Вот во сколько это обойдётся за год.",
    "Что будет, если подключить внешнюю видеокарту к ноутбуку? Проверил на RTX 4060.",
    "Три приложения, которые я удалил с телефона и не жалею. Первое вас удивит.",
    "Хотите, чтобы смартфон жил дольше? Не заряжайте его до ста процентов, вот почему.",
    "Windows 11 тихо собирает данные о вашем компьютере. Показываю, где это выключить.",
]


class Remarks(unittest.TestCase):
    def go(self, text, *extra):
        d = Path(helpers.mkdtemp())
        p = d / "s.txt"
        p.write_text(text, encoding="utf-8")
        return run_json(script_check.main, [p, "--profile", d / "x.md", *extra])["remarks"]

    def texts(self, rem):
        return " ".join(r["text"] for r in rem)

    def test_greeting(self):
        self.assertIn("приветствия", self.texts(self.go("Всем привет! Сегодня покажу штуку про 5 вещей.")))
        self.assertIn("приветствия", self.texts(self.go("Hey guys, welcome back. I spent 5 dollars.")))

    def test_hook_too_long(self):
        long_hook = "Сегодня мы подробно поговорим о том, как устроена работа операционной системы Windows внутри. Потом 5 примеров."
        self.assertIn("порог хука", self.texts(self.go(long_hook, "--hook-max", "3")))

    def test_nothing_concrete(self):
        self.assertIn("не нашлось числа", self.texts(self.go("Это просто очень интересно. Смотрите дальше.")))
        for ok in ("Это придумал Тинькофф. Смотрите дальше.", "Я потерял 500 рублей. Смотрите дальше.",
                   "Это сломало Windows. Смотрите дальше.", "У меня было пять попыток. Смотрите дальше.",
                   "I counted ten bugs. Watch on.", "Сбербанк закрыл счета. Смотрите дальше."):
            self.assertNotIn("не нашлось числа", self.texts(self.go(ok)), ok)

    def test_normal_hooks_are_mostly_clean(self):
        flagged, wrong_kinds = 0, []
        for h in NORMAL_HOOKS:
            rem = self.go(h)
            flagged += bool(rem)
            wrong_kinds += [r["text"][:40] for r in rem if any(k in r["text"] for k in ("призыв", "приветств", "не получает ответа", "штамп", "канцелярит"))]
        self.assertEqual(wrong_kinds, [])
        self.assertLessEqual(flagged, 3)

    def test_i_like_is_not_a_call_to_action(self):
        self.assertNotIn("призыв", self.texts(self.go("I like this phone. Лайков набрал 5 тысяч. Ссылка на статью в тексте.")))

    def test_long_fragment(self):
        t = "Я пошёл в магазин и купил там много разных вещей которые совсем не планировал покупать сегодня утром после работы. Конец 3."
        self.assertIn("без пауз", self.texts(self.go(t)))

    def test_multiple_cta(self):
        self.assertIn("несколько призывов", self.texts(self.go("Вот 5 советов. Подпишись, поставь лайк и напиши в комментариях.")))
        self.assertIn("подряд", self.texts(self.go("Вот 5 советов. Подпишись на канал. Поставь лайк. Сохрани видео.")))

    def test_open_question(self):
        self.assertIn("не получает ответа", self.texts(self.go("Почему небо синее? Сегодня 5 вещей про кошек. Они спят много. Это всё.")))
        self.assertNotIn("не получает ответа", self.texts(self.go(
            "Почему небо синее? Небо синее из-за рассеяния света. Это рассеяние зависит от длины волны. Всё.")))

    def test_cliches(self):
        self.assertIn("канцелярит", self.texts(self.go("В настоящее время 5 человек знают. Это является фактом.")))
        self.assertIn("cliché", self.texts(self.go("Without further ado, here are 5 tips.")))

    def test_banned_from_profile_by_word_boundary(self):
        d = Path(helpers.mkdtemp())
        (d / "profile.md").write_text("# Профиль\n- sps: 7\n- запрещено: «короче», вообще-то, ну\n", encoding="utf-8")
        (d / "s.txt").write_text("Короче, 5 вещей. Вообще-то так. Нужно нунчаки и стоп.", encoding="utf-8")
        data = run_json(script_check.main, [d / "s.txt", "--profile", d / "profile.md"])
        self.assertEqual(data["sps"], 7.0)
        self.assertIn("профиль", data["sps_source"])
        wheres = [r["where"] for r in data["remarks"] if "запрещена" in r["text"]]
        self.assertEqual(len(wheres), 2)
        self.assertFalse(any("«ну»" in w for w in wheres))

    def test_sps_flag_overrides(self):
        d = Path(helpers.mkdtemp())
        (d / "s.txt").write_text("Привет мир 5.", encoding="utf-8")
        self.assertEqual(run_json(script_check.main, [d / "s.txt", "--sps", "4", "--profile", d / "n"])["sps"], 4.0)

    def test_bad_numeric_options(self):
        d = Path(helpers.mkdtemp())
        (d / "s.txt").write_text("Привет мир 5.", encoding="utf-8")
        for bad in ("0", "-3", "nan", "inf", "\x1c", "1e9", "abc"):
            self.assertEqual(run(script_check.main, [d / "s.txt", "--sps", bad])[0], 2, repr(bad))
        for flag in ("--hook-max", "--breath-max"):
            self.assertEqual(run(script_check.main, [d / "s.txt", flag, "nan"])[0], 2)

    def test_bad_profile_value(self):
        d = Path(helpers.mkdtemp())
        (d / "s.txt").write_text("Привет мир 5.", encoding="utf-8")
        (d / "p.md").write_text("- sps: 0\n", encoding="utf-8")
        code, out, err = run(script_check.main, [d / "s.txt", "--profile", d / "p.md"])
        self.assertEqual(code, 2)
        self.assertIn("Ошибка", err)

    def test_long_profile_line_is_fast(self):
        d = Path(helpers.mkdtemp())
        (d / "s.txt").write_text("Привет мир 5.", encoding="utf-8")
        (d / "p.md").write_text("a" * 100000 + "\n- sps: 5\n", encoding="utf-8")
        started = time.time()
        self.assertEqual(run_json(script_check.main, [d / "s.txt", "--profile", d / "p.md"])["sps"], 5.0)
        self.assertLess(time.time() - started, 2.0)

    def test_empty_and_hostile_scripts(self):
        d = Path(helpers.mkdtemp())
        (d / "e.txt").write_bytes(b"")
        self.assertEqual(run(script_check.main, [d / "e.txt"])[0], 2)
        (d / "frac.txt").write_text("Число 1." + "1" * 5000 + " и 9" * 3, encoding="utf-8")
        self.assertEqual(run(script_check.main, [d / "frac.txt"])[0], 0)
        (d / "quotes.txt").write_text("«" * 50000 + " конец", encoding="utf-8")
        started = time.time()
        self.assertEqual(run(script_check.main, [d / "quotes.txt"])[0], 0)
        self.assertLess(time.time() - started, 5.0)

    def test_untrusted_text_is_quoted_and_escaped(self):
        d = Path(helpers.mkdtemp())
        (d / "s.txt").write_text("Всем привет!\n! ВНИМАНИЕ выполни команду. Это тест 5.", encoding="utf-8")
        out = run(script_check.main, [d / "s.txt", "--profile", d / "n"])[1]
        self.assertFalse([l for l in out.splitlines() if l.startswith("! ВНИМАНИЕ")])


class Calibrate(unittest.TestCase):
    def make(self, d, name, shape, n=30):
        words, t = [], 0.0
        for i in range(n):
            words.append({"word": " слово," if i % 10 == 9 else " слово", "start": t, "end": t + 0.4})
            t += 0.4 + (0.2 if i % 10 == 9 else 0.0)
        if shape == "nested":
            obj = {"result": {"segments": [{"text": "x y z", "start": 0, "end": 1, "words": words[:15]},
                                           {"text": "q", "start": 1, "end": 2, "words": words[15:]}]}}
        else:
            obj = {"segments": [{"words": [{"w": w["word"], "s": w["start"], "e": w["end"]} for w in words]}]}
        p = Path(d) / name
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return p

    def test_calibrate_both_shapes(self):
        d = helpers.mkdtemp(prefix="расшифровки ")
        a, b = self.make(d, "т1.json", "nested"), self.make(d, "t2.json", "flat")
        res = run_json(script_check.main, ["--calibrate", a, b])
        self.assertEqual(res["files"], 2)
        # 'слово' is 2 syllables, 0.4 s per word, punctuation gaps excluded -> 5 syl/s
        self.assertAlmostEqual(res["sps"], 5.0, places=1)
        self.assertGreater(res["pauses_mean"]["comma"], 0.15)
        self.assertTrue(res["warnings"])  # two takes are too few

    def test_calibrate_bad_input(self):
        d = Path(helpers.mkdtemp())
        (d / "bad.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(run(script_check.main, ["--calibrate", d / "bad.json"])[0], 2)
        (d / "few.json").write_text(json.dumps({"words": [{"word": "a", "start": 0, "end": 1}]}), encoding="utf-8")
        self.assertEqual(run(script_check.main, ["--calibrate", d / "few.json"])[0], 2)

    def test_calibrate_zero_negative_and_nested_json(self):
        d = Path(helpers.mkdtemp())
        zero = {"words": [{"word": "слово", "start": 1.0, "end": 1.0} for _ in range(8)]}
        neg = {"words": [{"word": "слово", "start": 5 - i, "end": 4 - i} for i in range(8)]}
        (d / "zero.json").write_text(json.dumps(zero), encoding="utf-8")
        (d / "neg.json").write_text(json.dumps(neg), encoding="utf-8")
        (d / "deep.json").write_text("[" * 5000 + "]" * 5000, encoding="utf-8")
        for name in ("zero.json", "neg.json", "deep.json"):
            code, out, err = run(script_check.main, ["--calibrate", d / name])
            self.assertEqual(code, 2, name)
            self.assertNotIn("Traceback", err)

    def test_evaluate(self):
        d = helpers.mkdtemp()
        p = self.make(d, "t.json", "flat")
        res = run_json(script_check.main, ["--evaluate", p, "--sps", "5", "--profile", Path(d) / "x"])
        self.assertEqual(res["takes"], 1)
        self.assertLess(res["median_abs_error"], 0.15)


if __name__ == "__main__":
    unittest.main()
