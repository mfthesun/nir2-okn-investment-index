"""Независимые сценарии поверх неизмененного ядра НИР2. Только stdlib."""

from __future__ import annotations
import copy
import csv
import hashlib
import io
import json
import math
import random
import subprocess
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from . import finance, scoring

ROOT = Path(__file__).resolve().parents[1]
ENGINE_VERSION = "practice3-1.0"
TOLERANCE = 1e-9


def objects():
    """
    Loads reference pilot objects from the JSON data file.

      Reads data/reference/pilot_objects.json relative to ROOT, parses its JSON
      contents, and extracts the value stored under the "objects" key. The file is
      read and parsed on each call, and the extracted value is returned directly.

      Returns:
          Any: The parsed JSON value associated with the "objects" key.
    """
    return json.loads((ROOT / "data/reference/pilot_objects.json").read_text())[
        "objects"
    ]


def defaults():
    """
    Builds a dictionary of default configuration settings.

      Provides baseline values for a run, including the scoring group weights
      sourced dynamically from scoring.load_criteria()["groups"] so defaults
      stay consistent with the current scoring model.

      Returns:
          dict: Default configuration values with the following keys:
              - "mode": Defaults to "nir2".
              - "cost": Defaults to 100.0.
              - "revenue_factor": Defaults to 1.0.
              - "weights": Dictionary mapping scoring group IDs to their weights,
                loaded from scoring.load_criteria()["groups"].
              - "max_capex_million": Defaults to None (no upper capex limit).
              - "min_area": Defaults to 0.0.
              - "max_area": Defaults to None (no upper area limit).
    """
    return {
        "mode": "nir2",
        "cost": 100.0,
        "revenue_factor": 1.0,
        "weights": {g["id"]: g["weight"] for g in scoring.load_criteria()["groups"]},
        "max_capex_million": None,
        "min_area": 0.0,
        "max_area": None,
    }


