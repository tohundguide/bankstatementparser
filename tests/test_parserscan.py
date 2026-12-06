"""
parserscan (6 Dec 2026): scanned statements the parser could not read, and rows it could not see were missing.

Every statement here is made up; its layout copies a scan the parser failed on, never a word of one.
  - a scan with a stamp-sized text layer goes to OCR (it used to be read as a text PDF with nothing in it)
  - an empty OCR page is read again over a flattened background (a phone photo of a printout)
  - IDBI Bank's branch statement (Finacle) read by OCR: one amount a row, the side from the balance
  - HDFC's scan keeps the spaces in "HDFC BANK LIMITED" and still wins over an IFSC in a narration
  - completeness: a statement that prints its closing balance, totals or counts is compared with the rows read
"""
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
# another test module may have set its own key first: add ours beside it, and again before each call
_OUR_KEY = 'scan-test-key:ScanTest'


def _with_our_key():
    keys = [k for k in os.environ.get('API_KEYS', '').split(',') if k]
    if _OUR_KEY not in keys:
        os.environ['API_KEYS'] = ','.join(keys + [_OUR_KEY])


_with_our_key()

import api_auth  # noqa: E402
import app as parser_app  # noqa: E402
from completeness import check_completeness, completeness_warning, stated_figures  # noqa: E402
from extractors import text_extractor as te  # noqa: E402
from parsers.registry import detect_bank, get_parser  # noqa: E402
from tests.synth_pdf import pdf_bytes  # noqa: E402

api_auth.reload_keys()
KEY = {'X-API-Key': 'scan-test-key'}

IDBI = """06-12-2026 10:15:22 IDBI BANK LTD, MODEL TOWN Page 1
Customer Account Statement for the period from 01-04-2026 to 30-04-2026
Account No : 0123456789012345 INR SAVINGS BANK GENERAL A SAMPLE PERSON
IFSC : IBKL0000123
Opening Balance : 1,000.00
| Txn | Value | Tran Id | Cheque | Particulars | Transaction | Transaction | Balance |
| Date | Date | | Number | | Debit Amount | Credit Amount | |
01-04-2026 01-04-2026 $1234567 BY CASH | 5,000.00 | 6,000.00Cr
02-04-2026 02-04-2026 M2345678 UPI/612345678901/SAMPLE SHOP/IMPS 250.00 5,750.00Cr
SAMPLE SHOP PAYMENT
03-04-2026 03-04-2026 M3456789 ATM WDL MODEL TOWN 7,000.00 1,250 .00Dr
04-04-2026 04-04-2026 S4567890 NEFT/IN/SAMPLE EMPLOYER 3,000.00 1,750.00Cr
Page Total Credit : 8,000.00
Page Total Debit : 7,250.00
Total Debit : 7,250.00
Total Credit : 8,000.00
Closing Balance : 1,750.00 Cr
"""


def _api(text, name='statement.txt'):
    _with_our_key()
    api_auth.reload_keys()
    c = parser_app.app.test_client()
    return c.post('/api/v1/parse', headers=KEY, content_type='multipart/form-data',
                  data={'file': (io.BytesIO(text.encode()), name), 'allow_ai': 'false', 'bank': 'auto'}).get_json()


# ── the scan reaches OCR ──

def test_a_stamp_over_a_scan_goes_to_ocr(tmp_path, monkeypatch):
    p = tmp_path / 'scan.pdf'
    p.write_bytes(pdf_bytes([[(500, 20, 'Page 1')], [(500, 20, 'Page 2')]]))
    calls = []
    monkeypatch.setattr(te, '_extract_via_ocr', lambda fp: calls.append(fp) or 'READ BY OCR ' * 100)
    text, info = te.extract_text_info(str(p), '.pdf')
    assert calls and info['method'] == 'ocr' and text.startswith('READ BY OCR')


def test_a_text_statement_never_goes_to_ocr(tmp_path, monkeypatch):
    rows = [(40, 560 - 12 * i, f'{i + 1:02d}-04-2026  NEFT SAMPLE PAYEE NUMBER {i:04d}   1,000.00   {5000 + i:,}.00')
            for i in range(30)]
    p = tmp_path / 'text.pdf'
    p.write_bytes(pdf_bytes([rows]))
    monkeypatch.setattr(te, '_extract_via_ocr', lambda fp: pytest.fail('a text PDF was sent to OCR'))
    _, info = te.extract_text_info(str(p), '.pdf')
    assert info['method'] == 'pdf_text'


def test_thin_layer_is_counted_per_page():
    assert te._thin_text_layer('Page 1', 1)
    assert te._thin_text_layer('x' * 200, 2)
    assert not te._thin_text_layer('x' * 200, 1)


def test_an_empty_page_is_read_again_over_a_flat_background(tmp_path, monkeypatch):
    pytesseract = pytest.importorskip('pytesseract')
    p = tmp_path / 'photo.pdf'
    p.write_bytes(pdf_bytes([[(40, 300, 'x')]]))
    seen = []

    def fake(img, config=None):
        seen.append(img.mode)
        return '' if len(seen) == 1 else 'SECOND PASS ' * 20
    monkeypatch.setattr(pytesseract, 'image_to_string', fake)
    text = te._extract_via_ocr(str(p))
    assert len(seen) == 2 and seen[1] == 'L' and 'SECOND PASS' in text


