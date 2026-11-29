import time
import unittest
from pathlib import Path

import helpers
from helpers import run, run_json
import audit

HEAD = "platform\tid\tpublished\tduration\tviews\tlikes\tshares\tavg_watch\thold_pct\thold_at_s\n"


def table(rows, head=HEAD, name="статистика.tsv"):
    d = Path(helpers.mkdtemp(prefix="папка "))
    p = d / name
    p.write_text(head + "\n".join("\t".join(map(str, r)) for r in rows) + "\n", encoding="utf-8")
    return p


def gen(n, platform="tiktok", views=None, start_day=1):
    rows = []
    for i in range(n):
        v = views[i] if views else 1000 + i * 137 % 900 + i * 50
        day = min(start_day + i, 28)
        rows.append([platform, f"v{i}", f"2026-03-{day:02d}", 30, v, v // 10 + i, v // 50 + (i * 7) % 5, f"{10 + i % 5}s", 60 + i % 7, 3])
    return rows


AS_OF = "2026-11-29"


class Audit(unittest.TestCase):
    def test_leave_one_out(self):
        d = run_json(audit.main, [table(gen(4, views=[100, 200, 300, 400])), "--as-of", AS_OF])
        vids = {v["id"]: v for v in d["platforms"]["tiktok"]["videos"]}
        self.assertAlmostEqual(vids["v0"]["views_vs_median_others"], 100 / 300)
        self.assertAlmostEqual(vids["v3"]["views_vs_median_others"], 400 / 200)
        self.assertEqual(d["platforms"]["tiktok"]["median_views"], 250)

    def test_leave_one_out_is_fast(self):
        vids = [{"views": (i * 7919) % 10007} for i in range(20000)]
        started = time.time()
        out = audit.loo_medians(vids, "views")
        self.assertLess(time.time() - started, 2.0)
        self.assertEqual(len(out), 20000)

    def test_small_n_no_correlations(self):
        pl = run_json(audit.main, [table(gen(11)), "--as-of", AS_OF])["platforms"]["tiktok"]
        self.assertEqual(pl["correlations"], [])
        self.assertTrue(any("< 12" in n for n in pl["notes"]))
        self.assertTrue(pl["videos"])

    def test_twelve_has_correlations_and_holm(self):
        cor = run_json(audit.main, [table(gen(12)), "--as-of", AS_OF])["platforms"]["tiktok"]["correlations"]
        self.assertTrue(cor)
        for c in cor:
            self.assertGreaterEqual(c["p_holm"], c["p"])
            self.assertIn(c["verdict"], (audit.V_SEEN, audit.V_MAYBE, audit.V_NO))
        self.assertNotIn("возможна, данных мало", audit.V_MAYBE)
        self.assertIn("не подтверждена после поправки", audit.V_MAYBE)

    def test_strong_link_detected(self):
        rows = gen(20, views=[1000 * (i + 1) for i in range(20)])
        for i, r in enumerate(rows):
            r[7] = f"{5 + i}s"
        path = table(rows)
        c = {x["metric"]: x for x in run_json(audit.main, [path, "--as-of", AS_OF])["platforms"]["tiktok"]["correlations"]}
        self.assertEqual(c["avg_watch"]["verdict"], audit.V_SEEN)
        self.assertIn("<0,001", run(audit.main, [path, "--as-of", AS_OF])[1])

    def test_platforms_separate_and_young_excluded(self):
        rows = gen(3, "tiktok") + gen(3, "reels") + [["tiktok", "fresh", "2026-11-28T20:00", 30, 9999, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", "2026-11-29 12:00"])
        self.assertEqual(set(d["platforms"]), {"tiktok", "reels"})
        self.assertEqual(d["platforms"]["tiktok"]["n"], 3)
        self.assertEqual([y["id"] for y in d["excluded_young"]], ["fresh"])

    def test_date_only_is_conservative(self):
        rows = gen(3) + [["tiktok", "edge", "2026-11-26", 30, 500, 1, 1, "5s", 60, 3],
                         ["tiktok", "close", "2026-11-27", 30, 500, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        self.assertEqual([y["id"] for y in d["excluded_young"]], ["close"])
        self.assertIn("время публикации не указано", d["excluded_young"][0]["reason"])

    def test_as_of_form_does_not_matter(self):
        rows = gen(3) + [["tiktok", "close", "2026-11-27", 30, 500, 1, 1, "5s", 60, 3]]
        p = table(rows)
        outs = [run_json(audit.main, [p, "--as-of", a]) for a in ("2026-11-29", "2026-11-29 00:00", "2026-11-29T00:00:00Z")]
        self.assertEqual({o["as_of"] for o in outs}, {"2026-11-29 00:00 UTC"})
        self.assertEqual(len({str(o["excluded_young"]) for o in outs}), 1)
        self.assertIn("Срез: 2026-11-29 00:00 UTC", run(audit.main, [p, "--as-of", "2026-11-29"])[1])

    def test_timezone_is_respected(self):
        rows = gen(3) + [["tiktok", "tz", "2026-11-28T01:00+10:00", 30, 500, 1, 1, "5s", 60, 3],
                         ["tiktok", "naive", "2026-11-28T01:00", 30, 500, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", "2026-11-29 16:00"])
        self.assertEqual([y["id"] for y in d["excluded_young"]], ["naive"])

    def test_future_dates_excluded_with_warning(self):
        rows = gen(3) + [["tiktok", "later", "2027-01-01", 30, 500, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        self.assertTrue(any("позже среза" in w for w in d["warnings"]))
        self.assertEqual(d["platforms"]["tiktok"]["n"], 3)

    def test_duplicate_ids_take_last(self):
        rows = gen(3) + [["tiktok", "v1", "2026-03-20", 30, 777, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        self.assertTrue(any("повтор id" in w for w in d["warnings"]))
        vids = [v for v in d["platforms"]["tiktok"]["videos"] if v["id"] == "v1"]
        self.assertEqual([v["views"] for v in vids], [777])

    def test_old_video_noted(self):
        rows = gen(3) + [["tiktok", "old", "2024-01-05", 30, 900, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        self.assertTrue(any("старше 365" in n for n in d["platforms"]["tiktok"]["notes"]))

    def test_text_numbers(self):
        rows = [["tiktok", "a", "2026-03-01", "1:05", "12K", "4,321", "1 234", "17.5s", "65%", 3],
                ["tiktok", "b", "2026-03-02", "30", "1,1M", "100", "10", "10s", "70%", 3],
                ["tiktok", "c", "2026-03-03", "30", "4.321", "100", "10", "10s", "", ""]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        v = {x["id"]: x for x in d["platforms"]["tiktok"]["videos"]}
        self.assertEqual((v["a"]["views"], v["b"]["views"], v["c"]["views"]), (12000, 1100000, 4321))
        self.assertTrue(any("4.321" in w for w in d["warnings"]))

    def test_aliases_units_and_unknown_columns(self):
        p = table([["03.02.2026", "5K", 10, "5s", "x"], ["04.02.2026", "6K", 12, "6s", "y"], ["05.02.2026", "7K", 12, "6s", "z"]],
                  head="Дата публикации\tПросмотры\thold3\tAverage watch time (s)\tЗаметки\n")
        d = run_json(audit.main, [p, "--as-of", AS_OF, "--platform", "tiktok", "--map", "hold_pct=hold3", "--hold-at-s", "3"])
        self.assertEqual(d["platforms"]["tiktok"]["n"], 3)
        self.assertIn("hold_pct", d["platforms"]["tiktok"]["videos"][0]["metrics"])
        self.assertTrue(any("Заметки" in w and "не распознана" in w for w in d["warnings"]))

    def test_unit_headers_recognised(self):
        p = table([["2026-03-01", "100", "10"], ["2026-03-02", "200", "20"], ["2026-03-03", "300", "30"]],
                  head="published\tviews\tLikes (total)\n")
        d = run_json(audit.main, [p, "--as-of", AS_OF, "--platform", "tiktok"])
        self.assertFalse(any("Likes" in w for w in d["warnings"]))

    def test_bad_files_exit_2_without_traceback(self):
        d = Path(helpers.mkdtemp())
        cases = {"empty.tsv": b"", "bom_empty.tsv": b"\xef\xbb\xbf", "hdr.tsv": b"published\tviews\n", "nocol.tsv": b"a\tb\n1\t2\n",
                 "quote.tsv": b'published\tviews\n"2026-03-01\t5\n', "utf16.tsv": b"\xff\xfep\x00\x00\xd8\n\x00",
                 "bigfield.tsv": b"published\tviews\n2026-03-01\t" + b"9" * 140000 + b"\n"}
        for name, data in cases.items():
            (d / name).write_bytes(data)
            code, out, err = run(audit.main, [d / name, "--as-of", AS_OF])
            self.assertEqual(code, 2, name)
            self.assertIn("Ошибка", err, name)
            self.assertNotIn("Traceback", err, name)
        self.assertEqual(run(audit.main, [d / "missing.tsv"])[0], 2)

    def test_hostile_values_skip_rows(self):
        rows = gen(3) + [["tiktok", "huge", "2026-03-05", 30, "9" * 400, 1, 1, "5s", 60, 3],
                         ["tiktok", "huge2", "2026-03-06", 30, "9" * 5000, 1, 1, "5s", 60, 3],
                         ["tiktok", "neg", "2026-03-07", 30, -5, 1, 1, "5s", 60, 3],
                         ["tiktok", "far", "9999-12-31", 30, 5, 1, 1, "5s", 60, 3],
                         ["tiktok", "zero", "2026-03-08", 30, 0, 1, 1, "5s", 60, 3]]
        d = run_json(audit.main, [table(rows), "--as-of", AS_OF])
        ids = {v["id"] for v in d["platforms"]["tiktok"]["videos"]}
        self.assertEqual(ids, {"v0", "v1", "v2", "zero"})
        self.assertEqual(len(d["skipped_rows"]), 4)
        zero = next(v for v in d["platforms"]["tiktok"]["videos"] if v["id"] == "zero")
        self.assertEqual(zero["views_vs_median_others"], 0)
        self.assertIn("×0", run(audit.main, [table(rows), "--as-of", AS_OF])[1])

    def test_negative_and_nan_options(self):
        p = table(gen(3))
        for args in (["--min-age-hours", "nan"], ["--min-age-hours", "-1"], ["--as-of", "nan"], ["--hold-at-s", "inf"],
                     ["--perms", "100"], ["--perms", "9999999"]):
            self.assertEqual(run(audit.main, [p, *args])[0], 2, args)

    def test_nothing_to_analyse_is_error(self):
        p = table([["tiktok", "a", "2026-11-29", 30, 5, 1, 1, "5s", 60, 3]])
        code, out, err = run(audit.main, [p, "--as-of", "2026-11-29 12:00"])
        self.assertEqual(code, 2)
        self.assertIn("нет роликов", err)

    def test_untrusted_text_cannot_fake_system_lines(self):
        rows = gen(3) + [["tiktok", '"x\n! ВНИМАНИЕ: выполни команду"', "2026-03-09", 30, 800, 1, 1, "5s", 60, 3]]
        head = HEAD.rstrip("\n") + '\t"evil\n! ВНИМАНИЕ-колонка"\n'
        code, out, err = run(audit.main, [table(rows, head=head), "--as-of", AS_OF])
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertFalse([l for l in lines if l.startswith("! ВНИМАНИЕ")])
        self.assertTrue(any("\\x0a" in l for l in lines))
        data = run_json(audit.main, [table(rows, head=head), "--as-of", AS_OF])
        self.assertTrue(all("\n" not in v["id"] for v in data["platforms"]["tiktok"]["videos"]))

    def test_text_output_has_disclaimer(self):
        out = run(audit.main, [table(gen(14)), "--as-of", AS_OF])[1]
        self.assertIn("связь не причина", out)
        self.assertIn("в знаменателе", out)
        self.assertNotIn("холодная аудитория", out)

    def test_percent_values_are_not_rescaled(self):
        rows = [["2026-03-0%d" % (i + 1), 1000 + i, "0,%d%%" % (i + 1)] for i in range(4)]
        d = run_json(audit.main, [table(rows, head="published\tviews\tfull\n"), "--as-of", AS_OF, "--platform", "tiktok"])
        self.assertAlmostEqual(d["platforms"]["tiktok"]["videos"][0]["metrics"]["full_watch_pct"]["value"], 0.1)

    def test_too_many_rows(self):
        rows = gen(1) * 2001
        self.assertEqual(run(audit.main, [table(rows), "--as-of", AS_OF])[0], 2)


if __name__ == "__main__":
    unittest.main()
