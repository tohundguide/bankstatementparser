"""
Every statement comes out oldest line first (Karr's bankorder, 22 Nov 2026).

A newest-first file (J&K Bank's PDF prints 19 Nov at the top and 1 Nov at the
bottom) is turned over as a whole, never sorted by date, so lines on one day
keep the bank's own order. When every line is on one day, the printed balances
decide which way round it is.
"""
from app import post_process


def line(date, deposit, withdrawal, balance):
    return {'date': date, 'particulars': 'X', 'chq_ref': '', 'deposit': deposit, 'withdrawal': withdrawal, 'balance': balance}


def result(txns):
    return {'bank_name': 'Test Bank', 'bank_code': 'test', 'account_info': {}, 'transactions': txns, 'warnings': []}


def test_newest_first_is_turned_over():
    printed = [
        line('04/11/2026', '300.00', '', '50,300.00'),
        line('03/11/2026', '', '2,000.00', '50,000.00'),
        line('02/11/2026', '10,000.00', '', '52,000.00'),
        line('01/11/2026', '1,000.00', '', '42,000.00'),
    ]
    out = post_process(result(printed))['transactions']
    assert [t['date'] for t in out] == ['01/11/2026', '02/11/2026', '03/11/2026', '04/11/2026']


def test_one_day_keeps_the_banks_order_within_the_day():
    printed = [
        line('02/11/2026', '200.00', '', '10,700.00'),
        line('02/11/2026', '500.00', '', '10,500.00'),
        line('01/11/2026', '1,000.00', '', '10,000.00'),
    ]
    out = post_process(result(printed))['transactions']
    assert [t['balance'] for t in out] == ['10,000.00', '10,500.00', '10,700.00']


def test_every_line_on_one_day_the_balances_decide():
    printed = [
        line('02/11/2026', '200.00', '', '10,700.00'),
        line('02/11/2026', '500.00', '', '10,500.00'),
        line('02/11/2026', '1,000.00', '', '10,000.00'),
    ]
    out = post_process(result(printed))['transactions']
    assert [t['balance'] for t in out] == ['10,000.00', '10,500.00', '10,700.00']


def test_oldest_first_is_left_as_it_is():
    printed = [
        line('01/11/2026', '1,000.00', '', '42,000.00'),
        line('02/11/2026', '10,000.00', '', '52,000.00'),
    ]
    out = post_process(result(printed))['transactions']
    assert [t['date'] for t in out] == ['01/11/2026', '02/11/2026']
