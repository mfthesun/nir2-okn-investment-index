"""Обезличивание реестровой выгрузки перед публикацией.

Пункт 9 части 1 статьи 6 ФЗ от 27.07.2006 № 152-ФЗ допускает обработку
персональных данных в исследовательских целях при условии обязательного
обезличивания. Скрипт заменяет сведения о физических лицах устойчивыми
псевдонимами, сохраняя возможность отличать разных лиц друг от друга,
но не позволяя их идентифицировать.

Наименования и ИНН юридических лиц персональными данными не являются
и сохраняются. Сведения об объекте недвижимости — адрес, площадь,
кадастровый номер — относятся к объекту, а не к лицу, и сохраняются.

Использование:
    python src/anonymize.py data/raw/source.xlsx data/raw/dataset_anonymized.xlsx
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import openpyxl

from dataset import ORG_MARKERS, _clean

# Поля, которые могут содержать сведения о физических лицах.
SENSITIVE_HINTS = [
    "правообладатель",
    "наличие прав третьих",
    "инн",
    "арендатор",
    "собственник",
]

# Поля, которые обезличиванию не подлежат ни при каких условиях.
# Наименование ОКН — исторический реквизит, закрепленный правовым актом
# о принятии объекта под государственную охрану: фамилия в составе названия
# вида «Дом Ф. Н. Челищева» или «Дача Фаберже К. Г.» относится к объекту,
# а не к живому лицу, и персональными данными не является.
PROTECTED_HINTS = [
    "наименование окн",
    "название объекта",
    "наименование объекта",
    "адрес",
    "нпа",
    "наименование видов работ",
]

# Отчества и типовые окончания фамилий помогают распознать ФИО,
# записанное без явных маркеров организационно-правовой формы.
# Полное ФИО: фамилия, имя и отчество. Однозначный признак физического лица.
FULL_FIO_PATTERN = re.compile(
    r"\b[А-ЯЁ][а-яё\-]{1,}\s+[А-ЯЁ][а-яё]{1,}\s+[А-ЯЁ][а-яё]{2,}(?:вич|вна|ична|чна)\b"
)

# Сокращенные формы. Применяются только в полях, которые по заголовку
# относятся к сведениям о лицах: в наименованиях ОКН фамилия с инициалами
# является частью исторического названия объекта, а не персональными данными.
SHORT_FIO_PATTERN = re.compile(
    r"\b[А-ЯЁ][а-яё\-]{2,}\s+[А-ЯЁ]\.\s?[А-ЯЁ]\."
    r"|\b[А-ЯЁ]\.\s?[А-ЯЁ]\.\s?[А-ЯЁ][а-яё\-]{2,}\b"
    r"|\b[А-ЯЁ][а-яё]{1,}\s+[А-ЯЁ][а-яё]{2,}(?:вич|вна|ична|чна)\b"
)

# Сокращения, совпадающие по форме с инициалами, но обозначающие место:
# «пр-кт Большой В.О.», «Петроградская сторона П.С.».
GEO_INITIALS = ("В.О.", "П.С.", "В. О.", "П. С.")

INN_PATTERN = re.compile(r"\b\d{12}\b")  # ИНН физического лица — 12 знаков


def pseudonym(value: str, salt: str) -> str:
    """
    Generates a deterministic pseudonym using a salted SHA-256 hash.

        The same value and salt always produce the same pseudonym, which makes the
        anonymization stable across runs: a record can be re-identified by its
        pseudonym without storing or revealing the original value.

        Args:
            value: The value to pseudonymize.
            salt: The salt prepended to the value before hashing.

        Returns:
            str: A string consisting of a Russian-language label for an individual
            followed by the first eight hexadecimal characters of the SHA-256
            digest of the salt and the value, encoded in UTF-8.
    """
    digest = hashlib.sha256((salt + value).encode("utf-8")).hexdigest()[:8]
    return f"физическое лицо {digest}"


def _replace_fio(text: str, pattern, salt: str) -> str:
    """
    Replace full names in text with pseudonyms.

          Every match of the pattern in the text is passed to a replacement
          callback: a match whose full text ends with any value in GEO_INITIALS
          is returned unchanged (such matches are not treated as names to
          anonymize), while all other matches are replaced with a deterministic
          pseudonym generated from the matched text and the given salt. The same
          salt therefore always produces the same pseudonym for the same name.

          Args:
              text: Text in which full names are matched and replaced.
              pattern: Regular expression pattern used to find full names; its
                  ``sub`` method is applied to the text with the replacement
                  callback.
              salt: Salt used to generate deterministic pseudonyms.

          Returns:
              str: The text with matched full names replaced by pseudonyms, except
                  for matches ending with a geographic initial.
    """
    def repl(match):
        """
        Replacement function for a regular expression substitution callback that anonymizes matched text.

            Text ending with a configured geographical initial (an abbreviation for a place name, such as a city or region) is kept unchanged so that the anonymization does not corrupt location names that must remain intact. All other matched text is replaced with a deterministic pseudonym, making the anonymization stable across runs: the same value always maps to the same pseudonym, so a record can be re-identified by its pseudonym without revealing the original value.

            Args:
                match: Regular expression match object whose full matched text is evaluated.

            Returns:
                str: The original matched text or its pseudonym.
        """
        found = match.group()
        if any(found.endswith(g) for g in GEO_INITIALS):
            return found
        return pseudonym(found, salt)
    return pattern.sub(repl, text)


def anonymize_cell(value, salt: str, short_forms: bool = True) -> tuple:
    """
    Возвращает (новое значение, было ли изменение).

          Анонимизирует содержимое ячейки: удаляет ИНН физических лиц и заменяет
          ФИО на детерминированные псевдонимы, стабильные для пары значение+соль.
          Очистка производится на строковой копии исходного значения; само
          значение не изменяется, а результат возвращается как новая строка.

          Обработка состоит из нескольких этапов. Сначала из текста удаляется ИНН
          физического лица (двенадцатизначный номер). Затем текст проходит поиск
          полных форм ФИО, который выполняется всегда. Поиск сокращенных форм ФИО
          управляется параметром short_forms и отключен (short_forms=False) в
          сплошном проходе, где заголовок колонки неизвестен: без контекста
          сокращенная форма может оказаться частью наименования объекта, и
          подменять ее небезопасно.

          Если ни один из этапов не изменил текст, выполняется дополнительная
          проверка для значений в одну строку без отчества и без маркеров
          организационно-правовой формы (ООО, ИП и т. п.): такие значения с высокой
          вероятностью являются ФИО в сокращенной записи, и каждая часть
          (разделитель — точка с запятой, запятая или перенос строки) заменяется
          своим псевдонимом. Проверка не выполняется при short_forms=False.

          Args:
              value: Значение ячейки; приводится к строке и нормализуется.
                  Пустые значения (включая None) возвращаются без изменений.
              salt: Соль для генерации псевдонимов; одна и та же соль дает один
                  и тот же псевдоним для одного и того же значения.
              short_forms: Искать сокращенные формы ФИО (по умолчанию True).

          Returns:
              Кортеж из нового значения ячейки и признака того, была ли произведена
              замена: (новое значение, True), если текст был анонимизирован, иначе
              (исходное значение, False).
    """
    text = _clean(value)
    if not text:
        return value, False

    original = text

    # ИНН физического лица состоит из двенадцати знаков, юридического — из десяти.
    text = INN_PATTERN.sub("[ИНН физического лица удален]", text)

    text = _replace_fio(text, FULL_FIO_PATTERN, salt)
    if short_forms:
        text = _replace_fio(text, SHORT_FIO_PATTERN, salt)

    if text != original:
        return text, True

    if not short_forms:
        return original, False

    # Значение без маркеров организационно-правовой формы и без отчества:
    # с высокой вероятностью ФИО в сокращенной записи.
    if ORG_MARKERS.search(original):
        return original, False
    parts = [p for p in re.split(r"[;,\n]", original) if p.strip()]
    if parts and all(len(p.split()) in (2, 3) for p in parts) and any(
        p.split()[0][:1].isupper() for p in parts
    ):
        return "; ".join(pseudonym(p.strip(), salt) for p in parts), True

    return original, False


def anonymize(source: Path, target: Path, salt: str = "nir2") -> dict:
    """
    Anonymizes personal data in an Excel workbook and saves the result.

          Headers in the first row of each worksheet are normalized to identify
          sensitive and protected columns. Sensitive columns are processed first
          with shortened name forms enabled. Columns matching protected hints are
          excluded from the residual pass unless they were classified as sensitive,
          ensuring that personal-data columns containing generic protected terms
          are still anonymized.

          A residual pass scans the remaining cells in all other columns with
          shortened name forms disabled. This catches personal data shifted out of
          its expected columns in exported rows while reducing false positives on
          object names. The modified workbook is saved after all worksheets have
          been processed.

          Args:
              source: Path to the input Excel workbook.
              target: Path where the anonymized workbook is saved.
              salt: Salt used to generate anonymization pseudonyms. Defaults to
                  nir2.

          Returns:
              dict: A report with the keys ``sheets`` and ``cells_changed``. Each
              entry in ``sheets`` contains the normalized ``columns_processed``
              and ``columns_protected`` header lists, the targeted-pass change
              count under ``cells_changed``, and the residual-pass change count
              under ``residual_pass``. The top-level ``cells_changed`` is the total
              number of changed cells across both passes and all worksheets.
    """
    workbook = openpyxl.load_workbook(source)
    report = {"sheets": {}, "cells_changed": 0}

    for worksheet in workbook.worksheets:
        header = [_clean(c.value).lower().replace("\n", " ")
                  for c in worksheet[1]]
        targets = [
            index for index, title in enumerate(header)
            if any(hint in title for hint in SENSITIVE_HINTS)
        ]
        # Защита действует только на колонки, не отнесенные к сведениям
        # о лицах: заголовок «контактные данные собственника (ФИО, адрес,
        # телефон)» содержит слово «адрес», но поле персональное.
        protected = {
            index for index, title in enumerate(header)
            if any(hint in title for hint in PROTECTED_HINTS)
            and index not in targets
        }

        # Первый проход: адресный, по полям со сведениями о лицах.
        # Здесь допустимы сокращенные формы ФИО.
        changed = 0
        for row in worksheet.iter_rows(min_row=2):
            for index in targets:
                if index >= len(row):
                    continue
                cell = row[index]
                new_value, was_changed = anonymize_cell(cell.value, salt)
                if was_changed:
                    cell.value = new_value
                    changed += 1

        # Второй проход: сплошной. Нужен потому, что в выгрузке встречаются
        # строки со смещением данных по столбцам, из-за чего адресация
        # по заголовкам пропускает часть сведений о лицах. Применяются
        # только полное ФИО и ИНН: сокращенные формы здесь дали бы ложные
        # срабатывания на наименованиях объектов.
        residual = 0
        for row in worksheet.iter_rows(min_row=2):
            for index, cell in enumerate(row):
                if index in protected or index in targets:
                    continue
                new_value, was_changed = anonymize_cell(
                    cell.value, salt, short_forms=False
                )
                if was_changed:
                    cell.value = new_value
                    residual += 1

        report["sheets"][worksheet.title] = {
            "columns_processed": [header[i] for i in targets],
            "columns_protected": [header[i] for i in sorted(protected)],
            "cells_changed": changed,
            "residual_pass": residual,
        }
        report["cells_changed"] += changed + residual

    workbook.save(target)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(1)
    result = anonymize(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"изменено ячеек: {result['cells_changed']}")
    for sheet, info in result["sheets"].items():
        print(f"  {sheet}: {info['cells_changed']} "
              f"в полях {info['columns_processed']}")
    print("\nВНИМАНИЕ: автоматическое обезличивание не заменяет проверку.")
    print("Просмотрите результат вручную перед публикацией.")
