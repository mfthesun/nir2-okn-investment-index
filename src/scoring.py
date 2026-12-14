"""Нормирование показателей и свертка в ИИП ОКН.

Реализует систему критериев, описанную в подразделе 1.3 отчета о НИР 2.
Справочник критериев хранится отдельно (data/reference/criteria.json),
чтобы изменение весов и диапазонов не требовало правки кода.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "data" / "reference"


def load_criteria(path: Path | None = None) -> dict:
    """
    Loads evaluation criteria from a JSON file.

            If no path is provided, reads the default criteria.json file from REFERENCE_DIR,
            so callers can rely on the default evaluation criteria without specifying a file.
            The file is read using UTF-8 encoding.

            Args:
                path: Optional path to the criteria JSON file. Defaults to criteria.json
                    in REFERENCE_DIR if not provided or empty.

            Returns:
                A dictionary containing the parsed evaluation criteria.
    """
    path = path or REFERENCE_DIR / "criteria.json"
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def normalize(indicator: dict, raw_value):
    """
    Приводит сырое значение показателя к отрезку [0, 1] по его шкале.

          Возвращает None, если значение не задано: такой показатель исключается
          из свертки, а его локальный вес перераспределяется (см. aggregate).

          Для шкалы categorical значение сравнивается с ключами градаций после
          преобразования к строке. Для numeric_desc и numeric_bands используются
          верхние границы max (включительно), для numeric_asc — нижние границы min
          (строго больше); последний диапазон может быть открытым. Градации
          проверяются в порядке bands, и выбирается первая подходящая. Если
          значение не соответствует ни одной градации или тип шкалы не поддерживается,
          возбуждается ValueError.

          Args:
              indicator: Показатель с типом шкалы scale, градациями bands и
                  идентификатором id.
              raw_value: Сырое значение показателя или None.

          Returns:
              Значение band["value"] для первой подходящей градации или None,
              если raw_value не задан.
    """
    if raw_value is None:
        return None

    scale = indicator["scale"]

    if scale == "categorical":
        for band in indicator["bands"]:
            if band["key"] == str(raw_value):
                return band["value"]
        raise ValueError(
            f"показатель {indicator['id']}: значение {raw_value!r} "
            f"не соответствует ни одной градации шкалы"
        )

    value = float(raw_value)

    if scale in ("numeric_desc", "numeric_bands"):
        # верхние границы диапазонов, последний диапазон открыт (max = null)
        for band in indicator["bands"]:
            if band["max"] is None or value <= band["max"]:
                return band["value"]

    if scale == "numeric_asc":
        # нижние границы диапазонов, последний диапазон открыт (min = null)
        for band in indicator["bands"]:
            if band["min"] is None or value > band["min"]:
                return band["value"]

    raise ValueError(f"неизвестный тип шкалы: {scale}")


@dataclass
class ScoreResult:
    """
    Represents the result of a score computation, storing the IIP value, per-group metrics, and indicators, and providing conversion to a row for tabular output.

          Methods:
              as_row: Flattens the result into a dictionary ready to use as a table row, with the IIP value and group metrics rounded to four decimal places and the indicators merged in.

          Attributes:
              iip: The overall IIP value of the result.
              groups: The per-group metrics contributing to the result.
              indicators: The individual indicator values merged into the row representation.
    """
    iip: float
    groups: dict = field(default_factory=dict)
    indicators: dict = field(default_factory=dict)
    truncated_groups: list = field(default_factory=list)

    def as_row(self) -> dict:
        """
        Serializes the object's data into a flat dictionary suitable for use as a single table row.

                  Rounds the composite IIP value and each group metric to four decimal places for consistent numeric precision, while merging the indicator values into the row as they are.

                  Returns:
                      A dictionary mapping column names to their values, containing the rounded "IIP" entry, one rounded entry for each group, and all indicator entries.
        """
        row = {"IIP": round(self.iip, 4)}
        row.update({g: round(v, 4) for g, v in self.groups.items()})
        row.update(self.indicators)
        return row


def aggregate(values: dict, criteria: dict | None = None) -> ScoreResult:
    """
    Двухуровневая взвешенная свертка: сначала показатели агрегируются внутри группы, затем оценки групп объединяются в индекс iip.

          values -- словарь вида {"1.1": "6", "1.3": 8.2, ...}. Значения
          приводятся к отрезку [0, 1] по шкале каждого показателя. Показатель,
          отсутствующий в values либо равный None, исключается из свертки,
          а его локальный вес пропорционально перераспределяется между
          оставшимися показателями группы, чтобы отсутствие данных не занижало
          ее оценку. Ключи values, не описанные в критериях, игнорируются.

          Если в группе не остается ни одного заданного показателя, ее оценка
          равна 0.0. Группа помечается как оцененная усеченно, если она пуста
          после исключения показателей либо сумма весов вошедших в свертку
          показателей отличается от 1 более чем на 1e-9 (подраздел 1.4 отчета).
          Веса групп при этом не перераспределяются.

          Args:
              values: Сырые значения показателей по их идентификаторам.
              criteria: Критерии оценки с группами, их весами и описаниями
                  показателей. Если не задан или пуст, используются критерии
                  по умолчанию.

          Returns:
              Результат с индексом iip, оценками groups, списком
              truncated_groups и нормализованными значениями indicators,
              вошедшими в свертку.
    """
    criteria = criteria or load_criteria()
    result = ScoreResult(iip=0.0)

    for group in criteria["groups"]:
        normalized, weights = {}, {}
        for indicator in group["indicators"]:
            code = indicator["id"]
            norm = normalize(indicator, values.get(code))
            if norm is None:
                continue
            normalized[code] = norm
            weights[code] = indicator["local_weight"]

        if not normalized:
            result.groups[group["id"]] = 0.0
            result.truncated_groups.append(group["id"])
            continue

        weight_sum = sum(weights.values())
        if abs(weight_sum - 1.0) > 1e-9:
            result.truncated_groups.append(group["id"])

        local = sum(normalized[c] * weights[c] / weight_sum for c in normalized)
        result.groups[group["id"]] = local
        result.indicators.update(normalized)
        result.iip += local * group["weight"]

    return result
