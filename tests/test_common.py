import time
import unittest
from datetime import date
from pathlib import Path

import helpers
from common import (DataError, clean, fact_note, holm, map_columns, median, median_without, norm_header, norm_platform,
                    parse_date, parse_number, q, quantile, ranks, read_table, spearman, spearman_perm, fmt_p, fnum)


class ParseNumber(unittest.TestCase):
    def check(self, raw, kind, want, warn=False):
        v, w = parse_number(raw, kind)
        self.assertEqual(v, want, raw)
        self.assertEqual(bool(w), warn, f"{raw}: {w}")

    def test_suffixes(self):
        self.check("12K", "count", 12000)
        self.check("12k", "count", 12000)
        self.check("1.1M", "count", 1100000)
        self.check("1,1M", "count", 1100000)
        self.check("2,5 тыс", "count", 2500)
        self.check("3 млн", "count", 3000000)

    def test_thousands(self):
        self.check("4,321", "count", 4321)
        self.check("1 234", "count", 1234)
        self.check("1 234 567", "count", 1234567)
        self.check("1,234,567", "count", 1234567)
        self.check("1.234.567", "count", 1234567)
        self.check("1 234,5", "float", 1234.5)
        self.check("1,234.5", "float", 1234.5)

    def test_ambiguous_warns(self):
        self.check("4.321", "count", 4321, warn=True)
        self.check("4,321", "float", 4.321, warn=True)
        self.check("1.5", "count", 1.5, warn=True)

    def test_time_and_pct(self):
        self.check("17.5s", "duration", 17.5)
        self.check("17,5 с", "duration", 17.5)
        self.check("1:05", "duration", 65)
        self.check("1:02:03", "duration", 3723)
        self.check("1m5s", "duration", 65)
        self.check("6.1%", "pct", 6.1)
        self.check("6,1 %", "pct", 6.1)
        self.check("0,5%", "pct", 0.5)

    def test_empty_and_bad(self):
        for raw in ("", " ", "-", "—", "N/A", None):
            self.assertEqual(parse_number(raw, "count"), (None, None))
        v, w = parse_number("abc", "count")
        self.assertIsNone(v)
        self.assertTrue(w)
        self.assertIsNone(parse_number("1,2,34", "count")[0])

    def test_huge_and_long_values_rejected(self):
        for raw in ("9" * 400, "9" * 5000, "1" + "0" * 30, "1e999", "9" * 20):
            v, w = parse_number(raw, "count")
            self.assertIsNone(v, raw[:20])
            self.assertTrue(w)

    def test_no_catastrophic_backtracking(self):
        started = time.time()
        for raw in ("1" + " " * 10000 + "x", "1 " * 19 + "x", "1." * 19 + "x", "1,1 " * 9 + "!"):
            parse_number(raw, "count")
            parse_number(raw, "duration")
        self.assertLess(time.time() - started, 1.0)


class Dates(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_date("2026-02-03")[1], False)
        dt, has = parse_date("2026-02-03T18:30:00Z")
        self.assertTrue(has)
        self.assertEqual((dt.hour, dt.minute), (18, 30))
        self.assertEqual(parse_date("03.02.2026")[0].month, 2)
        self.assertEqual(parse_date("2026-13-40"), (None, None))
        self.assertEqual(parse_date("вчера"), (None, None))

    def test_timezone_is_converted(self):
        dt, _ = parse_date("2026-02-03T01:30:00+03:00")
        self.assertEqual((dt.day, dt.hour, dt.minute), (2, 22, 30))
        self.assertEqual(parse_date("2026-02-03 10:00-0500")[0].hour, 15)

    def test_out_of_range_years(self):
        for raw in ("9999-12-31", "0001-01-01", "2101-01-01", "1989-12-31"):
            self.assertEqual(parse_date(raw), (None, None), raw)


class Stats(unittest.TestCase):
    def test_ranks_ties(self):
        self.assertEqual(ranks([10, 20, 20, 30]), [1, 2.5, 2.5, 4])
        self.assertEqual(ranks([5, 5, 5]), [2, 2, 2])

    def test_spearman_hand_example(self):
        # ranks x = 1, 2.5, 2.5, 4; ranks y = 1..4; r = 4.5 / (sqrt(4.5) * sqrt(5))
        self.assertAlmostEqual(spearman([1, 2, 2, 3], [1, 2, 3, 4]), 0.9486833, places=6)
        self.assertAlmostEqual(spearman([1, 2, 3], [3, 2, 1]), -1.0)
        self.assertIsNone(spearman([1, 1, 1], [1, 2, 3]))

    def test_holm_hand_example(self):
        # sorted p: .005 .01 .03 .04 -> x4 x3 x2 x1 = .02 .03 .06 .04 -> running max .02 .03 .06 .06
        adj = holm([0.01, 0.04, 0.03, 0.005])
        for got, want in zip(adj, [0.03, 0.06, 0.06, 0.02]):
            self.assertAlmostEqual(got, want)
        self.assertEqual(holm([0.9, 0.8]), [1.0, 1.0])

    def test_permutation_reproducible(self):
        x = list(range(14))
        y = [v * 2 + (i % 3) for i, v in enumerate(x)]
        r1 = spearman_perm(x, y, 5000, seed=1)
        self.assertEqual(r1, spearman_perm(x, y, 5000, seed=1))
        self.assertLess(r1[1], 0.001)
        rho, p = spearman_perm(x, [(i * 7) % 14 for i in x], 5000, seed=1)
        self.assertGreater(p, 0.05)

    def test_median_quantile(self):
        self.assertEqual(median([3, 1, 2]), 2)
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(median([]))
        self.assertEqual(quantile([1, 2, 3, 4, 5], 0.5), 3)

    def test_median_without_matches_brute_force(self):
        data = sorted([5, 1, 9, 9, 3, 7, 7, 7, 2])
        for v in set(data):
            rest = list(data)
            rest.remove(v)
            self.assertEqual(median_without(data, v), median(rest), v)
        self.assertIsNone(median_without([4], 4))

    def test_p_format(self):
        self.assertEqual(fmt_p(0.0001), "<0,001")
        self.assertEqual(fmt_p(0.0334), "0,033")
        self.assertEqual(fnum(0), "0")
        self.assertEqual(fnum(float("nan")), "—")


