"""
JPMorgan Chase (United States) Statement Parser
===============================================
The personal checking statement PDF (Chase Secure / Total Checking), Karr's USA line (usa-f5, 10 Dec 2026):

    January 01, 2025 through March 31, 2025
    Account Number: 000000000000000
    CHECKING SUMMARY
    INSTANCES AMOUNT                                  <- the INSTANCES column is not always printed
    Beginning Balance $1,000.00
    Deposits and Additions 3 500.00
    ATM & Debit Card Withdrawals 2 -120.00
    Electronic Withdrawals 1 -40.00
    Fees 1 -4.95
    Ending Balance 7 $1,335.05
    TRANSACTION DETAIL
    DATE DESCRIPTION AMOUNT BALANCE
    Beginning Balance $1,000.00
    01/03 Zelle Payment From ... 500.00 1,500.00       <- MM/DD, the description, ONE signed amount, the balance
    01/09 Card Purchase 01/09 ... Card -26.51 1,473.49
    9294                                               <- the description goes on
    Ending Balance $1,335.05

Every row prints the balance after it, so the reader takes the bank's own balance and proves itself:
each row's balance is the one before plus its amount, opening + rows = ending, and the deposits and the
withdrawals each against the summary.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_AMT = r'-?\$?[\d,]+\.\d{2}'
_ROW_RE = re.compile(r'^(\d{2})/(\d{2})\s+(.*?)\s+(' + _AMT + r')\s+(' + _AMT + r')$')
_DATED_RE = re.compile(r'^\d{2}/\d{2}')
_HAS_AMT_RE = re.compile(r'\d\.\d{2}\b')
_CREDIT_LINES = ('Deposits and Additions',)
_DEBIT_LINES = ('ATM & Debit Card Withdrawals', 'Electronic Withdrawals', 'Checks Paid', 'Other Withdrawals',
                'Fees', 'Fees and Other Withdrawals', 'Card Purchases', 'ATM Withdrawals')
_SUMMARY_RE = re.compile(r'^(' + '|'.join(re.escape(s) for s in sorted(_CREDIT_LINES + _DEBIT_LINES, key=len,
                                                                         reverse=True))
                         + r')(?:\s+\d+)?\s+(' + _AMT + r')$')
_NOISE_RE = re.compile(r'^(?:DATE DESCRIPTION AMOUNT BALANCE|\(continued\)|TRANSACTION DETAIL|Page \d+ of \d+|'
                       r'Account Number:|[A-Z][a-z]+ \d{2}, \d{4} through|Beginning Balance)')
_MONTHS = {m: i for i, m in enumerate(['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                                       'September', 'October', 'November', 'December'], 1)}


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(s.replace(',', '').replace('$', ''))
    except ValueError:
        return None


def _long_date(s: str) -> Optional[date]:
    m = re.match(r'([A-Z][a-z]+) (\d{1,2}), (\d{4})', s)
    if not m or m.group(1) not in _MONTHS:
        return None
    return date(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)))


class ChaseBankParser(BaseBankParser):
    BANK_CODE = "chase_bank"
    BANK_NAME = "JPMorgan Chase Bank"
    DETECTION_KEYWORDS = ["JPMorgan Chase Bank, N.A.", "Chase.com", "CHECKING SUMMARY"]
    # A row on another bank's statement can name "JPMorgan Chase Bank" (a card payment, a wire), so the
    # statement's own furniture has to be there too.
    DETECTION_RULES = [
        (r"(?m)^CHECKING SUMMARY", 3, True),
        (r"(?m)^DATE DESCRIPTION AMOUNT BALANCE", 2, True),
        (r"(?m)^[A-Z][a-z]+ \d{2}, \d{4} through [A-Z][a-z]+ \d{2}, \d{4}", 1, True),
        ("JPMorgan Chase Bank, N.A.", 1, False),
        ("Chase.com", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        period = re.search(r'([A-Z][a-z]+ \d{2}, \d{4}) through ([A-Z][a-z]+ \d{2}, \d{4})', text)
        start = _long_date(period.group(1)) if period else None
        end = _long_date(period.group(2)) if period else None
        opening = self._balance(text, 'Beginning')
        closing = self._balance(text, 'Ending')

        summary: Dict[str, float] = {}
        rows: List[Dict] = []
        unread: List[str] = []
        in_detail = False
        t: Optional[Dict] = None
        for raw in text.split('\n'):
            l = raw.strip()
            if not l:
                continue
            if not in_detail:
                m = _SUMMARY_RE.match(l)
                if m and m.group(1) not in summary:
                    summary[m.group(1)] = abs(_num(m.group(2)) or 0.0)
                if l.startswith('TRANSACTION DETAIL'):
                    in_detail = True
                continue
            if l.startswith('Ending Balance') or l.startswith('*end*transaction detail'):
                t = None
                in_detail = False
                continue
            if _NOISE_RE.match(l):
                continue
            r = _ROW_RE.match(l)
            if r:
                t = {'mm': int(r.group(1)), 'dd': int(r.group(2)), 'particulars': r.group(3),
                     'amount': _num(r.group(4)), 'balance': _num(r.group(5))}
                rows.append(t)
                continue
            if _DATED_RE.match(l) and _HAS_AMT_RE.search(l):
                unread.append(l[:5])  # a dated line with money that is not a row: say so, never guess
                t = None
                continue
            if t is not None:
                t['particulars'] += ' ' + l

        transactions: List[Dict] = []
        breaks = 0
        prev = opening
        for x in rows:
            amt = x['amount']
            if prev is not None and abs(round(prev + amt, 2) - x['balance']) >= 0.005:
                breaks += 1
            prev = x['balance']
            y = self._year(x['mm'], x['dd'], start, end)
            p = re.sub(r'\s+', ' ', x['particulars']).strip()
            transactions.append({'date': f"{x['dd']:02d}-{x['mm']:02d}-{y:04d}", 'particulars': p,
                                 'chq_ref': self._ref(p),
                                 'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                                 'deposit': f'{amt:.2f}' if amt > 0 else '',
                                 'balance': f"{x['balance']:.2f}"})

        proof = self._prove(opening, closing, summary, transactions, breaks)
        warnings = proof['warnings'] + ([f'{len(unread)} dated line(s) with money could not be read as a row: '
                                         + ', '.join(unread)] if unread else [])
        acct = re.search(r'Account Number:\s*(\d{6,})', text)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(1) if acct else '', 'account_holder': '',
                                 'branch': '', 'ifsc': '', 'type': 'Checking', 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{start:%d-%m-%Y} to {end:%d-%m-%Y}' if start and end else self._period(transactions)),
                'transactions': transactions, 'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _year(mm: int, dd: int, start: Optional[date], end: Optional[date]) -> int:
        if start is None or end is None:
            return (end or start or date.today()).year
        return start.year if (mm, dd) >= (start.month, start.day) else end.year

    @staticmethod
    def _balance(text: str, which: str) -> Optional[float]:
        m = re.search(r'(?m)^' + which + r' Balance(?:\s+\d+)?\s+(-?)\$(-?[\d,]+\.\d{2})', text)
        if not m:
            return None
        v = _num(m.group(2))
        return -abs(v) if (m.group(1) == '-' or m.group(2).startswith('-')) else v

    @staticmethod
    def _ref(p: str) -> str:
        m = (re.search(r'Transaction#: ?(\d{6,})', p) or re.search(r'\bPPD ID: ?(\d{6,})', p)
             or re.search(r'\bWeb ID: ?(\d{6,})', p))
        return m.group(1) if m else ''

    @staticmethod
    def _prove(opening, closing, summary, txns, breaks) -> Dict:
        """Opening + rows = ending, every printed balance against the one before, each side against the summary."""
        checks: Dict[str, Tuple] = {}
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        if txns:
            checks['last_row_balance'] = (float(txns[-1]['balance']), closing)
        checks['balance_chain'] = (breaks, 0)
        for side, names, got in (('credits', _CREDIT_LINES, cr), ('debits', _DEBIT_LINES, dr)):
            printed = [summary[n] for n in names if n in summary]
            if printed:
                checks[side] = (got, round(sum(printed), 2))
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'CHASE_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _period(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
