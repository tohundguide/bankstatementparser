"""
Capital One 360 bank statements (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixtures: invented names, figures, account numbers and merchants in the shape of a Capital One 360
statement. Every row prints Credit/Debit, a signed amount and the balance after it.
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from parsers.capitalone_parser import CapitalOneBankParser  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402

CAPONE_TEXT = """DEMO TRADER
STATEMENT PERIOD
Here's your December 2025 bank statement.
Dec 15, 2025 - Jan 14, 2026
ACCOUNT NAME Dec 15 Jan 14 THIS PERIOD
360 Checking...1234 $2,000.00 $1,580.50 ITEM FEES THIS PERIOD
All Accounts $2,000.00 $1,580.50
360 Checking - 99990001234
Page 1 of 3
capitalone.com 1-800-000-0000
DEMO TRADER STATEMENT PERIOD
Dec 15, 2025 - Jan 14, 2026
DATE DESCRIPTION CATEGORY AMOUNT BALANCE
Dec 15 Opening Balance $2,000.00
Dec 18 Deposit from DEMO PAYROLL CO Credit + $1,250.00 $3,250.00
Dec 22 Debit Card Purchase - DEMO GROCER Debit - $86.40 $3,163.60
Dec 30 Withdrawal from DEMO LANDLORD LLC RENT Debit - $1,500.00 $1,663.60
Jan 5 Zelle money sent to DEMO FRIEND for dinner Debit - $83.20 $1,580.40
split
Page 2 of 3
capitalone.com 1-800-000-0000
DEMO TRADER STATEMENT PERIOD
Dec 15, 2025 - Jan 14, 2026
DATE DESCRIPTION CATEGORY AMOUNT BALANCE
Jan 14 Monthly Interest Paid Credit + $0.10 $1,580.50
Jan 14 Closing Balance $1,580.50
Page 3 of 3
"""


def test_detects_capital_one():
    assert detect_bank(CAPONE_TEXT) == 'capital_one_bank'


def test_a_row_naming_capital_one_is_not_the_bank():
    other = "Statement\n01/05 CAPITAL ONE CRCARDPMT 250.00 1,000.00\ncapitalone.com\n"
    assert not CapitalOneBankParser().can_parse(other)


def test_signs_years_and_proof():
    out = CapitalOneBankParser().parse(CAPONE_TEXT)
    t = out['transactions']
    assert len(t) == 5
    assert t[0]['date'] == '18-12-2025' and t[0]['deposit'] == '1250.00' and t[0]['withdrawal'] == ''
    assert t[1]['withdrawal'] == '86.40'
    # a description that ran over two lines is one row, and January rows land in the next year
    assert t[3]['date'] == '05-01-2026' and t[3]['particulars'].endswith('for dinner split')
    assert t[4]['date'] == '14-01-2026' and t[4]['balance'] == '1580.50'
    assert out['period'] == '15-12-2025 to 14-01-2026'
    assert out['account_info']['account_number'] == '99990001234'
    assert out['warnings'] == [], out['warnings']
    p = out['proof']
    assert p['closing'] == {'read': 1580.5, 'printed': 1580.5}
    assert p['balance_chain'] == {'read': 0, 'printed': 0}
    assert p['summary_opening']['printed'] == 2000.0 and p['summary_closing']['printed'] == 1580.5


def test_a_missing_row_is_said():
    short = CAPONE_TEXT.replace("Dec 22 Debit Card Purchase - DEMO GROCER Debit - $86.40 $3,163.60\n", "")
    w = CapitalOneBankParser().parse(short)['warnings']
    assert any(x.startswith('CAPONE_DOES_NOT_TIE:closing') for x in w)
    assert any(x.startswith('CAPONE_DOES_NOT_TIE:balance_chain') for x in w)


def test_an_unreadable_dated_line_is_said():
    bad = CAPONE_TEXT.replace("Debit - $86.40 $3,163.60", "Debit $86.40 3163.60 X")
    out = CapitalOneBankParser().parse(bad)
    assert any('could not be read as a row' in x for x in out['warnings'])


def test_two_accounts_are_each_proved_and_said():
    two = CAPONE_TEXT.replace(
        "Jan 14 Closing Balance $1,580.50\n",
        "Jan 14 Closing Balance $1,580.50\nDATE DESCRIPTION CATEGORY AMOUNT BALANCE\n"
        "Dec 15 Opening Balance $500.00\nJan 14 Monthly Interest Paid Credit + $1.25 $501.25\n"
        "Jan 14 Closing Balance $501.25\n").replace(
        "All Accounts $2,000.00 $1,580.50", "All Accounts $2,500.00 $2,081.75")
    out = CapitalOneBankParser().parse(two)
    assert len(out['transactions']) == 6
    assert out['proof']['balance_chain'] == {'read': 0, 'printed': 0}
    assert out['proof']['closing'] == {'read': 2081.75, 'printed': 2081.75}
    assert [w for w in out['warnings'] if not w.startswith('CAPONE_MANY_ACCOUNTS:2')] == []


def _post(text):
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(text.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    return res.status_code, res.get_json()


def test_through_the_api_says_complete():
    status, body = _post(CAPONE_TEXT)
    assert status == 200, body
    assert body['column_map'] == {'reader': 'bank', 'bank_code': 'capital_one_bank'}
    assert len(body['transactions']) == 5
    v = body['verification']
    assert v['complete'] is True, v
    assert 'closing' in {c['check'] for c in v['completeness']}
