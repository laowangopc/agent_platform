"""Structured-import boundary fixtures; authored for the coordinated test phase."""
import io
from datetime import date
import pytest
from openpyxl import Workbook
from uap_worker.common import WorkerError, digest
from uap_worker.tables import parse_table


def workbook(rows, extra=None):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    if extra:
        other = book.create_sheet('Other')
        for row in extra:
            other.append(row)
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def test_csv_precision_types_completeness_and_source_digest():
    payload = '编号,数量,长整数,高精度,日期\n00123,7,1234567890123456,0.1234567890123456,2026-10-24'.encode('utf-8')
    result = parse_table('业务.csv', payload)
    assert result['rows'] == [{'编号': '00123', '数量': 7, '长整数': '1234567890123456', '高精度': '0.1234567890123456', '日期': '2026-10-24'}]
    assert result['columns'][-1]['type'] == 'date'
    assert result['sourceDigest'] == digest(payload)
    assert result['metadata']['complete'] is True


def test_csv_exact_row_limit_and_overflow_has_no_partial_return():
    accepted = b'value\n' + b'7\n' * 10000
    assert len(parse_table('a.csv', accepted)['rows']) == 10000
    with pytest.raises(WorkerError) as error:
        parse_table('a.csv', accepted + b'8\n')
    assert error.value.code == 'TABLE_ROW_LIMIT'


@pytest.mark.parametrize('payload,code', [(b'a, a\n1,2', 'TABLE_DUPLICATE_COLUMN'), (b'a,b\n1', 'TABLE_ROW_WIDTH'), (b'a\n=SUM(1)', 'TABLE_FORMULA_DENIED'), (b'a\n+123', 'TABLE_FORMULA_DENIED'), (b'a\n@command', 'TABLE_FORMULA_DENIED'), (b'a\n-cmd', 'TABLE_FORMULA_DENIED')])
def test_csv_rejects_ambiguous_and_executable_cells(payload, code):
    with pytest.raises(WorkerError) as error:
        parse_table('a.csv', payload)
    assert error.value.code == code


def test_column_limit_and_negative_number():
    with pytest.raises(WorkerError):
        parse_table('a.csv', (','.join('c' + str(i) for i in range(257)) + '\n').encode())
    assert parse_table('a.csv', b'a\n-7')['rows'] == [{'a': -7}]


def test_xlsx_real_date_boolean_and_formula_rejection():
    parsed = parse_table('a.xlsx', workbook([['when', 'enabled'], [date(2026, 10, 24), True]]))
    assert parsed['rows'][0]['when'].startswith('2026-10-24')
    assert parsed['rows'][0]['enabled'] is True
    assert parsed['columns'][0]['type'] in {'date', 'datetime'}
    with pytest.raises(WorkerError) as error:
        parse_table('a.xlsx', workbook([['value'], ['=1+1']]))
    assert error.value.code == 'TABLE_FORMULA_DENIED'


def test_xlsx_multiple_sheets_require_explicit_selection():
    payload = workbook([['value'], [1]], [['value'], [2]])
    with pytest.raises(WorkerError) as error:
        parse_table('a.xlsx', payload)
    assert error.value.code == 'TABLE_SHEET_REQUIRED'
    assert parse_table('a.xlsx', payload, 'Other')['rows'] == [{'value': 2}]
