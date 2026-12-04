"""
Riyad Bank (Saudi Arabia), Karr's saudi-bank lane (sk-2, 4 Dec 2026).

Synthetic fixture: invented names, figures, IBAN and references in the shape the real bilingual statement
extracts to (Arabic words come out as reversed presentation forms, kept here as such); the real statement is
never kept in this repository. The reader proves itself against the header's counts, totals and closing.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app import post_process
from parsers.registry import detect_bank
from parsers.riyad_parser import RiyadBankParser

RIYAD_FOOT = """To Verify,Please scan the below QR code: ﻢﺘﺨﻟﺍ :ﻩﺎﻧﺩﺃ ﺔﻌﻳﺮﺴﻟﺍ ﺔﺑﺎﺠﺘﺳﻻﺍ ﺰﻣﺭ ﺢﺴﻣ ﻰﺟﺮﻳ ،ﻖﻘﺤﺘﻠﻟ
Seal
Reference Number 10000000000000001 ﻲﻌﺟﺮﻤﻟﺍ ﻢﻗﺮﻟﺍ
Dec 4, 2026
"""
RIYAD_COLS = """ﻱﺮﺠﻫ ﻱﺩﻼﻴﻣ ﺔﻛﺮﺤﻟﺍ ﻞﻴﺻﺎﻔﺗ ﻦﻳﺪﻣ ﻦﺋﺍﺩ ﺪﻴﺻﺮﻟﺍ
Hijri Gregorian TransactionDetail Debit Credit Balance
"""
RIYAD_TEXT = """ﺏﺎﺴﺣ ﻒﺸﻛ
Account Statement
Customer Name(Arabic) ﻮﻤﻳﺩ ﻞﻴﻤﻋ (ﻲﺑﺮﻋ) ﻞﻴﻤﻌﻟﺍ ﻢﺳﺍ
Customer Name(English) DEMO CUSTOMER ONE (ﺔﻳﺰﻴﻠﺠﻧﻻﺎﺑ) ﻞﻴﻤﻌﻟﺍ ﻢﺳﺍ
AccountNumber 1000000000001
ﺏﺎﺴﺤﻟﺍ ﻢﻗﺭ
IBAN Number SA4420000001000000000001
ﻥﺎﺒﻳﻻﺍ ﻢﻗﺭ
Branch Riyad
ﻉﺮﻔﻟﺍ
Currency SAR
ﺔﻠﻤﻌﻟﺍ
Withdrawals ﺕﺎﺑﻮﺤﺳ Deposits ﺕﺎﻋﺍﺪﻳﺇ
ﻲﺣﺎﺘﺘﻓﻻﺍ ﺪﻴﺻﺮﻟﺍ ﻝﺎﻔﻗﻹﺍ ﺪﻴﺻﺭ
OpeningBalance ClosingBalance
No Total Amount No Total Amount
1,000.00 3 1,264.62 1 5,000.00 4,735.38
""" + RIYAD_COLS + """23-05-1448 2026-11-04 FROM APPLE PAY - Riyad Bank ﻱﺎﺑ ﻞﺑﺃ - ﺽﺎﻳﺮﻟﺍ ﻚﻨﺑ 15.000 985.00
12:52:36 26/11/04 100001 CARD NO
400000******0001 RIYADH SA Demo Cafe Demo Cafe
Saudi Arabia Saudi Arabia ECOM#100001 RAJB:Al-
Rajhi Banking and Inve EXCHANGE RATE 1.00000 SAR
Mastercard Debit
""" + RIYAD_FOOT + RIYAD_COLS + """14-06-1448 2026-11-25 ARNB/ARNBBPQ100000001/ ﺔﻳﺮﺸﺒﻟﺍ ﺩﺭﺍﻮﻤﻠﻟ ﻮﻤﻳﺩ ﺔﻛﺮﺷ 5000.000 5,985.00
ANBBPQ1000000001 11 / 2 REF: DEMO0000000001
ﻲﻟ ﺍﻵ ﻡﺎﻈﻨﻟﺍ ﻖﻳﺮﻃ ﻦﻋ VIA CORE SYSTEM DATE-TIME
25/11-23:59:59 VALUE DT 25/11/26 EXCHANGE RATE
1.0 CURRENCY SAR
14-06-1448 2026-11-25 ﻢﻗﺭ 10000000000000002 10000000000000002 NUM 1020.000 4,965.00
ﻲﻣ ﻼﺳﺍ ﻕﺭﻮﺗ ﻞﻳﻭ ISLAMIC TAWARUQ VIA CORE
21-06-1448 2026-12-02 ﻦﻳﺯ Demo Telecom SUB100000000001 BY PDA ﻝﺍﻮﺟ 229.620 4,735.38
ﻢﻗﺭ 100000000001 REF 1000000000000001 BILL
PAYMENT ﺓﺭﻮﺗﺎﻓ ﺩﺍﺪﺳ Communication ﺕﻻﺎﺼﺗﻻﺍ
""" + RIYAD_FOOT


def test_riyad_is_detected_by_its_own_iban():
    assert detect_bank(RIYAD_TEXT) == 'riyad_sa'


def test_another_saudi_bank_naming_riyad_in_a_row_is_not_riyad():
    other = RIYAD_TEXT.replace('IBAN Number SA4420', 'IBAN Number SA4480')
    assert detect_bank(other) != 'riyad_sa'


def test_riyad_reads_every_row_and_proves_itself():
    r = RiyadBankParser().parse(RIYAD_TEXT)
    assert r['warnings'] == []
    assert [(t['date'], t['withdrawal'], t['deposit'], t['balance']) for t in r['transactions']] == [
        ('04-11-2026', '15.00', '', '985.00'),
        ('25-11-2026', '', '5000.00', '5985.00'),
        ('25-11-2026', '1020.00', '', '4965.00'),
        ('02-12-2026', '229.62', '', '4735.38'),
    ]
    assert all(c['read'] == c['printed'] for c in r['proof'].values())
    info = r['account_info']
    assert (info['account_number'], info['account_holder'], info['currency']) == ('1000000000001', 'DEMO CUSTOMER ONE', 'SAR')
    assert (info['opening_balance'], info['closing_balance']) == ('1000.00', '4735.38')
    assert r['period'] == '04-11-2026 to 02-12-2026'


def test_riyad_description_keeps_the_english_and_drops_the_page_foot():
    r = RiyadBankParser().parse(RIYAD_TEXT)
    first = r['transactions'][0]['particulars']
    assert first.startswith('FROM APPLE PAY - Riyad Bank 12:52:36')
    assert 'Mastercard Debit' in first
    assert 'Verify' not in first and 'Reference Number' not in first
    assert not any('ﺀ' <= ch <= 'ﻼ' for t in r['transactions'] for ch in t['particulars'])
    assert r['transactions'][1]['chq_ref'] == 'DEMO0000000001'


def test_riyad_says_when_the_header_does_not_tie():
    r = RiyadBankParser().parse(RIYAD_TEXT.replace('1,000.00 3 1,264.62', '1,000.00 4 1,264.62'))
    assert any(w.startswith('RIYAD_DOES_NOT_TIE:debit_count') for w in r['warnings'])


def test_riyad_post_process_keeps_every_printed_balance():
    out = post_process(RiyadBankParser().parse(RIYAD_TEXT))
    assert len(out['transactions']) == 4
    assert out['filled'] == {'balances': 0, 'amounts': 0}
