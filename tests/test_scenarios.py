import copy
import hashlib
import json
import unittest
from src import scenarios as s, scoring


class ScenariosTest(unittest.TestCase):
    """
    Integration test suite validating the end-to-end behavior of the investment index pipeline, covering data loading, indicator computation, and scenario evaluation.

          This class verifies the correctness of the scenario run and indicator calculation
          code across baseline output, sensitivity to cost values, input immutability,
          parameter and raw-value validation, edge cases (zero revenue, missing indicators,
          boundary normalization, tied rankings), filtering, result stability, provenance
          hashing and CSV export, and reference coordinate consistency.

          Methods:
              test_report_baseline: Verifies the default-run report rows and metrics.
              test_report_sensitivity: Verifies IIP values for costs 60, 100, 150, 250.
              test_independence: Verifies custom runs do not mutate inputs.
              test_invalid_parameters: Verifies invalid parameters raise ValueError.
              test_zero_income: Verifies zero-revenue run output and JSON serializability.
              test_missing_excluded: Verifies missing indicators/area exclude objects correctly.
              test_invalid_raw: Verifies invalid raw indicator values raise ValueError.
              test_manual_auto: Verifies automated results match manual IIP calculations.
              test_ties: Verifies tied rankings and best-object selection.
              test_filters: Verifies max-CAPEX filtering and zero-threshold behavior.
              test_boundaries: Verifies boundary normalization edge cases.
              test_provenance_export: Verifies provenance hashes and CSV export content.
              test_stability: Verifies run reproducibility and Kendall's tau-b ranges.
              test_coordinates: Verifies reference dataset identifiers and coordinates.
    """
    def test_report_baseline(self):
        """
        Tests the baseline report output against expected values.

            Runs the scenario with default settings and verifies the resulting report rows, including row IDs, rounded IIP values, financial metrics, contribution sums, and the number of normalized indicators. The financial metrics checked per row are the unit CAPEX (thousand rubles), the total CAPEX converted to millions of rubles, and the payback period in years; contributions are also verified to sum exactly to the row's IIP score.
        """
        rows = s.run(s.defaults())["rows"]
        self.assertEqual([r["id"] for r in rows], ["490", "1574", "2200", "2110"])
        self.assertEqual(
            [round(r["iip"], 3) for r in rows], [0.598, 0.587, 0.454, 0.371]
        )
        expected = {
            "490": (337.5, 2481.4, 37.5),
            "1574": (284.8, 122.8, 54.2),
            "2110": (371.2, 795.3, 82.5),
            "2200": (280.8, 183.7, 46.8),
        }
        for r in rows:
            f = r["finance"]
            self.assertEqual(
                (
                    f["unit_capex_thousand_rub"],
                    round(f["capex_rub"] / 1e6, 1),
                    f["payback_years"],
                ),
                expected[r["id"]],
            )
            self.assertAlmostEqual(sum(r["contributions"].values()), r["iip"])
            self.assertEqual(len(r["normalized"]), 21)

    def test_report_sensitivity(self):
        """
        Verifies that calculated IIP values respond correctly to different cost inputs.

                  Runs the scenario in experiment mode for costs 60, 100, 150, and 250,
                  and checks that the IIP value computed for each object, rounded to
                  three decimal places, matches the expected values for that cost.
                  Serves as a regression guard: since IIP depends on cost, any change
                  to the calculation logic that shifts these values must be reviewed
                  against the expected sensitivity profile.
        """
        expected = {
            60: [0.626, 0.615, 0.402, 0.487],
            100: [0.598, 0.587, 0.371, 0.454],
            150: [0.571, 0.562, 0.356, 0.428],
            250: [0.548, 0.547, 0.344, 0.413],
        }
        for cost, values in expected.items():
            p = s.defaults()
            p.update(mode="experiment", cost=cost)
            self.assertEqual(
                [round(s.calculate(o, p)["iip"], 3) for o in s.objects()], values
            )

    def test_independence(self):
        """
        Verifies that scenario runs are isolated: passing custom parameters and source objects does not mutate those inputs, and running with them does not change the results of subsequent default runs.
        """
        objs = s.objects()
        before = copy.deepcopy(objs)
        p = s.defaults()
        p.update(mode="experiment", cost=150)
        base = s.run(s.defaults())["rows"]
        s.run(p, source=objs)
        self.assertEqual(objs, before)
        self.assertEqual(base, s.run(s.defaults())["rows"])
        self.assertEqual(p["cost"], 150)

    def test_invalid_parameters(self):
        """
        Verifies that invalid parameter values are rejected with a ValueError.

                    Guards the input validation contract so invalid configurations are rejected by `s.run`. Checks that ValueError is raised for a zero, NaN, or boolean cost; a negative or infinite revenue factor; and a negative minimum or maximum area (each tested via `subTest` with `mode="experiment"`); a non-integer weight (`0.5` for `"G1"`); a cost of 150 with default parameters; and empty (`[]`) or unknown (`["unknown"]`) scenario lists.

                    Raises:
                        AssertionError: If any of the invalid inputs does not raise ValueError.
        """
        for field, value in [
            ("cost", 0),
            ("cost", float("nan")),
            ("cost", True),
            ("revenue_factor", -1),
            ("revenue_factor", float("inf")),
            ("min_area", -1),
            ("max_area", -1),
        ]:
            p = s.defaults()
            p.update(mode="experiment")
            p[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                s.run(p)
        p = s.defaults()
        p["weights"]["G1"] = 0.5
        with self.assertRaises(ValueError):
            s.run(p)
        p = s.defaults()
        p["cost"] = 150
        with self.assertRaises(ValueError):
            s.run(p)
        with self.assertRaises(ValueError):
            s.run(s.defaults(), [])
        with self.assertRaises(ValueError):
            s.run(s.defaults(), ["unknown"])

    def test_zero_income(self):
        """
        Tests simulation behavior with zero revenue and result serializability.

            Verifies that an experiment run with ``revenue_factor=0`` produces four
            rows, each with ``payback_years`` set to ``None`` (zero income means the
            investment never pays back) and normalized metric ``"3.2"`` equal to 0.05
            (the same normalized value every scenario receives), and that the result
            can be serialized to JSON without NaN values (``json.dumps`` with
            ``allow_nan=False`` raises if any non-finite value leaks into the output).
        """
        p = s.defaults()
        p.update(mode="experiment", revenue_factor=0)
        r = s.run(p)
        self.assertEqual(len(r["rows"]), 4)
        for row in r["rows"]:
            self.assertIsNone(row["finance"]["payback_years"])
            self.assertEqual(row["normalized"]["3.2"], 0.05)
        json.dumps(r, allow_nan=False)

    def test_missing_excluded(self):
        """
        Tests that a missing required indicator excludes an object without reducing the eligible count, and that a missing area on the same object does not reduce it further.

          Removes indicator "2.2" from the first object's indicators, runs the scenario with default settings, and verifies that three objects remain eligible and that the first exclusion reason mentions "2.2". Then sets the same object's area to None and verifies that the eligible count remains three.
        """
        objs = s.objects()
        objs[0]["indicators"].pop("2.2")
        r = s.run(s.defaults(), source=objs)
        self.assertEqual(r["eligible"], 3)
        self.assertIn("2.2", r["excluded"][0]["reason"])
        obj = objs[0]
        obj["area_sqm"] = None
        self.assertEqual(s.run(s.defaults(), source=objs)["eligible"], 3)

    def test_invalid_raw(self):
        """
        Verifies that invalid raw indicator values are rejected.

            Sets the raw value of indicator "4.2" on the first object returned by
            ``s.objects()`` to each invalid number (-1, NaN, or infinity) and asserts
            that ``s.calculate`` raises ``ValueError`` when called with
            ``s.defaults()``. It then sets the raw value of indicator "5.2" to the
            non-numeric string ``"bogus"`` and verifies that ``ValueError`` is raised
            again, ensuring that invalid inputs do not silently enter calculations.
        """
        for value in [-1, float("nan"), float("inf")]:
            obj = s.objects()[0]
            obj["indicators"]["4.2"] = value
            with self.assertRaises(ValueError):
                s.calculate(obj, s.defaults())
        obj = s.objects()[0]
        obj["indicators"]["5.2"] = "bogus"
        with self.assertRaises(ValueError):
            s.calculate(obj, s.defaults())

    def test_manual_auto(self):
        """
        Verifies that manually calculated IIP values match automated run results.

                  Starts with the default parameters, sets ``mode`` to ``"experiment"``
                  and ``cost`` to 150, and runs the automated calculation. For each
                  returned row, finds the object with the same KGIOP ID and independently
                  calculates its IIP using the same parameters. Asserts that each manually
                  calculated IIP equals the value reported by the automated run, guarding
                  against discrepancies between the two calculation paths.

                  Takes no parameters and returns no value.
        """
        p = s.defaults()
        p.update(mode="experiment", cost=150)
        for r in s.run(p)["rows"]:
            obj = next(o for o in s.objects() if o["kgiop_id"] == r["id"])
            self.assertEqual(s.calculate(obj, p)["iip"], r["iip"])

    def test_ties(self):
        """
        Tests tied rankings and best-object selection.

          Verifies that candidates with scores differing by less than the internal tolerance (``1e-9``) are assigned the same top rank, so the next candidate receives rank 3 instead of 2. Also verifies that duplicating an object's content while keeping a different ``kgiop_id`` does not cause it to be dropped, and both duplicates appear among the best results.
        """
        ranked = s.rank(
            [
                {"id": "b", "iip": 0.5},
                {"id": "a", "iip": 0.5 + 1e-10},
                {"id": "c", "iip": 0.3},
            ]
        )
        self.assertEqual([r["rank"] for r in ranked], [1, 1, 3])
        objs = s.objects()
        objs[1] = copy.deepcopy(objs[0])
        objs[1]["kgiop_id"] = "1574"
        self.assertEqual(set(s.run(s.defaults(), source=objs)["best"]), {"490", "1574"})

    def test_filters(self):
        """
        Tests scenario filtering by maximum capital expenditure and zero-threshold behavior.

            Starts with the default parameters, sets ``max_capex_million`` to 200, and
            verifies that the returned row IDs are ``1574`` and ``2200``, that 4 scenarios
            were checked, and that 2 scenarios were excluded. Then sets
            ``max_capex_million`` to 0 and confirms that no best scenarios are returned.
        """
        p = s.defaults()
        p["max_capex_million"] = 200
        r = s.run(p)
        self.assertEqual(set(x["id"] for x in r["rows"]), {"1574", "2200"})
        self.assertEqual(r["checked"], 4)
        self.assertEqual(len(r["excluded"]), 2)
        p["max_capex_million"] = 0
        self.assertEqual(s.run(p)["best"], [])

    def test_boundaries(self):
        """
        Verifies that normalize maps boundary and near-boundary indicator values to the expected normalized scores.

          Loads the criteria definition and checks two indicators in the third criteria group. For the first indicator, 180, exactly at the upper boundary, normalizes to 1, while 180.001, just above it, normalizes to 0.75. For the fourth indicator, 0.2, exactly at the lower boundary, normalizes to 0.1, while 0.20001 normalizes to 0.4. These cases guard against regressions that assign threshold values to the wrong normalization ranges.
        """
        criteria = scoring.load_criteria()
        ind = criteria["groups"][2]["indicators"][0]
        self.assertEqual(scoring.normalize(ind, 180), 1)
        self.assertEqual(scoring.normalize(ind, 180.001), 0.75)
        ind = criteria["groups"][2]["indicators"][3]
        self.assertEqual(scoring.normalize(ind, 0.2), 0.1)
        self.assertEqual(scoring.normalize(ind, 0.20001), 0.4)

    def test_provenance_export(self):
        """
        Tests provenance hashing and CSV export for a default run.

            Runs the default scenario via ``s.run(s.defaults())`` and verifies the
            integrity of the recorded provenance: the SHA-256 map must include
            ``src/scoring.py``, and every recorded digest must match the actual
            SHA-256 of the corresponding source file under ``s.ROOT`` (so the
            provenance faithfully reflects the code that produced the results).
            Also confirms that the exported CSV (``s.export_csv``) contains the
            expected score value ``0.598`` and the Russian-language kernel version
            column label ``Версия ядра``, guarding against regressions in scoring
            output and export localization.
        """
        r = s.run(s.defaults())
        self.assertIn("src/scoring.py", r["provenance"]["sha256"])
        for path, digest in r["provenance"]["sha256"].items():
            self.assertEqual(
                hashlib.sha256((s.ROOT / path).read_bytes()).hexdigest(), digest
            )
        self.assertIn("0.598", s.export_csv(r))
        self.assertIn("Версия ядра", s.export_csv(r))

    def test_stability(self):
        """
        Verifies the stability and correctness of experiment results.

                    Checks that two runs of the experiment with identical settings produce identical samples and summary, that each sample's weights sum to approximately 1, and that each sample's Kendall's tau-b value lies within the valid range of -1 to 1. Also checks that an experiment run with zero amplitude yields a Kendall's tau-b of exactly 1 for every sample.

                    Runs the experiment twice with count=20 and asserts the two runs return identical samples and summary, confirming determinism and stability. For each sample, asserts the sample's weights sum to approximately 1 (weights form a distribution) and the Kendall's tau-b correlation value stays within its valid range of -1 to 1. Finally runs the experiment with count=10 and amplitude=0 and asserts every sample's Kendall's tau-b equals exactly 1, the expected result when there is no signal variation.
        """
        a = s.experiment(count=20)
        b = s.experiment(count=20)
        self.assertEqual(a["samples"], b["samples"])
        self.assertEqual(a["summary"], b["summary"])
        for row in a["samples"]:
            self.assertAlmostEqual(sum(row["weights"].values()), 1)
            self.assertTrue(-1 <= row["kendall_tau_b"] <= 1)
        c = s.experiment(count=10, amplitude=0)
        self.assertTrue(all(r["kendall_tau_b"] == 1 for r in c["samples"]))

    def test_coordinates(self):
        """
        Validate reference coordinates for all objects.

            Loads ``data/reference/coordinates.json`` and checks that the reference
            dataset contains exactly the KGIOP identifiers of ``s.objects()``. For each
            object, the corresponding entry must have the matching EGRN (egrokn)
            identifier and coordinates within the expected geographic bounds (latitude
            between 59 and 61, longitude between 29 and 32), guarding against stale or
            misplaced reference data for the region under test.
        """
        data = json.loads((s.ROOT / "data/reference/coordinates.json").read_text())
        self.assertEqual(set(data["points"]), {o["kgiop_id"] for o in s.objects()})
        for o in s.objects():
            p = data["points"][o["kgiop_id"]]
            self.assertEqual(p["egrokn"], o["egrokn"])
            self.assertTrue(59 < p["lat"] < 61 and 29 < p["lon"] < 32)


if __name__ == "__main__":
    unittest.main()
