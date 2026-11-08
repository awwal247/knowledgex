"""Spreadsheet extraction.

Reads actual cell values and formulas with openpyxl (never plain-text
conversion alone) and keeps sheet names and cell coordinates as metadata.
"""
from __future__ import annotations

import csv
import io

from . import Segment, decode_text

ROWS_PER_SEGMENT = 40
MAX_ROWS_PER_SHEET = 20000


def extract_xlsx(data: bytes, filename: str) -> list[Segment]:
    from openpyxl import load_workbook

    formulas_wb = load_workbook(io.BytesIO(data), data_only=False, read_only=False)
    values_wb = load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    segments: list[Segment] = []

    for sheet in formulas_wb.worksheets:
        values_sheet = values_wb[sheet.title]
        lines: list[str] = []
        first_row = None
        count = 0
        for row in sheet.iter_rows():
            if row[0].row > MAX_ROWS_PER_SHEET:
                break
            cells = []
            for cell in row:
                if cell.value is None:
                    continue
                shown = values_sheet[cell.coordinate].value
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cells.append(f"{cell.coordinate}: {shown if shown is not None else ''} (formula {cell.value})")
                else:
                    cells.append(f"{cell.coordinate}: {cell.value}")
            if not cells:
                continue
            if first_row is None:
                first_row = row[0].row
            lines.append(" | ".join(cells))
            count += 1
            if count >= ROWS_PER_SEGMENT:
                segments.append(_segment(lines, filename, sheet.title, first_row, row[0].row))
                lines, first_row, count = [], None, 0
        if lines:
            segments.append(_segment(lines, filename, sheet.title, first_row, sheet.max_row))
    return segments


def _segment(lines, filename, sheet, first_row, last_row) -> Segment:
    return Segment(
        text=f"Sheet {sheet}, rows {first_row}-{last_row}\n" + "\n".join(lines),
        metadata={"filename": filename, "sheet": sheet, "rows": f"{first_row}-{last_row}"},
    )


def extract_csv(data: bytes, filename: str) -> list[Segment]:
    text = decode_text(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096])
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return []
    header = rows[0]
    segments: list[Segment] = []
    for start in range(1, len(rows), ROWS_PER_SEGMENT):
        block = rows[start : start + ROWS_PER_SEGMENT]
        lines = [" | ".join(f"{h}: {v}" for h, v in zip(header, row)) for row in block]
        segments.append(
            Segment(
                text="Columns: " + ", ".join(header) + "\n" + "\n".join(lines),
                metadata={
                    "filename": filename,
                    "sheet": "csv",
                    "rows": f"{start + 1}-{start + len(block)}",
                },
            )
        )
    if len(rows) == 1:
        segments.append(Segment(text="Columns: " + ", ".join(header), metadata={"filename": filename}))
    return segments


def extract_xls(data: bytes, filename: str) -> list[Segment]:
    import pandas as pd

    sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=0)
    segments: list[Segment] = []
    for name, frame in sheets.items():
        header = [str(c) for c in frame.columns]
        for start in range(0, len(frame), ROWS_PER_SEGMENT):
            block = frame.iloc[start : start + ROWS_PER_SEGMENT]
            lines = [
                " | ".join(f"{h}: {v}" for h, v in zip(header, row))
                for row in block.itertuples(index=False)
            ]
            segments.append(
                Segment(
                    text=f"Sheet {name}\n" + "\n".join(lines),
                    metadata={"filename": filename, "sheet": str(name), "rows": f"{start + 2}-{start + len(block) + 1}"},
                )
            )
    return segments


def extract_ods(data: bytes, filename: str) -> list[Segment]:
    import pandas as pd

    sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, engine="odf")
    segments: list[Segment] = []
    for name, frame in sheets.items():
        header = [str(c) for c in frame.columns]
        for start in range(0, len(frame), ROWS_PER_SEGMENT):
            block = frame.iloc[start : start + ROWS_PER_SEGMENT]
            lines = [
                " | ".join(f"{h}: {v}" for h, v in zip(header, row))
                for row in block.itertuples(index=False)
            ]
            segments.append(
                Segment(
                    text=f"Sheet {name}\n" + "\n".join(lines),
                    metadata={"filename": filename, "sheet": str(name)},
                )
            )
    return segments
