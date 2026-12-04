"""
Riyad Bank (Saudi Arabia) Statement Parser
==========================================
The bilingual "Account Statement" in SAR (Karr's saudi-bank, sk-2, 4 Dec 2026):

    Customer Name(English) <NAME> (<arabic>)
    AccountNumber 0000000000000
    IBAN Number SA0020000000000000000000          <- bank code 20 = Riyad Bank
    Currency SAR
    OpeningBalance ClosingBalance
    No Total Amount No Total Amount
    42,005.05 48 92,352.70 2 71,515.93 21,168.28  <- opening, debits (count, total), credits (count, total), closing
    Hijri Gregorian TransactionDetail Debit Credit Balance
    23-05-1448 2026-11-04 FROM APPLE PAY - Riyad Bank <arabic> 15.000 41,990.05
    12:52:36 26/11/04 489075 CARD NO                                    <- the description goes on
    To Verify,Please scan the below QR code: ...                        <- each page's foot: not a row
    Reference Number 0000 ...
    Dec 4, 2026

A row carries the Hijri date and the Gregorian date of the same day; the Gregorian one is the line's date.
One amount is printed per row (three decimals) and its side is not in the text, so the running balance
decides it, as for FAB. The reader proves itself against the header: the debit and credit counts and
totals and opening + credits - debits = closing. Arabic words come out of the PDF as presentation forms
in reverse order and are dropped from the description; the English beside them is kept.
"""
import re
from typing import Dict, List, Optional

from parsers.base_parser import BaseBankParser


_ARABIC_RE = re.compile(r'[؀-ۿﭐ-﷿ﹰ-﻿]+')
_AMT3 = r'[\d,]+\.\d{2,3}'
_AMT = r'-?[\d,]+\.\d{2}'
_ROW_RE = re.compile(r'^(\d{2}-\d{2}-1[34]\d{2}) (\d{4}-\d{2}-\d{2}) (.*?)\s*(' + _AMT3 + r') (' + _AMT + r')$')
_SUMMARY_RE = re.compile(r'^(' + _AMT + r') (\d+) (' + _AMT + r') (\d+) (' + _AMT + r') (' + _AMT + r')$')
_NOISE_RE = re.compile(
    r'^(?:Hijri Gregorian|To Verify|Seal$|Reference Number|[A-Z][a-z]{2} \d{1,2}, \d{4}$|Account Statement$)'
)


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(s.replace(',', ''))
    except ValueError:
        return None


def _latin(line: str) -> str:
    """The line without its Arabic words (they come out reversed and broken), spaces tidied."""
    return re.sub(r'\s+', ' ', _ARABIC_RE.sub(' ', line)).strip(' -:')