def number(value, name, low=0, high=1e12):
    """
    Validates that a value is a finite number within an inclusive range and returns it as a float.
            Explicitly rejects booleans (which are otherwise treated as integers in Python) and non-finite
            values (NaN and infinities) before checking the allowed range bounds.

            Args:
                value: The number to validate. It must be an int or float, not a bool, and must be finite.
                name: The parameter name to include in error messages.
                low: The inclusive lower bound of the allowed range. Defaults to 0.
                high: The inclusive upper bound of the allowed range. Defaults to 1e12.

            Returns:
                float: The validated value converted to a float.

            Raises:
                ValueError: If the value is a bool, not an int or float, not finite, or outside the inclusive
                    range [low, high]. Error messages are prefixed with name and reported in Russian.
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{name}: требуется конечное число")
    if not low <= value <= high:
        raise ValueError(f"{name}: допустимо от {low} до {high}")
    return float(value)


def validate(params):
    """
    Validates configuration parameters and returns a deep copy of the input dictionary.

                Checks that the parameter keys, execution mode, numeric ranges, and scoring
                weights satisfy the expected constraints without mutating the caller's
                dictionary. In "nir2" mode, the calculation parameters (cost,
                revenue_factor, and weights) must match their default values to keep
                standard runs aligned with the baseline configuration; changing them
                requires "experiment" mode.

                Args:
                    params: A dictionary of configuration parameters. It must contain
                        exactly the keys provided by defaults(): mode, cost,
                        revenue_factor, weights, min_area, max_area, and max_capex_million.

                Returns:
                    dict: A deep copy of the validated parameters dictionary.

                Raises:
                    ValueError: If params is not a dictionary or contains missing or
                        unknown keys; if mode is not "nir2" or "experiment"; if weights is
                        not a dictionary with the exact default group keys, has values
                        outside [0, 1], or sums to a value other than 1 (within TOLERANCE;
                        weights are not automatically normalized); if numeric parameters
                        fail range or finiteness validation (cost in [1, 1000],
                        revenue_factor in [0, 5], min_area in [0, 1e7], max_area in
                        [min_area, 1e7] when not None, or max_capex_million in [0, 1e7]
                        when not None; booleans and non-finite values are rejected); or
                        if cost, revenue_factor, or weights differ from their defaults
                        while mode is "nir2".
    """
    if not isinstance(params, dict) or set(params) != set(defaults()):
        raise ValueError("Неполный или неизвестный набор параметров")
    p = copy.deepcopy(params)
    if p["mode"] not in ("nir2", "experiment"):
        raise ValueError("Неизвестный режим")
    number(p["cost"], "Стоимость, тыс. руб./м²", 1, 1000)
    number(p["revenue_factor"], "Множитель дохода", 0, 5)
    if not isinstance(p["weights"], dict) or set(p["weights"]) != set(
        defaults()["weights"]
    ):
        raise ValueError("Нужны веса всех пяти групп")
    for k, v in p["weights"].items():
        number(v, k, 0, 1)
    if abs(sum(p["weights"].values()) - 1) > TOLERANCE:
        raise ValueError(
            "Сумма весов должна равняться 1; автоматического нормирования нет"
        )
    number(p["min_area"], "Минимальная площадь", 0, 1e7)
    if p["max_area"] is not None:
        number(p["max_area"], "Максимальная площадь", p["min_area"], 1e7)
    if p["max_capex_million"] is not None:
        number(p["max_capex_million"], "Предел CAPEX, млн руб.", 0, 1e7)
    if p["mode"] == "nir2" and any(
        p[k] != defaults()[k] for k in ("cost", "revenue_factor", "weights")
    ):
        raise ValueError(
            "Изменение расчётных параметров требует экспериментального режима"
        )
    return p


def calculate(obj, params):
    """
    Calculates a weighted investment score and financial metrics for an object.

            The object is deep-copied before processing so the caller's dictionary is never
            mutated. Numeric fields (area, cadastral values, revenue per square meter) are
            validated with a small positive floor for the area to avoid division artifacts,
            and the revenue is scaled by the revenue_factor parameter so the baseline income
            assumption can be adjusted per run. Indicator values are validated numerically
            except categorical ones, which are scored by their own scale. Financial outputs
            are injected into the scoring dictionary as indicators 3.1, 3.2, and 3.4, so the
            investment index iip mixes expert criteria with economics in a single weighted
            convolution. Missing indicators are excluded from aggregation (their weight is
            redistributed within the group, so gaps do not drag the group score down) and
            listed in the result; a group left without any usable indicator is reported as
            truncated. A non-finite payback (zero annual income) is returned as None because
            infinity cannot be serialized to JSON.

            Args:
                obj: Object data dictionary containing its identifier, name, area, cadastral values, annual revenue, and indicator values. The input dictionary is not modified.
                params: Configuration dictionary containing calculation parameters such as cost, revenue factor, and criterion group weights. The parameters are validated before use.

            Returns:
                dict: A dictionary containing the object ID and name, area, aggregate score, group scores, weighted group contributions, normalized indicator scores, missing indicator IDs, a completeness flag, truncated groups, financial metrics, and payback and support status labels. A non-finite payback value is returned as None.
    """
    p = validate(params)
    obj = copy.deepcopy(obj)
    criteria = scoring.load_criteria()
    for group in criteria["groups"]:
        group["weight"] = p["weights"][group["id"]]
    for key in (
        "area_sqm",
        "cadastral_value_building_rub",
        "cadastral_value_plot_rub",
        "revenue_per_sqm_year_thousand_rub",
    ):
        number(obj.get(key), key, 0.000001 if key == "area_sqm" else 0)
    obj["revenue_per_sqm_year_thousand_rub"] *= p["revenue_factor"]
    values = copy.deepcopy(obj["indicators"])
    for group in criteria["groups"]:
        for ind in group["indicators"]:
            value = values.get(ind["id"])
            if value is not None and ind["scale"] != "categorical":
                number(value, ind["id"])
    fin = finance.compute(obj, p["cost"])
    values.update(
        {
            "3.1": fin.unit_capex_thousand_rub,
            "3.2": fin.payback_years,
            "3.4": fin.cadastral_to_capex,
        }
    )
    score = scoring.aggregate(values, criteria)
    missing = [
        i["id"]
        for g in criteria["groups"]
        for i in g["indicators"]
        if values.get(i["id"]) is None
    ]
    # inf допустим только как внутренний результат нулевого дохода, JSON содержит null.
    financial = asdict(fin)
    financial["payback_years"] = (
        fin.payback_years if math.isfinite(fin.payback_years) else None
    )
    return {
        "id": obj["kgiop_id"],
        "name": obj["name"],
        "area_sqm": obj["area_sqm"],
        "iip": score.iip,
        "groups": score.groups,
        "contributions": {
            g["id"]: score.groups[g["id"]] * g["weight"] for g in criteria["groups"]
        },
        "normalized": score.indicators,
        "missing": missing,
        "complete": not missing,
        "truncated_groups": score.truncated_groups,
        "finance": financial,
        "payback_status": "не окупается при нулевом доходе"
        if financial["payback_years"] is None
        else "условный простой PP",
        "support_status": "3.5 — историческое допущение НИР2, доступность поддержки не проверена",
    }


def rank(rows):
    """
    Sorts rows by descending "iip" value, breaks ties by ascending "id", and assigns shared ranks when "iip" values differ by no more than TOLERANCE.

      Groups near-equal "iip" scores so minor value differences do not create artificial rank distinctions. A row joins the current rank group when its "iip" differs from the group's first row by at most TOLERANCE; every row in the group receives that group's 1-based position, leaving gaps before subsequent groups (e.g., 1, 1, 3). The "id" field only determines ordering within a tie group and does not affect rank assignment. Each row dictionary is updated in place with its "rank", while the input iterable itself is not reordered.

      Args:
          rows: An iterable of mutable row dictionaries, each containing an "iip" value and an "id" tiebreaker.

      Returns:
          list: A new list of the original row dictionaries in sorted order, with each row's "rank" set to its 1-based ranking position.
    """
    ordered = sorted(rows, key=lambda r: (-r["iip"], r["id"]))
    previous = None
    position = 0
    for i, row in enumerate(ordered, 1):
        if previous is None or abs(previous - row["iip"]) > TOLERANCE:
            position = i
            previous = row["iip"]
        row["rank"] = position
    return ordered


def provenance():
    """
    Builds a provenance snapshot for the current analysis run.

        Records everything needed to reproduce or audit the run later: SHA-256 hashes of the fixed reference data (pilot_objects.json, criteria.json, coefficients.json, coordinates.json) and of the analysis source code (scoring.py, finance.py, scenarios.py), the current Git commit obtained via `git rev-parse HEAD` in the project root (falling back to "unknown" when Git is unavailable or the directory is not a repository), the engine version, a note that the data date is an NIR2 cut-off with exact dates in the record cards, and the calculation timestamp.

        Returns:
            A dictionary containing the engine version, Git commit, SHA-256 hashes by file path, data date note, and calculation timestamp in UTC.
    """
    paths = [
        "data/reference/pilot_objects.json",
        "data/reference/criteria.json",
        "data/reference/coefficients.json",
        "data/reference/coordinates.json",
        "src/scoring.py",
        "src/finance.py",
        "src/scenarios.py",
    ]
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    return {
        "engine_version": ENGINE_VERSION,
        "git_commit": commit,
        "sha256": hashes,
        "data_date": "Срез НИР2; точная дата сводного среза не задана. Даты актов — в карточках.",
        "calculated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def run(params, selected=None, source=None):
    """
    Runs the pilot-object screening and ranking analysis.

            Validates the calculation parameters, evaluates the available pilot objects, applies selection and eligibility filters, computes baseline-relative IIP deltas against the default configuration to isolate the impact of custom parameters, ranks eligible rows, and returns the full result with excluded objects and provenance metadata. Filter rejections and per-object scoring errors are collected as exclusions with reasons so a single unsuitable or malformed object does not abort the entire analysis.

            Args:
                params: Configuration parameters to validate and use for scoring and filtering.
                selected: Identifiers of the objects to evaluate. If None, all objects in the source collection are selected in sorted order.
                source: Object dictionaries to evaluate instead of loading the reference catalog. Deep-copied before processing so the caller's data is not modified.

            Returns:
                dict: Analysis result containing the validated parameters, ordered selected identifiers, ranked eligible rows enriched with baseline IIP and delta values, excluded objects with reasons, counts of checked and eligible objects, catalog size, top-ranked identifiers sharing rank 1, ranking criterion and scope notes, and provenance metadata.

            Raises:
                ValueError: If parameter validation fails, or if the selection contains unknown or duplicate identifiers, or if no objects are selected.
    """
    p = validate(params)
    source = objects() if source is None else copy.deepcopy(source)
    known = {o["kgiop_id"] for o in source}
    selected = sorted(known) if selected is None else list(selected)
    if len(selected) != len(set(selected)) or not set(selected) <= known:
        raise ValueError("Неизвестные или повторяющиеся идентификаторы")
    if not selected:
        raise ValueError("Выберите хотя бы один объект")
    rows, excluded = [], []
    for obj in source:
        oid = obj["kgiop_id"]
        reason = None
        if oid not in selected:
            excluded.append({"id": oid, "reason": "Не выбран пользователем"})
            continue
        try:
            row = calculate(obj, p)
            if not row["complete"]:
                reason = "Неполный индекс: отсутствуют " + ", ".join(row["missing"])
            elif obj["area_sqm"] < p["min_area"] or (
                p["max_area"] is not None and obj["area_sqm"] > p["max_area"]
            ):
                reason = "Вне заданного диапазона площади"
            elif (
                p["max_capex_million"] is not None
                and row["finance"]["capex_rub"] / 1e6 > p["max_capex_million"]
            ):
                reason = "Превышен пользовательский предел CAPEX"
            if reason:
                excluded.append({"id": oid, "reason": reason})
            else:
                row["baseline_iip"] = calculate(obj, defaults())["iip"]
                row["delta"] = row["iip"] - row["baseline_iip"]
                rows.append(row)
        except (ValueError, KeyError, TypeError) as exc:
            excluded.append(
                {"id": oid, "reason": f"Недостаточные или недопустимые данные: {exc}"}
            )
    rows = rank(rows)
    return {
        "parameters": p,
        "selected": selected,
        "rows": rows,
        "excluded": excluded,
        "checked": len(selected),
        "eligible": len(rows),
        "catalog_size": len(source),
        "best": [r["id"] for r in rows if r["rank"] == 1],
        "criterion": "Максимум относительного ИИП среди выбранных полных записей, допуск равенства 1e-9",
        "scope": "Только четыре пилотных объекта; не поиск по 156 или 141 объекту",
        "provenance": provenance(),
    }


def export_csv(result):
    """
    Exports calculation results to a semicolon-delimited CSV string with a BOM prefix.

        Writes a header row followed by one data row per included result row (object ID, name, rank, IIP, baseline IIP, delta, CAPEX in rubles, payback period in years or "no payback" when the payback is missing, completeness flag, engine version, and calculation date in UTC), then one row per excluded item containing only the ID and an exclusion reason prefixed with "ИСКЛЮЧЕН: ". The output uses ";" as the delimiter, "\\n" as the line terminator, and is prefixed with a UTF-8 BOM (\\ufeff) so spreadsheet applications correctly detect the encoding and split the columns on semicolons.

        Args:
            result: Mapping with "rows" (list of included result rows, each with id, name, rank, iip, baseline_iip, delta, complete, and a "finance" sub-mapping with capex_rub and optional payback_years), "excluded" (list of excluded items with id and reason), and "provenance" (engine version and calculation date in UTC).

        Returns:
            The generated CSV content as a string, prefixed with a BOM character.
    """
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            "ID",
            "Объект",
            "Место",
            "ИИП",
            "База",
            "Изменение",
            "CAPEX, руб.",
            "PP, лет",
            "Полнота",
            "Версия ядра",
            "Дата расчета UTC",
        ]
    )
    for r in result["rows"]:
        writer.writerow(
            [
                r["id"],
                r["name"],
                r["rank"],
                r["iip"],
                r["baseline_iip"],
                r["delta"],
                r["finance"]["capex_rub"],
                r["finance"]["payback_years"]
                if r["finance"]["payback_years"] is not None
                else "нет окупаемости",
                r["complete"],
                result["provenance"]["engine_version"],
                result["provenance"]["calculated_at_utc"],
            ]
        )
    for r in result["excluded"]:
        writer.writerow([r["id"], "ИСКЛЮЧЕН: " + r["reason"]])
    return "\ufeff" + out.getvalue()


def experiment(seed=20261103, count=1000, amplitude=0.25):
    """
    Runs a Monte Carlo experiment that perturbs criterion group weights and measures ranking stability against the baseline.

            Computes the baseline ranking once from the default configuration, then repeatedly rescales the default group weights by independent uniform factors within the given amplitude using a dedicated random generator, renormalizes them, re-scores and re-ranks the pilot objects, and compares each resulting order with the baseline ranking using Kendall's tau-b. Because group scores are invariant to the weights, iterations vary only the weighted convolution while reusing the same scoring core. Kendall's tau-b is computed over all pairs of baseline objects with a tie-adjusted denominator and is reported as None when that denominator is zero (for example, when all objects share a rank). Across iterations it accumulates per-object minimum rank, maximum rank, and top-rank frequency.

            Args:
                seed: Random seed for reproducible weight perturbations; must be an integer (booleans are rejected).
                count: Number of iterations, an integer between 10 and 10000 inclusive (booleans are rejected).
                amplitude: Relative perturbation bound for each weight; each weight is multiplied by a uniform factor in [1 - amplitude, 1 + amplitude]. Validated as a finite number in [0, 0.9].

            Returns:
                dict: Dictionary with the seed, iteration count, amplitude, per-object summary statistics keyed by object ID ("min_rank", "max_rank", "top_count", and "top_share"), per-iteration samples ("iteration", "weights", "ranks", and "kendall_tau_b", where tau-b may be None), provenance metadata, and an interpretation note clarifying that top share is a frequency in an artificial weight distribution, not a probability of investment success, and that quintiles are not used for the four objects.

            Raises:
                ValueError: If the seed or count is invalid (non-integer, boolean, or count outside [10, 10000]), or if the amplitude is not a finite number in [0, 0.9].
    """
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("Зерно должно быть целым")
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or not 10 <= count <= 10000
    ):
        raise ValueError("Число повторов: целое от 10 до 10000")
    number(amplitude, "Амплитуда", 0, 0.9)
    rng = random.Random(seed)
    base = run(defaults())["rows"]
    samples = []
    summary = {
        r["id"]: {"min_rank": len(base), "max_rank": 1, "top_count": 0} for r in base
    }
    for iteration in range(count):
        p = defaults()
        p["mode"] = "experiment"
        w = {
            k: v * rng.uniform(1 - amplitude, 1 + amplitude)
            for k, v in p["weights"].items()
        }
        p["weights"] = {k: v / sum(w.values()) for k, v in w.items()}
        # Групповые оценки неизменны; свертка выполняется тем же ядром.
        rows = rank([calculate(o, p) for o in objects()])
        ranks = {r["id"]: r["rank"] for r in rows}
        concordant = discordant = ties = 0
        for i, a in enumerate(base):
            for b in base[i + 1 :]:
                diff = ranks[b["id"]] - ranks[a["id"]]
                concordant += diff > 0
                discordant += diff < 0
                ties += diff == 0
        denominator = math.sqrt(
            (concordant + discordant) * (concordant + discordant + ties)
        )
        tau = (concordant - discordant) / denominator if denominator else None
        samples.append(
            {
                "iteration": iteration,
                "weights": p["weights"],
                "ranks": ranks,
                "kendall_tau_b": tau,
            }
        )
        for oid, pos in ranks.items():
            summary[oid]["min_rank"] = min(summary[oid]["min_rank"], pos)
            summary[oid]["max_rank"] = max(summary[oid]["max_rank"], pos)
            summary[oid]["top_count"] += pos == 1
    for s in summary.values():
        s["top_share"] = s["top_count"] / count
    return {
        "seed": seed,
        "count": count,
        "amplitude": amplitude,
        "summary": summary,
        "samples": samples,
        "provenance": provenance(),
        "interpretation": "Частота в искусственном распределении весов, не вероятность инвестиционного успеха. Четыре объекта; квинтили не используются.",
    }
