"""
First Abu Dhabi Bank (FAB, UAE) Statement Parser
================================================
The current-account "ACCOUNT STATEMENT" in AED (Karr's uae-bankwps, ubk-2, 30 Nov 2026):

    Account Statement FROM 01 DEC 2025 TO 31 DEC 2025
    Total Debit Txns : 5            Tot. Debit Amnt. : 450,367.50
    Total Credit Txns : 50          Tot. Credit Amnt. : 583,399.68
    Closing Book Balan ce 219,088.05
    Sheet no. 1
    DATE VALUE DATE DESCRIPTION DEBIT CREDIT BALANCE
    Opening balance 86,055.87
    01 DEC 2025 01 DEC 2025 ATM Cash Deposit P32B 7135- Dubai Hills 10,500.00 96,555.87
    Mall Br CDM1 ATM CASH DEPOSIT                                  <- the description goes on
    10 DEC 2025 10 DEC 2025 Cheque 150,000 . 0 0 147,110.11        <- a debit's figures come out spaced
    Balance carried forward 192,061.07                             <- end of a sheet: not a row
    Balance brought forward 192,061.07                             <- top of the next sheet: not a row
    02DEC2025, Ord Inst: Abu Dhabi Commercial                      <- the LAST row of the sheet before goes on
    Closing Statement Balance 219,088.05

One amount is printed per row and the side (debit or credit) is not in the text, so the running balance
decides it: the row is a credit when the balance before plus the amount is the balance printed, a debit
when it is the balance before less the amount. The reader then proves itself against the header: opening +
credits - debits = closing, and the debit and credit counts and totals the bank printed.
The Arabic half of the footer comes out of the PDF as garbage and is dropped.
"""
import re
from typing import Dict, List, Optional

from parsers.base_parser import BaseBankParser


_ARABIC_RE = re.compile(r'[؀-ۿﭐ-﷿ﹰ-﻿]')
_DATE = r'\d{2} [A-Z]{3} \d{4}'
_AMT = r'-?[\d,]+\.\d{2}'
_ROW_RE = re.compile(r'^(' + _DATE + r') (' + _DATE + r') (.*?)\s*(' + _AMT + r') (' + _AMT + r')(?:\s*(DR|CR))?$')
_NOISE_RE = re.compile(
    r'^(?:ACCOUNT STATEMENT$|Currency\b|AC-NUM\b|IBAN\b|Old Account Number|Account Statement FROM|Sheet no\.|'
    r'DATE VALUE DATE|Total (?:Debit|Credit) Txns|Tot\. (?:Debit|Credit) Amnt|Debit Interest|Closing Book Balan|'
    r'Balance (?:carried|brought) forward|Important: The bank must|\*T&Cs Apply|First Abu Dhabi Bank PJSC \||'
    r'We shall endeavor|\*{3})',
    re.IGNORECASE,
)
_MON = {m: i for i, m in enumerate(['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'], 1)}


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(s.replace(',', ''))
    except ValueError:
        return None


def _join_spaced_figures(line: str) -> str:
    """'150,000 . 0 0' -> '150,000.00' and '17 . 5 0' -> '17.50' (FAB prints a debit's figures spaced out)."""
    return re.sub(r'(\d) \. (\d) (\d)(?=\s|$)', r'\1.\2\3', line)