def test_flattening_turns_grey_paper_white_and_ink_black():
    from PIL import Image, ImageDraw
    img = Image.new('L', (300, 200))
    for x in range(300):                       # uneven light: 90 on the left to 150 on the right
        ImageDraw.Draw(img).line([(x, 0), (x, 199)], fill=90 + x // 5)
    for y in range(40, 170, 20):              # lines of ink, barely darker than the paper under them
        ImageDraw.Draw(img).rectangle([40, y, 260, y + 5], fill=70 + y // 10)
    out = te._flatten_background(img)
    assert out.getpixel((20, 20)) > 200 and out.getpixel((280, 190)) > 200
    assert out.getpixel((100, 42)) < 128 and out.getpixel((200, 162)) < 128


# ── IDBI ──

def test_idbi_is_detected_and_read():
    assert detect_bank(IDBI) == 'idbi_bank'
    res = get_parser('idbi_bank').parse(IDBI)
    tx = res['transactions']
    assert [(t['deposit'], t['withdrawal'], t['balance']) for t in tx] == [
        ('5000.00', '', '6000.00'), ('', '250.00', '5750.00'), ('', '7000.00', '-1250.00'), ('3000.00', '', '1750.00')]
    assert tx[0]['chq_ref'] == 'S1234567' and tx[0]['particulars'] == 'BY CASH'
    assert tx[1]['particulars'].endswith('SAMPLE SHOP PAYMENT')
    ai = res['account_info']
    assert (ai['account_number'], ai['ifsc'], ai['opening_balance']) == ('0123456789012345', 'IBKL0000123', '1000.00')
    assert res['period'] == '01-04-2026 to 30-04-2026'


def test_idbi_misread_amount_is_shown_not_hidden():
    bad = IDBI.replace('UPI/612345678901/SAMPLE SHOP/IMPS 250.00', 'UPI/612345678901/SAMPLE SHOP/IMPS 280.00')
    tx = get_parser('idbi_bank').parse(bad)['transactions']
    prev, ties = 1000.0, 0
    for t in tx:
        b = float(t['balance'])
        ties += abs(prev + float(t['deposit'] or 0) - float(t['withdrawal'] or 0) - b) < 0.02
        prev = b
    assert len(tx) == 4 and ties == 3


# ── HDFC scan ──

def test_hdfc_scan_with_spaces_beats_an_ifsc_in_a_narration():
    text = """HDFC BANK LIMITED
Statement of account
Date | Narration | Chq./Ref.No. | Value Dt | Withdrawal Amt. | Deposit Amt. | Closing Balance
01/04/26 | NEFT CR-JAKA0SAMPLE-SAMPLE PERSON | N123456789 | 01/04/26 | | 1,000.00 | 1,000.00
"""
    assert detect_bank(text) == 'hdfc_bank'


# ── completeness ──

def test_complete_statement_says_so():
    r = _api(IDBI)
    v = r['verification']
    assert r['total_transactions'] == 4 and v['matched'] == v['total']
    assert v['complete'] is True and {c['check'] for c in v['completeness']} == {'closing', 'debits', 'credits'}
    assert not any(w.startswith('Rows may be missing') for w in r['warnings'])


def test_a_dropped_row_is_caught_though_every_row_ties():
    dropped = IDBI.replace('04-04-2026 04-04-2026 S4567890 NEFT/IN/SAMPLE EMPLOYER 3,000.00 1,750.00Cr\n', '')
    r = _api(dropped)
    v = r['verification']
    assert r['total_transactions'] == 3 and v['matched'] == v['total']       # the tie alone says 100 %
    assert v['complete'] is False
    bad = {c['check'] for c in v['completeness'] if not c['ok']}
    assert bad == {'closing', 'credits'}
    said = [w for w in r['warnings'] if w.startswith('Rows may be missing')]
    assert said and '1,750.00' in said[0] and '-1,250.00' in said[0]


def test_summary_block_counts_and_totals():
    text = """STATEMENT SUMMARY :-
Opening Balance Dr Count Cr Count Debits Credits Closing Bal
1,000.00 1 2 250.00 8,000.00 8,750.00
"""
    st = stated_figures(text)
    assert st == {'opening': 1000.0, 'dr_count': 1, 'cr_count': 2, 'debits': 250.0, 'credits': 8000.0, 'closing': 8750.0}
    tx = [{'deposit': '5,000.00', 'withdrawal': '', 'balance': '6,000.00'},
          {'deposit': '', 'withdrawal': '250.00', 'balance': '5,750.00'}]
    res = check_completeness(text, tx)
    assert res['complete'] is False
    assert {c['check']: c['ok'] for c in res['checks']} == {
        'closing': False, 'opening': True, 'debits': True, 'credits': False, 'dr_count': True, 'cr_count': False}
    assert completeness_warning(res).startswith('Rows may be missing: the statement says the closing balance is 8,750.00')


def test_a_heading_named_closing_balance_is_not_a_closing_balance():
    text = "Date Narration Withdrawal Amt. Deposit Amt. Closing Balance\n01/04/26 NEFT 1,000.00 1,000.00\n"
    assert stated_figures(text) == {}
    assert check_completeness(text, [{'deposit': '1,000.00', 'withdrawal': '', 'balance': '1,000.00'}])['complete'] is None


def test_pages_printed_but_missing():
    res = check_completeness('', [], pages_seen=2, pages_stated=5)
    assert res['complete'] is False and res['checks'][0]['check'] == 'pages'


def test_nothing_printed_adds_nothing_to_the_answer():
    text = IDBI.split('Page Total Credit')[0]
    v = _api(text)['verification']
    assert 'complete' not in v and 'completeness' not in v
