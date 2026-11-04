"""Bounded structured CSV/XLSX ingestion; no formulas or implicit truncation."""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime, time
from pathlib import Path
from openpyxl import load_workbook
from .common import WorkerError, digest
from .documents import MAX_BYTES, _zip_guard

MAX_ROWS = 10000
MAX_COLUMNS = 256
NUMERIC = re.compile(r'-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?\Z')


def _value(value, csv_value=False):
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        raise WorkerError('TABLE_VALUE_INVALID', 'Non-finite numeric cells are unsupported', 422)
    if isinstance(value, str):
        if len(value) > 32767:
            raise WorkerError('TABLE_CELL_LIMIT', 'Cell text exceeds 32767 characters', 413)
        stripped = value.lstrip()
        if stripped.startswith(('=', '+', '@')) or (stripped.startswith('-') and not NUMERIC.fullmatch(stripped)):
            raise WorkerError('TABLE_FORMULA_DENIED', 'Formula-like text is not accepted in structured imports', 422)
        if csv_value and NUMERIC.fullmatch(value):
            if '.' not in value and 'e' not in value.lower():
                return int(value) if len(value.lstrip('-')) <= 15 else value
            # Preserve high-precision decimal strings rather than silently rounding.
            if len(re.sub(r'[^0-9]', '', value)) <= 15:
                parsed = float(value)
                if math.isfinite(parsed):
                    return parsed
        return value
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 9007199254740991:
        return str(value)
    if not isinstance(value, (bool, int, float)):
        raise WorkerError('TABLE_VALUE_INVALID', 'Unsupported cell value type', 422)
    return value


def _kind(value, original=None):
    if value is None:
        return 'null'
    if isinstance(original, datetime):
        return 'datetime'
    if isinstance(original, date):
        return 'date'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, int):
        return 'integer'
    if isinstance(value, float):
        return 'number'
    if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        try:
            date.fromisoformat(value)
            return 'date'
        except ValueError:
            pass
    return 'string'


def parse_table(filename: str, payload: bytes, sheet: str | None = None) -> dict:
    if len(payload) > MAX_BYTES:
        raise WorkerError('TABLE_SIZE_LIMIT', 'Table file must be at most 20 MB', 413)
    ext = Path(filename).suffix.lower()
    book = None
    sheets = []
    selected = None
    try:
        if ext == '.csv':
            if sheet:
                raise WorkerError('TABLE_SHEET_INVALID', 'CSV has no worksheet selector', 422)
            source = csv.reader(io.StringIO(payload.decode('utf-8-sig'), newline=''), strict=True)
            raw_rows = ((list(row), list(row)) for row in source)
        elif ext == '.xlsx':
            _zip_guard(payload)
            book = load_workbook(io.BytesIO(payload), read_only=True, data_only=False, keep_links=False)
            sheets = book.sheetnames
            if len(sheets) > 64:
                raise WorkerError('TABLE_SHEET_LIMIT', 'Workbook exceeds 64 worksheets', 413)
            candidates = [s for s in book.worksheets if next(s.iter_rows(min_row=1, max_row=1, values_only=True), ()) and any(v is not None for v in next(s.iter_rows(min_row=1, max_row=1, values_only=True), ()))]
            if sheet:
                if sheet not in sheets:
                    raise WorkerError('TABLE_SHEET_INVALID', 'Selected worksheet does not exist', 422)
                selected = book[sheet]
            elif len(candidates) == 1:
                selected = candidates[0]
            else:
                raise WorkerError('TABLE_SHEET_REQUIRED', 'Workbook needs exactly one nonempty header sheet or an explicit sheet name', 422)
            if selected.max_column and selected.max_column > MAX_COLUMNS:
                raise WorkerError('TABLE_COLUMN_LIMIT', 'Worksheet exceeds 256 columns', 413)
            def rows():
                for cells in selected.iter_rows():
                    if any(cell.data_type == 'f' for cell in cells):
                        raise WorkerError('TABLE_FORMULA_DENIED', 'Workbook formulas are not accepted in structured imports', 422)
                    if any(cell.data_type == 'e' for cell in cells):
                        raise WorkerError('TABLE_CELL_ERROR', 'Workbook contains an error cell', 422)
                    values = [cell.value for cell in cells]
                    yield values, values
            raw_rows = rows()
        else:
            raise WorkerError('TABLE_FORMAT_UNSUPPORTED', 'Structured tables support UTF-8 CSV and XLSX', 415)
        header, _ = next(raw_rows, ([], []))
        if not header or len(header) > MAX_COLUMNS:
            raise WorkerError('TABLE_HEADER_INVALID', 'Table needs 1..256 header columns', 422)
        if any(not isinstance(v, str) or not v.strip() or len(v.strip()) > 128 for v in header):
            raise WorkerError('TABLE_HEADER_INVALID', 'Column names must be nonempty text of at most 128 characters', 422)
        names = [v.strip() for v in header]
        if len(set(names)) != len(names):
            raise WorkerError('TABLE_DUPLICATE_COLUMN', 'Column names must be unique after trimming', 422)
        for name in names:
            _value(name)
        output, kinds = [], [set() for _ in names]
        for index, (row, originals) in enumerate(raw_rows):
            if index >= MAX_ROWS:
                raise WorkerError('TABLE_ROW_LIMIT', 'Table exceeds 10000 data rows; no partial table is returned', 413)
            if len(row) != len(names):
                raise WorkerError('TABLE_ROW_WIDTH', 'Every data row must match the header width', 422)
            values = [_value(value, ext == '.csv') for value in row]
            if all(value is None for value in values):
                continue
            output.append(dict(zip(names, values)))
            for column, value in enumerate(values):
                if value is not None:
                    kinds[column].add(_kind(value, originals[column]))
        columns = []
        for name, types in zip(names, kinds):
            kind = next(iter(types)) if len(types) == 1 else ('number' if types and types.issubset({'integer', 'number'}) else 'string' if types else 'null')
            columns.append({'name': name, 'type': kind, 'observedTypes': sorted(types)})
        return {'columns': columns, 'rows': output, 'sourceDigest': digest(payload), 'metadata': {'filename': Path(filename).name, 'format': ext[1:], 'rowCount': len(output), 'columnCount': len(names), 'sheet': selected.title if selected is not None else None, 'sheets': sheets, 'complete': True, 'warnings': ['CSV preserves leading-zero identifiers and high-precision decimals as text; dates use ISO text and typed columns.'] if ext == '.csv' else []}}
    except WorkerError:
        raise
    except Exception as exc:
        raise WorkerError('TABLE_INVALID', 'Table could not be parsed; CSV must be UTF-8 and Office input must be a valid unencrypted XLSX', 422) from exc
    finally:
        if book is not None:
            book.close()
