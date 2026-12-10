"""
American Express card statement (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixture: invented names, figures, card numbers and merchants in the shape of the sample
statement American Express publishes (the two-column summary, sections of rows with no balance, the
description going on over the line and over the page). A card is money owed: Karr keeps its balance
below zero while something is owed, a charge as a withdrawal and a payment as a deposit.
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from parsers.amex_card_parser import AmexCardParser  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402

AMEX_TEXT = """Business Gold Card from American Express p.1/6
DEMO TRADER
Closing Date 08/17/26 Account Ending 0-00009
New Balance $1,180.00
Minimum Payment Due $35.00
Payment Due Date 09/11/26
Account Summary
Late Payment Warning: If we do not receive your Minimum Payment by Previous Balance $1,000.00
the Payment Due Date listed above, you may have to pay a late fee Payments/Credits -$1,040.00
of up to $40.00. New Charges +$1,200.00
Fees +$0.00
Interest Charged +$20.00
New Balance $1,180.00
Credit Limit $5,000.00
Business Gold Card from American Express p.3/6
DEMO TRADER
Closing Date 08/17/26 Account Ending 0-00009
Payments and Credits
Summary
Total
Payments -$1,000.00
Credits -$40.00
Total Payments and Credits -$1,040.00
Detail *Indicates posting date
Payments Amount
07/25/26* ONLINE PAYMENT - THANK YOU -$1,000.00
Credits Amount
08/02/26 DEMO OFFICE SUPPLY NEW YORK NY -$40.00
RETURNED GOODS
New Charges
Summary
Total
Total New Charges $1,200.00
Detail
DEMO TRADER
Card Ending 0-00009
Amount
07/20/26 DEMO OFFICE SUPPLY NEW YORK NY $400.00
OFFICE SUPPLIES
07/28/26 DEMO AIRLINE 000-000-0000 TX $750.00
DEMO TRADER Account Ending 0-00009 p.4/6
Detail Continued
Amount
PASSENGER TICKET
08/10/26 DEMO COFFEE NEW YORK NY $50.00
Fees
Amount
Total Fees for this Period $0.00
Interest Charged
Amount
08/17/26 Interest Charge on Purchases $20.00
Total Interest Charged for this Period $20.00
2026 Fees and Interest Totals Year-to-Date
Amount
Total Fees in 2026 $0.00
Total Interest in 2026 $20.00
Interest Charge Calculation
Purchases 01/01/2020 29.99% (v) $800.00 $20.00
"""


def test_amex_is_detected_by_its_own_statement():
    assert detect_bank(AMEX_TEXT) == 'amex_card'


def test_a_bank_statement_naming_american_express_in_a_row_is_not_amex():
    other = "Date Description Amount\n08/02/26 AMERICAN EXPRESS ACH PMT -1,000.00\nNew Charges\n"
    assert detect_bank(other) != 'amex_card'


def test_amex_reads_every_row_keeps_the_card_below_zero_and_proves_itself():
    r = AmexCardParser().parse(AMEX_TEXT)
    tx = r['transactions']
    assert [t['date'] for t in tx] == ['20-07-2026', '25-07-2026', '28-07-2026', '02-08-2026', '10-08-2026',
                                       '17-08-2026']
    assert [t['withdrawal'] for t in tx] == ['400.00', '', '750.00', '', '50.00', '20.00']
    assert [t['deposit'] for t in tx] == ['', '1000.00', '', '40.00', '', '']
    assert r['account_info']['opening_balance'] == '-1000.00'
    assert r['account_info']['closing_balance'] == '-1180.00'
    assert tx[-1]['balance'] == '-1180.00'
    assert r['account_info']['account_number'] == '00009'
    assert r['account_info']['type'] == 'Credit card'
    assert r['warnings'] == []
    assert all(abs(v['read'] - v['printed']) < 0.005 for v in r['proof'].values())
    assert set(r['proof']) >= {'closing', 'credits', 'debits', 'total:charges', 'total:interest'}


def test_amex_description_goes_on_over_the_line_and_the_page():
    tx = AmexCardParser().parse(AMEX_TEXT)['transactions']
    assert tx[0]['particulars'] == 'DEMO OFFICE SUPPLY NEW YORK NY OFFICE SUPPLIES'
    assert tx[2]['particulars'] == 'DEMO AIRLINE 000-000-0000 TX PASSENGER TICKET'
    assert tx[3]['particulars'] == 'DEMO OFFICE SUPPLY NEW YORK NY RETURNED GOODS'


def test_amex_says_when_a_row_is_missing():
    short = AMEX_TEXT.replace("08/10/26 DEMO COFFEE NEW YORK NY $50.00\n", "")
    r = AmexCardParser().parse(short)
    assert any(w.startswith('AMEX_DOES_NOT_TIE:debits') for w in r['warnings'])
    assert any(w.startswith('AMEX_DOES_NOT_TIE:closing') for w in r['warnings'])


def _post(text):
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(text.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    return res.status_code, res.get_json()


def test_amex_through_the_api_says_complete_from_its_own_proof():
    status, body = _post(AMEX_TEXT)
    assert status == 200, body
    assert body['column_map'] == {'reader': 'bank', 'bank_code': 'amex_card'}
    assert len(body['transactions']) == 6
    v = body['verification']
    assert v['complete'] is True
    assert {c['check'] for c in v['completeness']} == {'closing', 'credits', 'debits'}
    schema = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'contract', 'v1', 'response.schema.json')))
    item = schema['properties']['verification']['properties']['completeness']['items']['properties']
    assert all(c['check'] in item['check']['enum'] and isinstance(c['read'], (int, float))
               and isinstance(c['stated'], (int, float)) for c in v['completeness'])


def test_amex_through_the_api_warns_when_a_row_is_missing():
    status, body = _post(AMEX_TEXT.replace("08/10/26 DEMO COFFEE NEW YORK NY $50.00\n", ""))
    assert status == 200
    assert body['verification']['complete'] is False
    assert any(w.startswith('Rows may be missing') for w in body['warnings'])
