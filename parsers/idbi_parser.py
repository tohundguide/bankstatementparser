"""
IDBI Bank Statement Parser
==========================
The branch "Customer Account Statement" (Finacle), as a scan read by OCR (parserscan, 6 Dec 2026):

    06-12-2026 10:15:22 IDBI BANK LTD, <BRANCH> Page 1
    Account No : 0123456789012345 INR <PRODUCT> <HOLDER>
    Opening Balance : 1,000.00
    Txn Value Tran Id Cheque Particulars Transaction Transaction Balance
    Date Date Number Debit Amount Credit Amount
    01-04-2026 01-04-2026 S1234567 BY CASH 5,000.00 6,000.00Cr          <- one amount, then the balance
    02-04-2026 02-04-2026 M2345678 UPI/612345678901/PAYEE/IMPS 250.00 5,750.00Cr
    Page Total Credit : 5,000.00
    Page Total Debit : 250.00

Only one of the two amount columns is filled on a row and OCR does not keep the gap between them, so the
side is read from the balance: the balance went up by the amount (credit) or down by it (debit). A row
whose balance moved by neither is kept as the nearer side and fails the tie check, so a misread figure is
shown, never hidden. Balances carry Cr / Dr (Dr = overdrawn).
"""
import re
from typing import Dict, List, Optional

from parsers.base_parser import BaseBankParser


class IDBIParser(BaseBankParser):
    BANK_CODE = "idbi_bank"
    BANK_NAME = "IDBI Bank"
    DETECTION_KEYWORDS = ["IDBI BANK", "IBKL0"]
    DETECTION_RULES = [
        (r"\bIBKL0\w{6}\b", 10, True),
        (r"IDBI\s+BANK\s+(?:LTD|LIMITED)\b", 10, True),
        ("idbibank.in", 10, False),
        (r"Page\s+Total\s+(?:Credit|Debit)\s*:", 2, True),
        (r"Tran\s+Id", 1, True),
    ]

    DATE = r'\d{2}[-/.]\d{2}[-/.]\d{4}'
    AMT = r'\d[\d,]*\.\d{2}'
    # date, value date, the rest, one amount, the balance (Cr / Dr optional: a zero balance prints bare)
    ROW_RE = re.compile(r'^(' + DATE + r')\s+(?:' + DATE + r'\s+)?(.*?)\s*(' + AMT + r')\s+(-?' + AMT + r')\s*(Cr|Dr)?\.?\s*$',
                        re.IGNORECASE)
    OPENING_RE = re.compile(r'Opening\s+Balance\s*:?\s*(-?[\d,]*\.?\d*)\s*(Cr|Dr)?', re.IGNORECASE)
    NOISE_RE = re.compile(r'(IDBI\s+BANK\s+LTD|Page\s+Total|^Total\s+(?:Debit|Credit)|Closing\s+Balance|'
                          r'Statement\s+Summary|Customer\s+Account|Account\s+No\b|Opening\s+Balance|'
                          r'Currency\s+Code|^Txn\b|^Date\s+Date|Particulars|Period\s*:|Sort(?:ed)?\s+by|:\s*$)', re.IGNORECASE)

    @staticmethod
    def _ocr_tidy(line: str) -> str:
        line = re.sub(r'(\d)\s+\.(\d{2})(?!\d)', r'\1.\2', line)      # "12 .50Cr" -> "12.50Cr"
        line = re.sub(r'(\d),\s+(\d{3})(?!\d)', r'\1,\2', line)       # "1, 250.00" -> "1,250.00"
        return re.sub(r'[|\]\[{}]', ' ', line).strip()

    def _bal(self, num: str, side: Optional[str]) -> float:
        v = float(num.replace(',', ''))
        return -abs(v) if (side or '').lower() == 'dr' else v

    def parse(self, raw_text: str) -> Dict:
        lines = [self._ocr_tidy(l) for l in (raw_text or '').split('\n')]
        opening: Optional[float] = None
        for l in lines:
            m = self.OPENING_RE.search(l)
            if m and re.search(r'\d', m.group(1) or ''):
                opening = self._bal(m.group(1), m.group(2))
                break
        transactions: List[Dict] = []
        prev = opening
        t: Optional[Dict] = None
        for l in lines:
            if not l:
                continue
            r = self.ROW_RE.match(l)
            if r:
                if t is not None:
                    transactions.append(t)
                amount = float(r.group(3).replace(',', ''))
                bal = self._bal(r.group(4), r.group(5))
                rest = re.sub(r'^[$S]?(?=\d)', 'S', r.group(2).strip())   # OCR reads the S of a tran id as $
                if prev is None:
                    credit = abs(bal - amount) < 0.01 or bal > 0 and abs(bal - amount) < abs(bal + amount)
                elif abs(prev + amount - bal) < 0.02:
                    credit = True
                elif abs(prev - amount - bal) < 0.02:
                    credit = False
                else:
                    credit = abs(prev + amount - bal) < abs(prev - amount - bal)
                parts = rest.split(None, 1)
                ref = parts[0] if parts and re.match(r'^[A-Z]{0,2}\d{5,}$', parts[0]) else ''
                t = {'date': self.normalize_date(r.group(1).replace('/', '-').replace('.', '-')),
                     'particulars': (parts[1] if ref and len(parts) > 1 else ('' if ref else rest)),
                     'chq_ref': ref,
                     'withdrawal': '' if credit else f"{amount:.2f}", 'deposit': f"{amount:.2f}" if credit else '',
                     'balance': f"{bal:.2f}"}
                prev = bal
                continue
            if t is not None and not self.NOISE_RE.search(l) and not re.match(r'^' + self.DATE, l):
                t['particulars'] = (t['particulars'] + ' ' + l).strip()
        if t is not None:
            transactions.append(t)
        for x in transactions:
            x['particulars'] = re.sub(r'\s+', ' ', x['particulars']).strip()
        acct = re.search(r'Account\s+No\s*:?\s*(\d{9,})', raw_text or '')
        ifsc = re.search(r'\bIBKL[0O]\w{6}\b', raw_text or '')
        period = re.search(r'from\s+(' + self.DATE + r')\s+to\s+(' + self.DATE + r')', raw_text or '', re.IGNORECASE)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(1) if acct else '', 'account_holder': '',
                                 'ifsc': ifsc.group(0) if ifsc else '', 'type': '',
                                 'opening_balance': f"{opening:.2f}" if opening is not None else '',
                                 'closing_balance': transactions[-1]['balance'] if transactions else ''},
                'period': f"{period.group(1)} to {period.group(2)}" if period else 'N/A',
                'transactions': transactions}