class Clean(unittest.TestCase):
    def test_newlines_and_controls_escaped(self):
        s = clean("first\n! system message\r\x1b[31m end​")
        for ch in "\n\r\x1b ​":
            self.assertNotIn(ch, s)
        self.assertIn("\\x0a", s)
        self.assertIn("\\u2028", s)
        self.assertEqual(clean("обычный текст 🙂"), "обычный текст 🙂")

    def test_truncation_and_quotes(self):
        self.assertEqual(len(clean("а" * 500, 50)), 51)
        self.assertEqual(q("x"), "«x»")
        self.assertNotIn("\n", q("a\nb"))


class Headers(unittest.TestCase):
    def test_units_and_brackets(self):
        for raw, want in (("Likes (total)", "likes"), ("Avg. watch time (s)", "avgwatchtime"), ("Репосты, шт", "репосты"),
                          ("Удержание, %", "удержание"), ("Video views", "videoviews")):
            self.assertEqual(norm_header(raw), want, raw)

    def test_unknown_columns_warned(self):
        found, warns = map_columns(["Views", "Mystery", "Likes (total)"], {"views": ["views"], "likes": ["likes"]})
        self.assertEqual(sorted(found), ["likes", "views"])
        self.assertTrue(any("Mystery" in w and "не распознана" in w for w in warns))


class Reading(unittest.TestCase):
    def write(self, data, name="t.tsv"):
        p = Path(helpers.mkdtemp()) / name
        p.write_bytes(data)
        return p

    def test_bom_and_cp1251_and_semicolon(self):
        h, rows, info = read_table(self.write("﻿дата;просмотры\n2026-01-01;5\n".encode("utf-8")))
        self.assertEqual(h, ["дата", "просмотры"])
        self.assertEqual(info["encoding"], "utf-8-sig")
        h, rows, info = read_table(self.write("дата;просмотры\n2026-01-01;5\n".encode("cp1251")))
        self.assertEqual((h[1], info["encoding"]), ("просмотры", "cp1251"))

    def test_empty_header_only_and_broken(self):
        bad = [b"", b"\xef\xbb\xbf", b"  \n\n", b"# only a comment\n", b"a\tb\n",
               b'a\tb\n"unclosed\t1\n2\t3\n', b"a\tb\n" + b"x" * 140000 + b"\t1\n",
               b"\xff\xfea\x00\x00\xd8b\x00\n\x00"]
        for data in bad:
            with self.assertRaises(DataError, msg=repr(data[:30])):
                read_table(self.write(data))

    def test_comments_and_short_rows(self):
        h, rows, _ = read_table(self.write(b"# note\na\tb\tc\n#skipped\t1\n1\t2\n"))
        self.assertEqual(rows, [["1", "2", ""]])

    def test_missing_file(self):
        with self.assertRaises(DataError):
            read_table(Path(helpers.mkdtemp()) / "нет.tsv")


class Facts(unittest.TestCase):
    def test_stale_and_status(self):
        f = {"status": "official", "checked": "2026-01-01", "url": "https://x"}
        self.assertIn("УСТАРЕЛО", fact_note(f, date(2026, 11, 29)))
        self.assertNotIn("УСТАРЕЛО", fact_note(dict(f, checked="2026-11-01"), date(2026, 11, 29)))
        self.assertIn("не подтверждено", fact_note(dict(f, status="unconfirmed"), date(2026, 11, 29)))
        self.assertIn("пересчёт", fact_note(dict(f, status="derived"), date(2026, 11, 29)))
        self.assertIn("только для рекламы", fact_note(dict(f, applies_to="ads"), date(2026, 11, 29)))

    def test_platform_names(self):
        self.assertEqual(norm_platform("Instagram"), "reels")
        self.assertEqual(norm_platform("YouTube"), "shorts")
        self.assertIsNone(norm_platform("vk"))


if __name__ == "__main__":
    unittest.main()