class FABParser(BaseBankParser):
    BANK_CODE = "fab_uae"
    BANK_NAME = "First Abu Dhabi Bank"
    DETECTION_KEYWORDS = ["First Abu Dhabi Bank PJSC |", "Closing Book Balan", "Sheet no."]
    DETECTION_RULES = [
        # FAB's own footer line: another bank's statement may name FAB in a row ("From First Abu Dhabi Bank PJSC").
        (r"First Abu Dhabi Bank PJSC \| PO Box", 10, True),
        (r"Account Statement FROM \d{2} [A-Z]{3} \d{4} TO \d{2} [A-Z]{3} \d{4}", 3, True),
        ("Closing Book Balan", 3, False),
        ("Balance brought forward", 1, False),
        ("Sheet no.", 1, False),
    ]
    NEGATIVE_RULES = [
        ("HBZweb", -20, False),
        ("Habib Bank AG Zurich", -20, False),
    ]

    def _date(self, s: str) -> str:
        d, m, y = s.split(' ')
        return f"{int(d):02d}-{_MON.get(m.upper(), 0):02d}-{y}"

    def parse(self, raw_text: str) -> Dict:
        lines = [_join_spaced_figures(l.strip()) for l in raw_text.split('\n')]
        opening: Optional[float] = None
        closing: Optional[float] = None
        transactions: List[Dict] = []
        t: Optional[Dict] = None
        started = False
        for l in lines:
            if not l or _ARABIC_RE.search(l):
                continue
            m = re.match(r'^Opening balance (' + _AMT + r')$', l, re.IGNORECASE)
            if m:
                opening, started = _num(m.group(1)), True
                continue
            m = re.match(r'^Closing Statement Balance (' + _AMT + r')$', l, re.IGNORECASE)
            if m:
                closing = _num(m.group(1))
                break
            if not started or _NOISE_RE.match(l):
                continue
            r = _ROW_RE.match(l)
            if r:
                if t is not None:
                    transactions.append(t)
                bal = _num(r.group(5))
                if r.group(6) == 'DR' and bal is not None:
                    bal = -abs(bal)
                t = {'date': self._date(r.group(1)), 'value_date': self._date(r.group(2)),
                     'particulars': r.group(3), 'chq_ref': '', '_amount': _num(r.group(4)), '_balance': bal}
                continue
            if t is not None:
                # A continuation line, also when it sits at the top of the next sheet.
                t['particulars'] += ' ' + l
        if t is not None:
            transactions.append(t)

        warnings: List[str] = []
        prev = opening
        for x in transactions:
            amt, bal = x.pop('_amount'), x.pop('_balance')
            x['particulars'] = re.sub(r'\s+', ' ', x['particulars']).strip()
            x['chq_ref'] = self._ref(x['particulars'])
            side = None
            if prev is not None and amt is not None and bal is not None:
                if abs(prev + amt - bal) < 0.005:
                    side = 'credit'
                elif abs(prev - amt - bal) < 0.005:
                    side = 'debit'
            if side is None:
                warnings.append(f"FAB_BALANCE_BREAK:{x['date']}:{x['particulars'][:40]}")
                side = 'credit' if (prev is not None and bal is not None and bal >= prev) else 'debit'
            x['withdrawal'] = f"{amt:.2f}" if side == 'debit' else ''
            x['deposit'] = f"{amt:.2f}" if side == 'credit' else ''
            x['balance'] = f"{bal:.2f}" if bal is not None else ''
            prev = bal if bal is not None else prev

        proof = self._prove(raw_text, opening, closing, transactions)
        warnings += proof['warnings']
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': '', 'account_holder': '', 'branch': '', 'ifsc': '',
                                 'type': 'Current account', 'currency': 'AED',
                                 'opening_balance': f"{opening:.2f}" if opening is not None else '',
                                 'closing_balance': f"{closing:.2f}" if closing is not None else ''},
                'period': self._period(raw_text), 'transactions': transactions,
                'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _ref(p: str) -> str:
        m = re.search(r'CH# ?(\d+)', p) or re.search(r'\bRef: ?([A-Z0-9]+)', p)
        return m.group(1) if m else ''

    @staticmethod
    def _prove(raw_text: str, opening, closing, txns) -> Dict:
        """Opening + credits - debits = closing, and the header's own counts and totals."""
        def header(label):
            m = re.search(label + r'\s*:\s*(' + _AMT + r'|\d+)', raw_text)
            return _num(m.group(1)) if m else None
        dr = [float(t['withdrawal']) for t in txns if t['withdrawal']]
        cr = [float(t['deposit']) for t in txns if t['deposit']]
        checks = {
            'debit_count': (len(dr), header(r'Total Debit Txns')),
            'credit_count': (len(cr), header(r'Total Credit Txns')),
            'debit_total': (round(sum(dr), 2), header(r'Tot\. Debit Amnt\.')),
            'credit_total': (round(sum(cr), 2), header(r'Tot\. Credit Amnt\.')),
            'closing': (round((opening or 0) + sum(cr) - sum(dr), 2) if opening is not None else None, closing),
        }
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f"FAB_DOES_NOT_TIE:{k}:read {got} printed {printed}")
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    def _period(self, raw_text: str) -> str:
        m = re.search(r'Account Statement FROM (' + _DATE + r') TO (' + _DATE + r')', raw_text)
        return f"{self._date(m.group(1))} to {self._date(m.group(2))}" if m else 'N/A'
