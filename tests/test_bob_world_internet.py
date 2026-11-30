"""
Bank of Baroda "bob World Internet" (net-banking) statement.

Synthetic fixture — mirrors the real pdfplumber extraction, which came out
with empty amounts and withdrawals glued into the narration:
  - TRAN DATE | VALUE DATE | NARRATION | CHQ.NO. | WITHDRAWAL(DR) | DEPOSIT(CR) | BALANCE(INR)
  - printed newest first
  - a withdrawal of a two-line row sits on a line of its own, between the two
    narration lines; a deposit stays on the date line
  - one-line rows carry "amount balance" with nothing saying which column
  - balances end in Cr, the account number is masked
  - the page footer starts with a date ("01/07/2026 03:51 ... Page 1 of 2")
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from parsers.bob_parser import BankOfBarodaParser
from parsers.registry import detect_bank

BOB_TEXT = """Main Account Holder Name :ACME INFRA PROJECTS PRIVATE LIMITED Address :
1 1*1 A*B*C*D* E*F*
AUTHORISED SIGNATORY:SOME PERSON
Customer Id: XXX000001 Account No: 123XXXXXXXX789
Branch Name: MAIN ROAD BRANCH, TESTCITY MICR Code: 000000000
IFSC Code: BARB0TESTXX Nominee Reg: No
Your Account Statement as on 01/07/2026 Statement Period from 01/04/2025 to 31/03/2026
Statement of transactions in Current Account 123XXXXXXXX789 in INR for the period 01/04/2025 - 31/03/2026
ACME INFRA PROJECTS PRIVATE LIMITED Current Account - 123XXXXXXXX789
TRAN DATE VALUE DATE NARRATION CHQ.NO. WITHDRAWAL(DR) DEPOSIT(CR) BALANCE(INR)
31/03/2026 31/03/2026 NEFT-BARBF26000000002-Asha Test 14.60 5,08,482.85Cr
31/03/2026 31/03/2026 NEFT-BARBF26000000002-Asha Test 4,00,000.00 5,08,497.45Cr
21/03/2026 21/03/2026 RTGS-XXXXR22026032100000002-ACME 9,00,000.00 9,08,497.45Cr
SERVICES LLP
20/03/2026 20/03/2026 NEFT-BARBW26000000001-RAVI 8,497.45Cr
12,000.00
KUMAR TEST-UNIO
01/07/2026 03:51 Contact-Us@18005700 Page 1 of 2
*This is computer-generated statement.No signature is required.
20/03/2026 20/03/2026 Charges for PORD Customer Payment 20,497.45Cr
2.80
:000000000001
05/06/2025 05/06/2025 BY CASH 60,000.00 20,500.25Cr
10/04/2025 10/04/2025 EBANK:SELF/1000000001/ 3,50,000.00 -39,499.75Dr
10/04/2025 10/04/2025 RTGS-XXXXR22025041000000001-ACME 3,00,000.00 3,10,500.25Cr
SERVICES LLP
01/07/2026 03:51 Contact-Us@18005700 Page 2 of 2
*This is computer-generated statement.No signature is required.
"""


def test_bob_world_detected():
    assert detect_bank(BOB_TEXT) == 'bob'


def test_bob_world_rows_oldest_first():
    txs = BankOfBarodaParser().parse(BOB_TEXT)['transactions']
    assert [(t['date'], t['withdrawal'], t['deposit'], t['balance']) for t in txs] == [
        ('10-04-2025', '', '300000.00', '310500.25Cr'),
        ('10-04-2025', '350000.00', '', '-39499.75Dr'),
        ('05-06-2025', '', '60000.00', '20500.25Cr'),
        ('20-03-2026', '2.80', '', '20497.45Cr'),
        ('20-03-2026', '12000.00', '', '8497.45Cr'),
        ('21-03-2026', '', '900000.00', '908497.45Cr'),
        ('31-03-2026', '400000.00', '', '508497.45Cr'),
        ('31-03-2026', '14.60', '', '508482.85Cr'),
    ]


def test_bob_world_narrations_are_clean():
    txs = BankOfBarodaParser().parse(BOB_TEXT)['transactions']
    assert [t['particulars'] for t in txs] == [
        'RTGS-XXXXR22025041000000001-ACME SERVICES LLP',
        'EBANK:SELF/1000000001/',
        'BY CASH',
        'Charges for PORD Customer Payment :000000000001',
        'NEFT-BARBW26000000001-RAVI KUMAR TEST-UNIO',
        'RTGS-XXXXR22026032100000002-ACME SERVICES LLP',
        'NEFT-BARBF26000000002-Asha Test',
        'NEFT-BARBF26000000002-Asha Test',
    ]


def test_bob_world_account_info():
    result = BankOfBarodaParser().parse(BOB_TEXT)
    info = result['account_info']
    assert info['account_number'] == '123XXXXXXXX789'
    assert info['account_holder'] == 'ACME INFRA PROJECTS PRIVATE LIMITED'
    assert info['branch'] == 'MAIN ROAD BRANCH, TESTCITY'
    assert info['ifsc'] == 'BARB0TESTXX'
    assert info['type'] == 'Current Account'
    assert result['period'] == '01/04/2025 to 31/03/2026'
