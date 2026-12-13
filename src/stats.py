"""Описательная статистика по массиву объектов.

Воспроизводит числовые результаты раздела 3 отчета о НИР 2.
"""

from __future__ import annotations

import statistics
from collections import Counter

from dataset import _clean, _is_empty


def counts(records: list, field: str, normalize_case: bool = False) -> Counter:
    """
    Counts occurrences of a field's values across records.

            For each record, the value of the specified field is cleaned, optionally normalized to lowercase, and replaced with "нет данных" if empty. Records that lack the field entirely (or have an empty value after cleaning) are grouped under the same "нет данных" entry, so missing data is reported as one distinct value rather than silently dropped. Returns a Counter mapping each value to the number of records containing it.

            Args:
                records: The list of records to count values from.
                field: The field whose values are counted.
                normalize_case: Whether to convert values to lowercase before counting so differently-cased values are treated as equal.

            Returns:
                A Counter with each distinct field value mapped to its occurrence count.
    """
    values = []
    for record in records:
        value = _clean(record.get(field))
        if normalize_case:
            value = value.lower()
        values.append(value or "нет данных")
    return Counter(values)


def numeric_summary(records: list, field: str) -> dict:
    """
    Summarizes numeric values for a field across a collection of records.

        Only values that are instances of int or float are considered; records whose field value is missing or non-numeric are counted as missing rather than included in the statistics. Quartiles are computed with statistics.quantiles using the exclusive method, which requires at least two data points.

        Parameters:
            records: Records from which to extract values for the specified field.
            field: Name of the field whose numeric values should be summarized.

        Returns:
            dict: A dictionary containing the number of numeric values under n. When numeric values are present, it also contains the number of records without a numeric value under missing, along with min, q1, median, q3, max, and mean rounded to one decimal place. If no numeric values are found, the dictionary contains only n with a value of 0.

        Raises:
            ValueError: If exactly one numeric value is found, because quartile calculation requires at least two values.
    """
    values = [r[field] for r in records if isinstance(r.get(field), (int, float))]
    if not values:
        return {"n": 0}
    values.sort()
    return {
        "n": len(values),
        "missing": len(records) - len(values),
        "min": min(values),
        "q1": statistics.quantiles(values, n=4)[0],
        "median": statistics.median(values),
        "q3": statistics.quantiles(values, n=4)[2],
        "max": max(values),
        "mean": round(statistics.mean(values), 1),
    }


def applicability_summary(records: list) -> dict:
    """
    Summarize applicability statuses and flags for a collection of records.

          Computes how many records fall under each applicability status and how
          often each applicability flag occurs across all records. The share of
          applicable records is returned as a percentage so callers can quickly
          gauge overall applicability without post-processing the counts.

          Args:
              records: A list of record dictionaries, each containing an
                  applicability status under the key "applicability" and an
                  iterable of applicability flags under the key
                  "applicability_flags".

          Returns:
              dict: A dictionary containing the total record count ("total"),
              counts grouped by applicability status ("by_status"), counts grouped
              by flag ("by_flag"), and the share of applicable records as a
              percentage rounded to one decimal place ("share_applicable"), or 0.0
              when no records are provided.
    """
    summary = Counter(r["applicability"] for r in records)
    flags = Counter()
    for record in records:
        for flag in record["applicability_flags"]:
            flags[flag] += 1
    total = len(records)
    applicable = summary.get("applicable", 0)
    return {
        "total": total,
        "by_status": dict(summary),
        "by_flag": dict(flags),
        "share_applicable": round(100 * applicable / total, 1) if total else 0.0,
    }


def regime_summary(records: list) -> dict:
    """
    Summarizes how many records belong to each regime, normalizing missing or falsy regime values so they are counted together instead of being skipped.

            Args:
                records: Record mappings to aggregate, each containing the regime key.

            Returns:
                A dictionary mapping each regime value to its record count. Records with a falsy regime value are grouped under "не определен".
    """
    summary = Counter(r["regime"] or "не определен" for r in records)
    return dict(summary)


NEGATIVE = {"нет", "отсутствует", "не утвержден", "не утверждено", "не имеется"}


def completeness(records: list, fields: list) -> dict:
    """
    Доля объектов, по которым документ имеется.

          Часть полей выгрузки заполнена значениями «Да» и «Нет», часть — датой
          либо реквизитами, часть пуста. Наличием считается непустое значение,
          не входящее в перечень отрицаний. Если поле у объекта отсутствует,
          оно учитывается как отсутствие документа.

          Args:
              records: Объекты выгрузки, для которых проверяется наличие документа.
              fields: Названия полей, по которым рассчитываются показатели.

          Returns:
              Словарь по проверяемым полям. Для каждого поля содержит количество
              объектов с документом (present), без него (missing) и долю объектов
              с документом в процентах, округлённую до одного знака после запятой
              (share). Если список объектов пуст, share равен 0.0.
    """
    result = {}
    for field in fields:
        present = 0
        for record in records:
            value = _clean(record.get(field))
            if _is_empty(value) or value.lower() in NEGATIVE:
                continue
            present += 1
        result[field] = {
            "present": present,
            "missing": len(records) - present,
            "share": round(100 * present / len(records), 1) if records else 0.0,
        }
    return result


def case_inconsistencies(records: list, field: str) -> dict:
    """
    Значения, различающиеся только регистром, — дефект нормализации.
      Непустые значения поля очищаются и группируются по нижнему регистру,
      после чего оставляются только группы с несколькими вариантами написания.
      Для каждого варианта подсчитывается число вхождений.

      Args:
          records: Записи, в которых анализируется поле.
          field: Имя поля, значения которого проверяются.

      Returns:
          Словарь, где ключ — значение в нижнем регистре, а значение — список пар
          (очищенный вариант, количество вхождений). В результат включаются только
          группы с более чем одним вариантом; при их отсутствии возвращается пустой
          словарь.
    """
    raw = Counter(_clean(r.get(field)) for r in records if not _is_empty(r.get(field)))
    grouped = {}
    for value, count in raw.items():
        grouped.setdefault(value.lower(), []).append((value, count))
    return {k: v for k, v in grouped.items() if len(v) > 1}
