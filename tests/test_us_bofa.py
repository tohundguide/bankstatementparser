"""
Bank of America (United States), Karr's USA line (usa-f5, 10 Dec 2026).

Synthetic fixture: invented names, figures, account numbers and references in the shape the real
business checking eStatement extracts to; the real statements are never kept in this repository.
Rows come grouped by section with no balance beside them; the reader sorts them by date, works the
balance from the opening one and proves itself against the summary, each section's total and every
daily ledger balance.
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('API_KEYS', 'contract-test-key:ContractTest')

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from app import post_process  # noqa: E402
from parsers.bofa_parser import BofaBankParser  # noqa: E402
from parsers.registry import detect_bank  # noqa: E402

PAGE_HEAD = "DEMO TRADING LLC ! Account # 0000 0000 0001 ! August 1, 2026 to August 31, 2026\n"
BOFA_TEXT = """P.O. Box 15284 Customer service information
Wilmington, DE 19850
1.888.BUSINESS (1.888.287.4637)
bankofamerica.com
Bank of America, N.A.
Your Business Advantage Fundamentals(TM) Banking
for August 1, 2026 to August 31, 2026 Account number: 0000 0000 0001
DEMO TRADING LLC
Account summary
Beginning balance on August 1, 2026 $1,000.00 # of deposits/credits: 2
Deposits and other credits 2,800.00
# of withdrawals/debits: 2
Withdrawals and other debits -1,245.50
Checks -0.00
Service fees -30.00 Average ledger balance: $2,400.00
Ending balance on August 31, 2026 $2,524.50
PULL: E CYCLE: 60 SPEC: E DELIVERY: E TYPE: IMAGE: I BC: NY Page 1 of 3
Your checking account
""" + PAGE_HEAD + """Deposits and other credits
Date Description Amount
08/03/26 WIRE TYPE:WIRE IN DATE: 260803 TRN:2026080300000001 SEQ:000001 2,500.00
ORIG:DEMO BUYER INC ID:0000000001
08/10/26 Online Banking transfer from CHK 0002 Confirmation# 1000000001 300.00
Total deposits and other credits $2,800.00
Withdrawals and other debits
Date Description Amount
Card account # XXXX XXXX XXXX 0009
08/04/26 PURCHASE 0803 DEMO OFFICE SUPPLY NEW YORK NY -45.50
Subtotal for card account # XXXX XXXX XXXX 0009 -$45.50
continued on the next page
Page 2 of 3
""" + PAGE_HEAD + """Withdrawals and other debits - continued
Date Description Amount
08/10/26 WIRE TYPE:WIRE OUT DATE:260810 TRN:2026081000000002 -1,200.00
BNF:DEMO SUPPLIER INC
Total withdrawals and other debits -$1,245.50
Service fees
The Monthly Fee on your primary account was waived for the statement period ending 08/31/26.
Date Transaction description Amount
08/10/26 Wire Transfer Fee -30.00
08/31/26 Monthly Fee Business Adv Fundamentals -0.00
Total service fees -$30.00
Note your Ending Balance already reflects the subtraction of Service Fees.
Daily ledger balances
Date Balance ($) Date Balance($) Date Balance ($)
08/01 1,000.00 08/03 3,500.00 08/04 3,454.50
08/10 2,524.50
Page 3 of 3
"""


def test_bofa_is_detected_by_its_own_statement():
    assert detect_bank(BOFA_TEXT) == 'bofa_bank'


def test_another_bank_naming_bofa_in_a_row_is_not_bofa():
    other = ("DEMO BANK STATEMENT\n01/02/26 WIRE OUT BNF BANK: Bank of America, N.A. -100.00 900.00\n")
    assert detect_bank(other) != 'bofa_bank'


def test_bofa_reads_every_row_in_date_order_and_proves_itself():
    res = BofaBankParser().parse(BOFA_TEXT)
    tx = res['transactions']
    assert [(t['date'], t['deposit'], t['withdrawal'], t['balance']) for t in tx] == [
        ('03-08-2026', '2500.00', '', '3500.00'),
        ('04-08-2026', '', '45.50', '3454.50'),
        ('10-08-2026', '300.00', '', '3754.50'),
        ('10-08-2026', '', '1200.00', '2554.50'),
        ('10-08-2026', '', '30.00', '2524.50'),
    ]
    assert res['warnings'] == ['1 row(s) of 0.00 (a fee the bank waived) were left out: they move no money']
    assert res['account_info']['opening_balance'] == '1000.00'
    assert res['account_info']['closing_balance'] == '2524.50'
    assert res['account_info']['currency'] == 'USD'
    assert res['account_info']['account_number'] == '000000000001'
    assert res['period'] == '01-08-2026 to 31-08-2026'
    assert all(abs(p['read'] - p['printed']) < 0.005 for p in res['proof'].values())
    assert {'ledger:08/01', 'ledger:08/10', 'closing', 'summary:Service fees',
            'total:Withdrawals and other debits'} <= set(res['proof'])


def test_bofa_description_goes_on_over_the_line_and_drops_the_page_furniture():
    tx = BofaBankParser().parse(BOFA_TEXT)['transactions']
    assert tx[0]['particulars'].endswith('ORIG:DEMO BUYER INC ID:0000000001')
    assert tx[0]['chq_ref'] == '2026080300000001'
    assert tx[3]['particulars'].endswith('BNF:DEMO SUPPLIER INC')
    assert not any('Page' in t['particulars'] or 'Account #' in t['particulars'] for t in tx)


def test_bofa_says_when_a_row_is_missing():
    short = BOFA_TEXT.replace("08/04/26 PURCHASE 0803 DEMO OFFICE SUPPLY NEW YORK NY -45.50\n", "")
    warnings = BofaBankParser().parse(short)['warnings']
    assert any(w.startswith('BOFA_DOES_NOT_TIE:summary:Withdrawals and other debits') for w in warnings)
    assert any(w.startswith('BOFA_DOES_NOT_TIE:ledger:08/04') for w in warnings)


def test_bofa_negative_opening_balance():
    neg = BOFA_TEXT.replace("Beginning balance on August 1, 2026 $1,000.00", "Beginning balance on August 1, 2026 -$1,000.00")
    assert BofaBankParser().parse(neg)['account_info']['opening_balance'] == '-1000.00'


def test_bofa_post_process_keeps_every_row():
    out = post_process(BofaBankParser().parse(BOFA_TEXT))
    assert len(out['transactions']) == 5


def test_bofa_marks_the_balances_it_worked_and_keeps_the_printed_day_ends():
    tx = BofaBankParser().parse(BOFA_TEXT)['transactions']
    assert [t.get('balance_source') for t in tx] == [None, None, 'computed', 'computed', None]


def test_bofa_through_the_api_says_complete_from_its_own_proof():
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(BOFA_TEXT.encode()), 'statement.txt'), 'allow_ai': 'false'}
    res = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data')
    body = res.get_json()
    assert res.status_code == 200, body
    assert body['column_map'] == {'reader': 'bank', 'bank_code': 'bofa_bank'}
    assert len(body['transactions']) == 5
    v = body['verification']
    assert v['complete'] is True
    assert {c['check'] for c in v['completeness']} == {'closing', 'credits', 'debits'}
    assert all(c['ok'] and isinstance(c['stated'], float) for c in v['completeness'])
    import json
    schema = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'contract', 'v1', 'response.schema.json')))
    item = schema['properties']['verification']['properties']['completeness']['items']['properties']
    assert all(c['check'] in item['check']['enum'] and isinstance(c['read'], (int, float)) for c in v['completeness']), \
        'Karr reads the contract: a check outside its names breaks it'
    assert v['total'] == 2 and v['matched'] == 2, 'only the printed day-ends are tied, the worked ones are not counted'


def test_bofa_through_the_api_warns_when_a_row_is_missing():
    api_auth.reload_keys()
    key = os.environ['API_KEYS'].split(':')[0]
    short = BOFA_TEXT.replace("08/04/26 PURCHASE 0803 DEMO OFFICE SUPPLY NEW YORK NY -45.50\n", "")
    client = parser_app.app.test_client()
    data = {'file': (io.BytesIO(short.encode()), 'statement.txt'), 'allow_ai': 'false'}
    body = client.post('/api/v1/parse', data=data, headers={'X-API-Key': key}, content_type='multipart/form-data').get_json()
    assert body['verification']['complete'] is False
    assert any(w.startswith('Rows may be missing') and 'ledger:08/04' in w for w in body['warnings'])
