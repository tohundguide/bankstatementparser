"""
2.7.0: a statement that prints a day without its year ('Oct 1') and a balance on the last row
of a day only, as many US banks do. It is read only when every stretch between two printed
balances adds up and the opening and closing it comes to are printed on the page.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from synth_pdf import pdf_bytes, right  # noqa: E402
from extractors.text_extractor import extract_text_info  # noqa: E402
from parsers.table_reader import _printed_ending, _printed_period, read_table  # noqa: E402

ROWS = [  # (day, words, signed amount, balance or '')
    ('Oct 1', 'WIRE OUT SAMPLE SUPPLY', '-300.00', ''), ('Oct 1', 'WIRE FEE', '-30.00', '4,670.00'),
    ('Oct 2', 'DEPOSIT COUNTER', '1,200.00', '5,870.00'), ('Oct 5', 'CHECK 1042', '-850.00', ''),
    ('Oct 5', 'CARD STATIONERY', '-20.50', '4,999.50'), ('Oct 9', 'ACH PAYROLL', '-999.50', '4,000.00'),
]


def read(tmp_path, rows=ROWS, opening='5,000.00', closing='4,000.00', period='October 1, 2026 to October 31, 2026', balance_x=700):
    items = [(40, 560, 'SAMPLE BANK')]
    if period:
        items.append((40, 540, 'Statement period ' + period))
    if opening:
        items.append((40, 525, 'Beginning balance $' + opening))
    if closing:
        items.append((40, 510, 'Ending balance $' + closing))
    y = 480
    items += [(40, y, 'Date'), (130, y, 'Description'), right(560, 'Amount', y), right(balance_x, 'Balance', y)]
    for day, words, amount, balance in rows:
        y -= 16
        items += [(40, y, day), (130, y, words), right(560, amount, y)]
        if balance:
            items.append(right(balance_x, balance, y))
    path = tmp_path / 's.pdf'
    path.write_bytes(pdf_bytes([items]))
    text, _info = extract_text_info(str(path), '.pdf')
    return read_table(str(path), raw_text=text)


def changed(i, **new):
    rows = [dict(zip(('day', 'words', 'amount', 'balance'), r)) for r in ROWS]
    rows[i].update(new)
    return [tuple(r.values()) for r in rows]


def test_a_day_without_its_year_and_a_balance_a_day(tmp_path):
    r = read(tmp_path)
    assert r is not None
    assert [(t['date'], t['withdrawal'], t['deposit'], t['balance']) for t in r['transactions']] == [
        ('01-10-2026', '300.00', '', ''), ('01-10-2026', '30.00', '', '4,670.00'), ('02-10-2026', '', '1,200.00', '5,870.00'),
        ('05-10-2026', '850.00', '', ''), ('05-10-2026', '20.50', '', '4,999.50'), ('09-10-2026', '999.50', '', '4,000.00')]
    assert r['transactions'][3]['particulars'] == 'CHECK 1042'
    assert r['account_info']['opening_balance'] == '5000.00' and r['account_info']['closing_balance'] == '4,000.00'


def test_the_last_rows_without_a_balance_are_held_by_the_printed_closing(tmp_path):
    rows = ROWS + [('Oct 12', 'CARD LUNCH', '-25.00', '')]
    r = read(tmp_path, rows, closing='3,975.00')
    assert r['account_info']['closing_balance'] == '3975.00' and r['transactions'][-1]['balance'] == ''
    assert read(tmp_path, rows, closing='3,957.00') is None
    assert read(tmp_path, rows, closing=None) is None


def test_the_year_turns_inside_the_period(tmp_path):
    rows = [(d, *r[1:]) for d, r in zip(('Dec 30', 'Dec 30', 'Dec 31', 'Jan 2', 'Jan 2', 'Jan 5'), ROWS)]
    r = read(tmp_path, rows, period='December 28, 2026 to January 27, 2027')
    assert [t['date'] for t in r['transactions']][::2] == ['30-12-2026', '31-12-2026', '02-01-2027']


def test_the_last_rows_lost_are_read_and_said_to_be_missing(tmp_path):
    from completeness import add_parser_proof, completeness_warning
    said = lambda r: add_parser_proof({'complete': None, 'checks': []}, r['proof'])  # noqa: E731
    assert said(read(tmp_path))['complete'] is True
    short = said(read(tmp_path, ROWS[:-1]))
    assert short['complete'] is False
    assert 'closing balance is 4,000.00; the last row read ends at 4,999.50' in completeness_warning(short)
    none = read(tmp_path, closing=None)
    assert 'proof' not in none and 'prints no ending balance' in none['warnings'][-1]


@pytest.mark.parametrize('text,want', [
    ('Ending balance $12,635.84', 12635.84), ('Ending balance: -$20.00', -20.0),
    ('Beginning balance Money in Money out Ending balance\n$15,001.80 $4,950.00 -$7,315.96 $12,635.84', 12635.84),
    ('Ending balance Beginning balance\n1.00 2.00', None), ('Ending balance\nOct 1 FEE 3.00 4.00', None), ('', None)])
def test_what_the_page_says_it_ends_at(text, want):
    assert _printed_ending(text) == want


# What must stay unread: never a guess.

@pytest.mark.parametrize('i', range(len(ROWS)))
def test_one_misread_amount_anywhere_is_no_read(tmp_path, i):
    assert read(tmp_path, changed(i, amount='-77.77')) is None


@pytest.mark.parametrize('i', range(len(ROWS) - 1))
def test_a_lost_row_anywhere_is_no_read(tmp_path, i):
    assert read(tmp_path, ROWS[:i] + ROWS[i + 1:]) is None


@pytest.mark.parametrize('why', [{'opening': None}, {'opening': '5,100.00'}, {'period': None},
                                 {'period': 'November 1, 2026 to November 30, 2026'}])
def test_no_opening_or_no_period_to_hold_it_is_no_read(tmp_path, why):
    assert read(tmp_path, **why) is None


def test_fewer_than_three_printed_balances_is_no_read(tmp_path):
    rows = [(d, w, a, b if i in (1, 5) else '') for i, (d, w, a, b) in enumerate(ROWS)]
    assert read(tmp_path, rows) is None


def test_a_lone_figure_under_the_balance_heading_is_no_amount(tmp_path):
    assert read(tmp_path, balance_x=566) is None


def test_two_periods_that_differ_are_no_period():
    a, b = 'Oct 1, 2026 to Oct 31, 2026', '1 November 2026 - 30 November 2026'
    assert _printed_period(a) and _printed_period(b)
    assert _printed_period(a + ' ' + b) is None