class RiyadBankParser(BaseBankParser):
    BANK_CODE = "riyad_sa"
    BANK_NAME = "Riyad Bank"
    DETECTION_KEYWORDS = ["Hijri Gregorian TransactionDetail", "IBAN Number SA", "OpeningBalance"]
    DETECTION_RULES = [
        # The statement's own IBAN: Saudi IBANs carry the bank's code in places 5-6, and Riyad Bank's is 20.
        # Rows of other banks' statements can name "Riyad Bank", the IBAN line cannot.
        (r"IBAN Number SA\d{2}20\d{18}", 10, True),
        (r"Hijri Gregorian TransactionDetail Debit Credit Balance", 3, True),
        ("OpeningBalance ClosingBalance", 1, False),
    ]
    NEGATIVE_RULES = [
        # Another Saudi bank's statement with the same bilingual table: its IBAN carries its own bank code.
        (r"IBAN Number SA\d{2}(?!20)\d{2}\d{18}", -20, True),
    ]

    @staticmethod
    def _date(iso: str) -> str:
        y, m, d = iso.split('-')
        return f"{d}-{m}-{y}"

    def parse(self, raw_text: str) -> Dict:
        summary = None
        transactions: List[Dict] = []
        t: Optional[Dict] = None
        started = False
        for raw in raw_text.split('\n'):
            l = raw.strip()
            if not l:
                continue
            if summary is None:
                s = _SUMMARY_RE.match(l)
                if s:
                    summary = s
                    continue
            if l.startswith('Hijri Gregorian'):
                started = True
                continue
            if not started or _NOISE_RE.match(l):
                continue
            r = _ROW_RE.match(l)
            if r:
                if t is not None:
                    transactions.append(t)
                t = {'date': self._date(r.group(2)), 'hijri': r.group(1), 'particulars': _latin(r.group(3)),
                     'chq_ref': '', '_amount': _num(r.group(4)), '_balance': _num(r.group(5))}
                continue
            if t is not None:
                rest = _latin(l)
                if rest:
                    t['particulars'] += ' ' + rest
        if t is not None:
            transactions.append(t)

        opening = _num(summary.group(1)) if summary else None
        closing = _num(summary.group(6)) if summary else None
        warnings: List[str] = []
        prev = opening
        for x in transactions:
            amt, bal = x.pop('_amount'), x.pop('_balance')
            x.pop('hijri')
            x['particulars'] = re.sub(r'\s+', ' ', x['particulars']).strip()
            x['chq_ref'] = self._ref(x['particulars'])
            side = None
            if prev is not None and amt is not None and bal is not None:
                if abs(prev + amt - bal) < 0.005:
                    side = 'credit'
                elif abs(prev - amt - bal) < 0.005:
                    side = 'debit'
            if side is None:
                warnings.append(f"RIYAD_BALANCE_BREAK:{x['date']}:{x['particulars'][:40]}")
                side = 'credit' if (prev is not None and bal is not None and bal >= prev) else 'debit'
            x['withdrawal'] = f"{amt:.2f}" if side == 'debit' else ''
            x['deposit'] = f"{amt:.2f}" if side == 'credit' else ''
            x['balance'] = f"{bal:.2f}" if bal is not None else ''
            prev = bal if bal is not None else prev

        proof = self._prove(summary, opening, closing, transactions)
        warnings += proof['warnings']
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': self._field(raw_text, r'AccountNumber (\d+)'),
                                 'account_holder': self._field(raw_text, r'Customer Name\(English\) ([A-Z][A-Z .\'-]+?)(?: \(|$)'),
                                 'branch': self._field(raw_text, r'^Branch ([A-Za-z .-]+)$'),
                                 'ifsc': '', 'iban': self._field(raw_text, r'IBAN Number (SA\d{22})'),
                                 'type': 'Account', 'currency': self._field(raw_text, r'^Currency ([A-Z]{3})$') or 'SAR',
                                 'opening_balance': f"{opening:.2f}" if opening is not None else '',
                                 'closing_balance': f"{closing:.2f}" if closing is not None else ''},
                'period': self._period(transactions), 'transactions': transactions,
                'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _field(raw_text: str, pattern: str) -> str:
        m = re.search(pattern, raw_text, re.MULTILINE)
        return m.group(1).strip() if m else ''

    @staticmethod
    def _ref(p: str) -> str:
        m = re.search(r'\bREF:? ?([A-Z0-9]{8,})', p) or re.search(r'\bNUM ([0-9]{8,})', p)
        return m.group(1) if m else ''

    @staticmethod
    def _prove(summary, opening, closing, txns) -> Dict:
        """The header's counts and totals, and opening + credits - debits = closing."""
        dr = [float(t['withdrawal']) for t in txns if t['withdrawal']]
        cr = [float(t['deposit']) for t in txns if t['deposit']]
        g = (lambda i, f=_num: f(summary.group(i)) if summary else None)
        checks = {
            'debit_count': (len(dr), g(2, int)),
            'debit_total': (round(sum(dr), 2), g(3)),
            'credit_count': (len(cr), g(4, int)),
            'credit_total': (round(sum(cr), 2), g(5)),
            'closing': (round((opening or 0) + sum(cr) - sum(dr), 2) if opening is not None else None, closing),
        }
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f"RIYAD_DOES_NOT_TIE:{k}:read {got} printed {printed}")
        return {'checks': {k: {'read': gt, 'printed': p} for k, (gt, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _period(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
