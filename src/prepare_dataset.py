"""Подготовка датасета к публикации.

Отбирает из исходной выгрузки листы и колонки, относящиеся к предмету
работы, и отдельно фиксирует перечень полей, не заполненных ни по одному
объекту. Пустые поля не удаляются молча: их состав — самостоятельный
результат раздела 3, показывающий, какая часть предусмотренной структуры
данных фактически не ведется.

Использование:
    python src/prepare_dataset.py data/raw/dataset_anonymized.xlsx \\
        data/raw/dataset.xlsx
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import openpyxl

from dataset import _clean, _is_empty

# Листы, относящиеся к предмету работы.
# «Неуды» — реестровая выгрузка органа охраны, основа раздела 3.
# «Наследие Дом РФ» — сведения, раскрываемые в ЕИСЖС, второй источник.
# Прочие листы содержат единичные записи и для выводов недостаточны.
KEEP_SHEETS = {
    "Неуды": "registry",
    "Наследие Дом РФ": "eiszhs",
}

# Поля, сохраняемые независимо от заполненности: они входят в состав
# минимально необходимых либо используются при контроле качества данных.
ALWAYS_KEEP = [
    "№ ЕГРОКН",
    "ЕГРОКН",
    "Уникальный номер ОКН",
    "Наименование ОКН",
    "Название объекта для портала",
]


def column_stats(worksheet) -> tuple:
    """
    Extracts cleaned column headers, non-empty data rows, and column fill statistics from a worksheet.

        Row 1 is treated as the header. Rows are read starting from row 2 so that
        per-column fill counts can be compared against the header titles.

        Args:
            worksheet: The worksheet to read the header row and data rows from.

        Returns:
            tuple: A tuple of (header, rows, filled).
                header is the list of cleaned column titles with newlines replaced
                by spaces; an empty title marks a column excluded from the fill
                statistics.
                rows contains the data rows starting from row 2 that have at least
                one non-empty value, as tuples of raw cell values.
                filled contains (index, title, count) tuples only for columns with
                non-empty titles, where count is the number of rows in which that
                column's cell is non-empty.
    """
    header = [
        _clean(c.value).replace("\n", " ") if c.value else ""
        for c in worksheet[1]
    ]
    rows = [r for r in worksheet.iter_rows(min_row=2, values_only=True)
            if any(not _is_empty(v) for v in r)]
    filled = []
    for index, title in enumerate(header):
        if not title:
            continue
        count = sum(
            1 for r in rows
            if index < len(r) and not _is_empty(r[index])
        )
        filled.append((index, title, count))
    return header, rows, filled


def prepare(source: Path, target: Path, report_path: Path) -> dict:
    """
    Prepares a cleaned workbook copy and a report of fully empty fields.

            Reads the workbook at the given source path, keeps only sheets listed in KEEP_SHEETS, drops columns that are completely empty (unless their title matches one of ALWAYS_KEEP), and writes the remaining header row and data rows to a new workbook saved at the given target path. Additionally, writes a semicolon-delimited CSV report listing each empty field with its sheet name.

            Sheets not listed in KEEP_SHEETS are skipped entirely and recorded in the summary. Empty columns whose title contains any of the ALWAYS_KEEP substrings are kept even when no cell is filled, so structurally important fields are never lost. The saved workbook is rewritten sheet by sheet, keeping only the retained columns; rows are copied as raw values, with missing trailing cells padded as None. The CSV report is written with UTF-8 BOM (utf-8-sig) so spreadsheet applications open Cyrillic headers ("Лист" and "Поле, не заполненное ни по одному объекту") correctly.

            Args:
                source: Path of the input workbook to read.
                target: Path where the cleaned workbook will be saved.
                report_path: Path where the CSV report of empty fields will be written.

            Returns:
                A dictionary summarizing the operation. Contains a "sheets" mapping of kept sheet names to per-sheet row and column statistics ("rows", "columns_total", "columns_kept", "columns_empty"), an "empty_fields" list of entries with "sheet" and "field" keys for each dropped empty column, and an optional "dropped_sheets" list naming the sheets that were skipped. The "dropped_sheets" key appears only when at least one sheet was skipped.
    """
    source_book = openpyxl.load_workbook(source, data_only=True)
    target_book = openpyxl.Workbook()
    target_book.remove(target_book.active)

    summary = {"sheets": {}, "empty_fields": []}

    for name in source_book.sheetnames:
        if name not in KEEP_SHEETS:
            summary.setdefault("dropped_sheets", []).append(name)
            continue

        worksheet = source_book[name]
        header, rows, filled = column_stats(worksheet)
        total = len(rows)

        keep, drop = [], []
        for index, title, count in filled:
            if count > 0 or any(k in title for k in ALWAYS_KEEP):
                keep.append((index, title))
            else:
                drop.append(title)
                summary["empty_fields"].append({"sheet": name, "field": title})

        new_sheet = target_book.create_sheet(name)
        new_sheet.append([title for _, title in keep])
        for row in rows:
            new_sheet.append([
                row[index] if index < len(row) else None for index, _ in keep
            ])

        summary["sheets"][name] = {
            "rows": total,
            "columns_total": len(filled),
            "columns_kept": len(keep),
            "columns_empty": len(drop),
        }

    target_book.save(target)

    with open(report_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(["Лист", "Поле, не заполненное ни по одному объекту"])
        for item in summary["empty_fields"]:
            writer.writerow([item["sheet"], item["field"]])

    return summary


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(1)

    root = Path(__file__).resolve().parent.parent
    results = root / "results"
    results.mkdir(exist_ok=True)

    result = prepare(
        Path(sys.argv[1]), Path(sys.argv[2]), results / "empty_fields.csv"
    )

    for sheet, info in result["sheets"].items():
        print(f"{sheet}: строк {info['rows']}, "
              f"колонок сохранено {info['columns_kept']} "
              f"из {info['columns_total']}, "
              f"пустых исключено {info['columns_empty']}")
    if result.get("dropped_sheets"):
        print(f"исключены листы: {', '.join(result['dropped_sheets'])}")
    print(f"перечень пустых полей: {results / 'empty_fields.csv'}")
