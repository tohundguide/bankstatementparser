"""
Truist Bank deposit statements (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixtures: invented names, figures, account numbers and merchants in the shape of a Truist checking
statement. Rows print no sign and no balance: the side is the section's, and each section ends with the
bank's own "Total ... = $X" line.
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402
from parsers.truist_parser import TruistBankParser  # noqa: E402

HEAD = """TRUIST
DEMO TRADER
1 DEMO ROAD
Your account statement Contact us
For 01/09/2026 (844) 4TRUIST or Truist.com
"""

CHECKING = """TRUIST ONE CHECKING 9999991234
Account summary
Your previous balance as of 12/10/2025 $1,000.00
Checks - 245.00
Other withdrawals, debits and service charges - 65.10
Deposits, credits and interest + 1,525.00
Your new balance as of 01/09/2026 = $2,214.90
Checks
DATE CHECK # AMOUNT($) DATE CHECK # AMOUNT($)
12/22 *1001 200.00 01/03 1002 45.00
Total checks = $245.00
Other withdrawals, debits and service charges
DATE DESCRIPTION AMOUNT($)
12/18 DEBIT CARD PURCHASE DEMO GROCER 12-17
SPRINGFIELD IL 45.10
PAGE 1 OF 2
TRUIST ONE CHECKING 9999991234 (continued)
Other withdrawals, debits and service charges (continued)
DATE DESCRIPTION AMOUNT($)
01/05 DEBIT CARD PURCHASE DEMO FUEL 01-04 15.00
01/09 MAINTENANCE FEE 5.00
Total other withdrawals, debits and service charges = $65.10
Deposits, credits and interest
DATE DESCRIPTION AMOUNT($)
12/20 PAYROLL DEMO EMPLOYER 1,500.00
01/02 MOBILE DEPOSIT 25.00
Total deposits, credits and interest = $1,525.00
PAGE 2 OF 2
"""

SAVINGS = """TRUIST ONE SAVINGS 9999995678
Account summary
Your previous balance as of 12/10/2025 $500.00
Other withdrawals, debits and service charges - 0.00
Deposits, credits and interest + 10.00
Your new balance as of 01/09/2026 = $510.00
Deposits, credits and interest
DATE DESCRIPTION AMOUNT($)
01/09 INTEREST PAYMENT 10.00
Total deposits, credits and interest = $10.00
"""

TRUIST_TEXT = HEAD + CHECKING + "Member FDIC\n"


def _parse(text):
    return TruistBankParser().parse(text)


def test_detects_truist():
    assert detect_bank(TRUIST_TEXT) == 'truist_bank'


def test_a_row_naming_truist_is_not_the_bank():
    text = "DEMO BANK STATEMENT\n01/05 TRUIST APP TRANSFER Truist.com 120.00 880.00\n"
    assert detect_bank(text) != 'truist_bank'


def test_sides_years_checks_wraps_and_proof():
    out = _parse(TRUIST_TEXT)
    rows = [(t['date'], t['withdrawal'], t['deposit'], t['chq_ref']) for t in out['transactions']]
    assert rows == [('18-12-2025', '45.10', '', ''), ('20-12-2025', '', '1500.00', ''),
                    ('22-12-2025', '200.00', '', '1001'), ('02-01-2026', '', '25.00', ''),
                    ('03-01-2026', '45.00', '', '1002'), ('05-01-2026', '15.00', '', ''),
                    ('09-01-2026', '5.00', '', '')]
    assert out['transactions'][0]['particulars'] == 'DEBIT CARD PURCHASE DEMO GROCER 12-17 SPRINGFIELD IL'
    assert out['account_info']['account_number'] == '9999991234'
    assert out['account_info']['opening_balance'] == '1000.00'
    assert out['account_info']['closing_balance'] == '2214.90'
    assert out['period'] == '10-12-2025 to 09-01-2026'
    assert out['warnings'] == []
    for k in ('closing', 'credits', 'debits', 'section_totals'):
        assert k in out['proof'], k


def test_a_negative_previous_balance_is_read():
    text = TRUIST_TEXT.replace('$1,000.00', '$ - 1,000.00').replace('= $2,214.90', '= $214.90')
    out = _parse(text)
    assert out['account_info']['opening_balance'] == '-1000.00'
    assert out['warnings'] == []


def test_a_missing_row_is_said():
    out = _parse(TRUIST_TEXT.replace('01/05 DEBIT CARD PURCHASE DEMO FUEL 01-04 15.00\n', ''))
    keys = {w.split(':')[1] for w in out['warnings'] if w.startswith('TRUIST_DOES_NOT_TIE:')}
    assert {'closing', 'debits', 'section_totals'} <= keys


def test_an_unreadable_line_with_money_is_said():
    out = _parse(TRUIST_TEXT.replace('01/09 MAINTENANCE FEE 5.00', '01/09 MAINTENANCE FEE 5.00 CR'))
    assert any('could not be read as a row: 01/09' in w for w in out['warnings'])


def test_two_accounts_are_each_read_and_said():
    out = _parse(HEAD + CHECKING + SAVINGS)
    assert len(out['transactions']) == 8
    assert out['account_info']['opening_balance'] == '1500.00'
    assert out['account_info']['closing_balance'] == '2724.90'
    assert [w for w in out['warnings'] if not w.startswith('TRUIST_MANY_ACCOUNTS:2')] == []


def _post(text):
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(text.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    return res.status_code, res.get_json()


def test_through_the_api_says_complete():
    status, body = _post(TRUIST_TEXT)
    assert status == 200, body
    assert body['column_map'] == {'reader': 'bank', 'bank_code': 'truist_bank'}
    assert len(body['transactions']) == 7
    v = body['verification']
    assert v['complete'] is True, v
    assert 'closing' in {c['check'] for c in v['completeness']}
