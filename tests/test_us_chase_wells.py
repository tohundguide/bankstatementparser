"""
Chase and Wells Fargo checking statements (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixtures: invented names, figures, account numbers and merchants in the shape of the two banks'
checking statements. Chase prints a signed amount and the balance on every row; Wells Fargo prints the
amount with no sign and the balance only on a day's last row, so its reader takes the side from the
printed balances and proves it against the summary and the Totals line.
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from parsers.chase_parser import ChaseBankParser  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402
from parsers.wellsfargo_parser import WellsFargoBankParser  # noqa: E402

CHASE_TEXT = """December 15, 2025 through January 14, 2026
Account Number: 000000000012345
JPMorgan Chase Bank, N.A.
Web site: Chase.com
DEMO TRADER
Chase Total Checking
CHECKING SUMMARY
INSTANCES AMOUNT
Beginning Balance $1,000.00
Deposits and Additions 2 2,500.00
ATM & Debit Card Withdrawals 2 -126.51
Electronic Withdrawals 1 -300.00
Fees 1 -12.00
Ending Balance 6 $3,061.49
TRANSACTION DETAIL
DATE DESCRIPTION AMOUNT BALANCE
Beginning Balance $1,000.00
12/18 Card Purchase 12/17 Demo Hardware Springfield IL Card -26.51 973.49
1234
12/31 Demo Payroll Inc Payroll PPD ID: 1111111111 2,000.00 2,973.49
Page 1 of 2
December 15, 2025 through January 14, 2026
Account Number: 000000000012345
TRANSACTION DETAIL
(continued)
DATE DESCRIPTION AMOUNT BALANCE
01/02 Online Transfer To Chk ...0001 Transaction#: 22222222222 -300.00 2,673.49
01/05 Zelle Payment From Demo Client Abc123 500.00 3,173.49
01/09 Card Purchase 01/08 Demo Grocer Springfield IL Card 1234 -100.00 3,073.49
01/14 Monthly Service Fee -12.00 3,061.49
Ending Balance $3,061.49
Page 2 of 2
"""

WELLS_TEXT = """Wells Fargo Everyday Checking
January 9, 2026 Page 1 of 3
Online: wellsfargo.com
Write: Wells Fargo Bank, N.A. (000)
Statement period activity summary Account number: 0000012345
Beginning balance on 12/8 $500.00 DEMO TRADER
Deposits/Additions 1,250.00
Withdrawals/Subtractions - 840.00
Ending balance on 1/9 $910.00
January 9, 2026 Page 2 of 3
Transaction history
Check Deposits/ Withdrawals/ Ending daily
Date Number Description Additions Subtractions balance
12/8 Purchase authorized on 12/07 Demo Fuel Springfield TX 40.00 460.00
P000000000000001 Card 0001
12/12 Zelle From Demo Client on 12/12 Ref # Demo1234Ab 1,000.00
12/12 Zelle to Demo Landlord on 12/12 Ref #Demo5678Cd 600.00 860.00
12/30 Card Final Credit 000000000 250.00
12/30 ATM Withdrawal authorized on 12/30 Demo St Springfield 190.00 920.00
TX 0000000 ATM ID 0000D Card 0001
1/9 Monthly Service Fee 10.00 910.00
Ending balance on 1/9 910.00
Totals $1,250.00 $840.00
"""


def test_detection():
    assert detect_bank(CHASE_TEXT) == 'chase_bank'
    assert detect_bank(WELLS_TEXT) == 'wells_fargo_bank'


def test_a_row_naming_the_bank_is_not_the_bank():
    other = "Statement\n01/02 PAYMENT TO JPMORGAN CHASE BANK, N.A. CHASE.COM 100.00\n" \
            "01/03 WELLS FARGO BANK, N.A. WELLSFARGO.COM TRANSFER 50.00\n"
    assert not ChaseBankParser.can_parse(other)
    assert not WellsFargoBankParser.can_parse(other)


def test_chase_rows_signs_years_and_proof():
    r = ChaseBankParser().parse(CHASE_TEXT)
    tx = r['transactions']
    assert len(tx) == 6 and r['warnings'] == []
    assert tx[0]['date'] == '18-12-2025' and tx[0]['withdrawal'] == '26.51' and tx[0]['particulars'].endswith('1234')
    assert tx[1]['deposit'] == '2000.00' and tx[1]['chq_ref'] == '1111111111'
    assert tx[2]['date'] == '02-01-2026' and tx[2]['balance'] == '2673.49'
    assert r['account_info']['opening_balance'] == '1000.00' and r['account_info']['closing_balance'] == '3061.49'
    assert r['period'] == '15-12-2025 to 14-01-2026'
    assert r['proof']['credits'] == {'read': 2500.0, 'printed': 2500.0}
    assert r['proof']['debits'] == {'read': 438.51, 'printed': 438.51}


def test_chase_missing_row_is_said():
    short = CHASE_TEXT.replace("01/05 Zelle Payment From Demo Client Abc123 500.00 3,173.49\n", "")
    w = ChaseBankParser().parse(short)['warnings']
    assert any(x.startswith('CHASE_DOES_NOT_TIE:balance_chain') for x in w)
    assert any(x.startswith('CHASE_DOES_NOT_TIE:credits') for x in w)


def test_chase_unreadable_dated_line_is_said_not_guessed():
    bad = CHASE_TEXT.replace("-100.00 3,073.49", "-100.00 3,073.4")
    w = ChaseBankParser().parse(bad)['warnings']
    assert any('could not be read as a row: 01/09' in x for x in w)


def test_wells_sides_from_the_daily_balances():
    r = WellsFargoBankParser().parse(WELLS_TEXT)
    tx = r['transactions']
    assert r['warnings'] == [] and len(tx) == 6
    sides = [('-' if t['withdrawal'] else '+') + (t['withdrawal'] or t['deposit']) for t in tx]
    assert sides == ['-40.00', '+1000.00', '-600.00', '+250.00', '-190.00', '-10.00']
    assert tx[0]['date'] == '08-12-2025' and tx[-1]['date'] == '09-01-2026'
    assert tx[1].get('balance_source') == 'computed' and tx[1]['balance'] == '1460.00'
    assert tx[2]['balance'] == '860.00' and 'balance_source' not in tx[2]
    assert r['period'] == '08-12-2025 to 09-01-2026'


def test_wells_balances_beat_the_words():
    # "Credit" would say in; the day's balance says out, and the balance wins
    t = WELLS_TEXT.replace("Card Final Credit 000000000 250.00\n12/30 ATM Withdrawal authorized on 12/30 Demo St "
                           "Springfield 190.00 920.00", "Card Final Credit 000000000 250.00\n12/30 ATM Withdrawal "
                           "authorized on 12/30 Demo St Springfield 190.00 420.00")
    r = WellsFargoBankParser().parse(t)
    assert r['transactions'][3]['withdrawal'] == '250.00'
    assert any(x.startswith('WELLS_DOES_NOT_TIE:daily_balances') for x in r['warnings'])


def test_wells_missing_row_is_said():
    short = WELLS_TEXT.replace("1/9 Monthly Service Fee 10.00 910.00\n", "")
    w = WellsFargoBankParser().parse(short)['warnings']
    assert any(x.startswith('WELLS_DOES_NOT_TIE:closing') for x in w)
    assert any(x.startswith('WELLS_DOES_NOT_TIE:debits') for x in w)


def _post(text):
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(text.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    return res.status_code, res.get_json()


def test_both_through_the_api_say_complete():
    for text, code, n in ((CHASE_TEXT, 'chase_bank', 6), (WELLS_TEXT, 'wells_fargo_bank', 6)):
        status, body = _post(text)
        assert status == 200, body
        assert body['column_map'] == {'reader': 'bank', 'bank_code': code}
        assert len(body['transactions']) == n
        v = body['verification']
        assert v['complete'] is True, v
        assert {'closing', 'credits', 'debits'} <= {c['check'] for c in v['completeness']}
