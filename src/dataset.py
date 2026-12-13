"""Загрузка и нормализация реестровой выгрузки органа охраны.

Реализует шаг 1 алгоритма: приведение записей к единой структуре, проверку
принадлежности объекта к области применения (признаки Ф1-Ф3, таблица 2
отчета о НИР 2) и классификацию пропусков по трем категориям.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import openpyxl

# Организационно-правовые формы и наименования публичных субъектов.
# Нужны, чтобы отличить одного правообладателя-юрлицо, в наименование
# которого входит запятая, от долевой собственности нескольких физлиц.
ORG_MARKERS = re.compile(
    r"общество|ООО|\bАО\b|ПАО|учрежден|предприят|Российская Федерация|"
    r"Санкт-Петербург|компания|фонд|организац|товарищест|кооператив|"
    r"Комитет|управлен|администрац|министерств|агентств",
    re.IGNORECASE,
)

EMPTY = {"", "-", "none", "нет данных", "не указано"}

REGIME_BOUNDARIES = (date(2025, 5, 24), date(2026, 3, 1))


def _clean(value) -> str:
    """
    Cleans a value by converting it to a string and normalizing whitespace.

          None values are converted to an empty string. Otherwise, the value is converted
          to a string, all non-breaking spaces (\\xa0) are replaced with regular spaces,
          and leading and trailing whitespace is removed.

          Args:
              value: The value to clean.

          Returns:
              The cleaned string representation of the value.
    """
    if value is None:
        return ""
    return str(value).replace("\xa0", " ").strip()


def _is_empty(value) -> bool:
    """
    Checks whether a value is considered empty.

            The value is normalized and lowercased before being checked for membership
            in EMPTY. None is normalized to an empty string, non-breaking spaces are
            replaced with regular spaces, and leading and trailing whitespace is
            removed. Lowercasing ensures that matching does not depend on letter case.

            Args:
                value: The value to check for emptiness.

            Returns:
                True if the cleaned, lowercased value is in EMPTY, False otherwise.
    """
    return _clean(value).lower() in EMPTY


def _to_float(value):
    """
    Converts a value to a float, tolerating common formatting variations.

        Cleans the value, then removes all spaces and converts a comma decimal
        separator to a dot before parsing it as a float. This makes it accept
        numbers formatted in non-US locales, where a comma is used as the decimal
        separator and spaces may appear as thousand separators (e.g. "1 234,56").

        Args:
            value: The value to convert to a float.

        Returns:
            The parsed float value, or None if the value cannot be parsed as a
            float.
    """
    text = _clean(value).replace(" ", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _to_date(value):
    """
    Converts a value to a date.

            Accepts `datetime`, `date`, or string values (other non-None values are converted to strings first). A `datetime` has its time component removed, and a `date` is returned unchanged. Strings are stripped of surrounding whitespace and non-breaking spaces before parsing: a four-digit numeric string is treated as a year and converted to January 1 of that year, while strings in "DD.MM.YYYY" or "YYYY-MM-DD" format are parsed accordingly. Returns None for None or if the value cannot be converted to a date.

            Args:
                value: The value to convert to a date.

            Returns:
                The date corresponding to the value, or None if conversion fails.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _clean(value)
    if text.isdigit() and len(text) == 4:
        return date(int(text), 1, 1)
    for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def count_holders(value) -> int:
    """
    Число правообладателей с предварительной классификацией по ОПФ.

      Для значений без маркеров ОПФ записи разделяются по точке с запятой, запятой
      и переносу строки. При наличии маркеров ОПФ запятая не используется как
      разделитель, чтобы не дробить наименования организаций; в этом случае записи
      разделяются только по точке с запятой и переносу строки. Пустые части
      игнорируются, а результат для непустого значения всегда не меньше единицы.

      Args:
          value: Значение поля с правообладателями; приводится к строке и очищается
              от лишних пробелов.

      Returns:
          Число выделенных правообладателей либо 0, если очищенное значение пусто
          или совпадает с маркером отсутствия данных.
    """
    text = _clean(value)
    if not text or text in EMPTY:
        return 0
    if ORG_MARKERS.search(text):
        parts = [p for p in re.split(r"[;\n]", text) if p.strip()]
        return max(len(parts), 1)
    parts = [p for p in re.split(r"[;,\n]", text) if p.strip()]
    return max(len(parts), 1)


def regime(decision_date) -> str | None:
    """
    Нормативный режим фиксации критериев по дате решения об отнесении.

      Режим определяется по дате решения, а не по текущей дате, чтобы зафиксировать критерии, применимые на момент его принятия.

      Args:
          decision_date: Дата решения об отнесении.

      Returns:
          Режим "A" для дат раньше первой границы, "B" для дат от первой границы (включительно) до второй (не включительно) и "C" для дат начиная со второй границы. None — если дата не задана или не может быть преобразована в корректную дату.
    """
    parsed = _to_date(decision_date)
    if parsed is None:
        return None
    if parsed < REGIME_BOUNDARIES[0]:
        return "A"
    if parsed < REGIME_BOUNDARIES[1]:
        return "B"
    return "C"


@dataclass
class Applicability:
    """
    Represents the applicability of a software component, feature, or rule within a specific context.
    """
    status: str          # "applicable" | "excluded" | "unverifiable"
    flags: list          # сработавшие признаки Ф1-Ф3
    reason: str = ""


