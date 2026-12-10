"""
PNC Bank checking statements (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixtures: invented names, figures, account numbers and merchants in the shape of a PNC Virtual
Wallet statement. Rows print no sign and no balance: the side is the section's, and the bank's own count and
total for a section sit in the right-hand column, sometimes on the end of a row line.
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from parsers.pnc_parser import PncBankParser  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402

HEAD = """Virtual Wallet Spend Statement
PNC Bank
Primary account number: 99-9999-1234
Page 1 of 2
For the period 12/15/2025 to 01/14/2026 Number of enclosures: 0
DEMO TRADER For 24-hour banking, sign-on to
PNC Bank Online Banking at pnc.com
For customer service call 1-888-PNC-BANK
"""

SPEND = """DEMO TRADER
Virtual Wallet Spend Account Summary
Account number: 99-9999-1234
Balance Summary
Beginning Deposits and Checks and other Ending
balance other additions deductions balance
1,000.00 1,525.00 310.10 2,214.90
Activity Detail
Deposits and Other Additions There were 2 Deposits and other
Date Amount Description
12/20 1,500.00 Direct Deposit DEMO PAYROLL additions totaling
$1,525.00.
01/02 25.00 Mobile Deposit
Checks and Substitute Checks
Check Amount Date Reference
number paid number
1001 200.00 12/22 012345678
Banking/Debit Card Withdrawals and Purchases There were 2 other Banking
Date Amount Description
12/18 45.10 POS Purchase DEMO GROCER Machine/Debit Card deductions
totaling $105.10.
Springfield Il
Banking/Debit Card Withdrawals and Purchases continued on next page
Virtual Wallet Spend Statement
For the period 12/15/2025 to 01/14/2026
Account Number: 99-9999-1234 - continued Page 2 of 2
Banking/Debit Card Withdrawals and Purchases - continued
Date Amount Description
01/05 60.00 1000 Debit Card Purchase DEMO FUEL
Other Deductions There was 1 Other Deduction
totaling $5.00.
Date Amount Description
01/14 5.00 Monthly Service Charge
Daily Balance Detail
Date Balance Date Balance Date Balance Date Balance
12/15 1,000.00 12/20 2,454.90 01/02 2,279.90 01/14 2,214.90
12/18 954.90 12/22 2,254.90 01/05 2,219.90
"""

RESERVE = """Virtual Wallet Reserve Account Summary
Account number: 99-9999-5678
Balance Summary
Beginning Deposits and Checks and other Ending
balance other additions deductions balance
500.00 10.00 .00 510.00
Activity Detail
Deposits and Other Additions There was 1 Deposit and Other Addition
totaling $10.00.
Date Amount Description
01/10 10.00 Online Transfer From DEMO SPEND
Daily Balance Detail
Date Balance Date Balance
12/15 500.00 01/10 510.00
"""

PNC_TEXT = HEAD + SPEND + "Member FDIC\n"


def _parse(text):
    return PncBankParser().parse(text)


def test_detects_pnc():
    assert detect_bank(PNC_TEXT) == 'pnc_bank'


def test_a_row_naming_pnc_is_not_the_bank():
    text = "DEMO BANK STATEMENT\n01/05 Online Payment To PNC Bank pnc.com 1-888-PNC-BANK 120.00 880.00\n"
    assert detect_bank(text) != 'pnc_bank'


def test_sides_years_wraps_and_proof():
    out = _parse(PNC_TEXT)
    rows = [(t['date'], t['withdrawal'], t['deposit'], t['chq_ref']) for t in out['transactions']]
    assert rows == [('18-12-2025', '45.10', '', ''), ('20-12-2025', '', '1500.00', ''),
                    ('22-12-2025', '200.00', '', '1001'), ('02-01-2026', '', '25.00', ''),
                    ('05-01-2026', '60.00', '', ''), ('14-01-2026', '5.00', '', '')]
    grocer = out['transactions'][0]
    assert grocer['particulars'] == 'POS Purchase DEMO GROCER Springfield Il'   # right column left out
    assert grocer['balance'] == '954.90'                                        # the bank's daily balance
    assert out['transactions'][1]['particulars'] == 'Direct Deposit DEMO PAYROLL'
    assert out['account_info']['opening_balance'] == '1000.00'
    assert out['account_info']['closing_balance'] == '2214.90'
    assert out['period'] == '15-12-2025 to 14-01-2026'
    assert out['warnings'] == []
    for k in ('closing', 'credits', 'debits', 'section_totals', 'section_counts', 'daily_balances'):
        assert k in out['proof'], k


def test_a_missing_row_is_said():
    out = _parse(PNC_TEXT.replace('01/05 60.00 1000 Debit Card Purchase DEMO FUEL\n', ''))
    keys = {w.split(':')[1] for w in out['warnings'] if w.startswith('PNC_DOES_NOT_TIE:')}
    assert {'closing', 'debits', 'section_totals', 'section_counts', 'daily_balances'} <= keys


def test_an_unreadable_line_with_money_is_said():
    out = _parse(PNC_TEXT.replace('01/14 5.00 Monthly', '01/14 FEE 5.00 Monthly'))
    assert any('could not be read as a row: 01/14' in w for w in out['warnings'])


def test_two_accounts_are_each_proved_and_said():
    out = _parse(HEAD + SPEND + RESERVE)
    assert len(out['transactions']) == 7
    assert out['account_info']['opening_balance'] == '1500.00'
    assert out['account_info']['closing_balance'] == '2724.90'
    assert [w for w in out['warnings'] if not w.startswith('PNC_MANY_ACCOUNTS:2')] == []


def _post(text):
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(text.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    return res.status_code, res.get_json()


def test_through_the_api_says_complete():
    status, body = _post(PNC_TEXT)
    assert status == 200, body
    assert body['column_map'] == {'reader': 'bank', 'bank_code': 'pnc_bank'}
    assert len(body['transactions']) == 6
    v = body['verification']
    assert v['complete'] is True, v
    assert 'closing' in {c['check'] for c in v['completeness']}