def check_applicability(record: dict) -> Applicability:
    """
    Checks whether a record falls within the scope of applicability.

          Cleans the purpose and ownership values and evaluates them together with
          the property holders, setting flag F1 for an apartment building
          ("Многоквартирный дом"), F2 when the ownership string contains multiple
          semicolon-separated entries, and F3 when there is more than one holder.
          The F1 check takes precedence over missing fields because apartment
          buildings are excluded from applicability regardless of the other values.
          Otherwise, an empty purpose, ownership, or holder value makes the record
          unverifiable. Flags F2 and F3 are informational and do not affect the
          resulting status.

          Args:
              record: A dictionary containing the purpose, ownership, and holder
                  fields to evaluate.

          Returns:
              An Applicability object with status "excluded" if flag F1 is present,
              "unverifiable" if any required field is empty, or "applicable"
              otherwise, including all detected flags and an explanation for
              excluded or unverifiable results.
    """
    purpose = _clean(record.get("purpose"))
    ownership = _clean(record.get("ownership"))
    holder = record.get("holder")

    flags = []
    if purpose == "Многоквартирный дом":
        flags.append("F1")
    if ";" in ownership:
        flags.append("F2")
    if count_holders(holder) > 1:
        flags.append("F3")

    if "F1" in flags:
        return Applicability("excluded", flags,
                             "многоквартирный дом, иное основание отнесения "
                             "и обособленный режим работ")
    if _is_empty(purpose) or _is_empty(ownership) or _is_empty(holder):
        return Applicability("unverifiable", flags,
                             "не заполнено поле, определяющее область применения")
    return Applicability("applicable", flags)


COLUMN_HINTS = {
    "egrokn": "№ ЕГРОКН",
    "name": "Наименование ОКН",
    "address": "Адрес НПА",
    "category": "Категория",
    "kind": "Вид объекта (по данным",
    "purpose": "Назначение (по данным",
    "ownership": "Вид собственности",
    "holder": "Правообладатель (арендатор",
    "area": "Площадь (кв.м)",
    "cadastral_building": "Кадастровая стоимость здания",
    "cadastral_plot": "Кадастровая стоимость земельного",
    "material": "Материал конструктивных",
    "decision_date": "Дата решения (акта) об отнесении",
    "protection_subject": "Наличие утвержденного предмета охраны",
    "obligation": "Наличие охранного обязательства",
    "boundaries": "Наличие утвержденных границ",
    "condition_act_date": "Дата составления Акта",
    "land_use": "ВРИ ЗУ",
    "lat": "Координаты: широта",
    "lon": "Координаты: долгота",
}


def _resolve_columns(header: list) -> dict:
    """
    Maps logical column keys to their indices in a header row by matching each key’s hint against the header titles case-insensitively.

      This lets callers use stable logical keys while tolerating differences in header title casing and extra surrounding text; the first matching title wins.

      Parameters:
          header: The list of column titles to search, in order.

      Returns:
          A dictionary mapping each matched column key to the index of the first header title that contains its hint. Keys with no matching title are omitted.
    """
    mapping = {}
    for key, hint in COLUMN_HINTS.items():
        for index, title in enumerate(header):
            if hint.lower() in title.lower():
                mapping[key] = index
                break
    return mapping


def load(path: Path, sheet: str = "Неуды") -> list:
    """
    Читает выгрузку Excel и возвращает список нормализованных записей.

      Книга открывается в режиме только для чтения, значения ячеек берутся из сохранённых данных без пересчёта формул. Заголовки первой строки очищаются от лишних пробелов и переносов строк, после чего сопоставляются с логическими полями записи. Строки без непустого идентификатора ЕГРОКН пропускаются, чтобы не добавлять записи, которые нельзя идентифицировать.

      Для каждой записи площадь и кадастровые стоимости приводятся к числам с плавающей точкой или к None, если разбор невозможен. Материал нормализуется с удалением лишних пробелов и переводом в строчные буквы. Дополнительно по дате решения определяется нормативный режим, а по назначению, собственности и правообладателям — статус применимости и связанные признаки. После обработки книга закрывается.

      Args:
          path: Путь к файлу Excel с выгрузкой.
          sheet: Название листа с данными.

      Returns:
          Список словарей с нормализованными записями.
    """
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    worksheet = workbook[sheet]
    rows = worksheet.iter_rows(values_only=True)
    header = [_clean(c).replace("\n", " ") for c in next(rows)]
    columns = _resolve_columns(header)

    records = []
    for row in rows:
        egrokn = _clean(row[columns["egrokn"]]) if "egrokn" in columns else ""
        if not egrokn:
            continue
        record = {}
        for key, index in columns.items():
            record[key] = row[index] if index < len(row) else None
        record["egrokn"] = egrokn
        record["area"] = _to_float(record.get("area"))
        record["cadastral_building"] = _to_float(record.get("cadastral_building"))
        record["cadastral_plot"] = _to_float(record.get("cadastral_plot"))
        record["material_normalized"] = _clean(record.get("material")).lower()
        record["regime"] = regime(record.get("decision_date"))
        applicability = check_applicability(record)
        record["applicability"] = applicability.status
        record["applicability_flags"] = applicability.flags
        records.append(record)

    workbook.close()
    return records
