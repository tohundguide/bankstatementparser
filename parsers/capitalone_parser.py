"""
Capital One (United States) Statement Parser
============================================
The 360 bank statement PDF (360 Checking, 360 Performance Savings), Karr's USA line (usa-f5, 10 Dec 2026):

    Here's your July 2023 bank statement.
    Jul 1 - Jul 31, 2023                                  <- the period; "Dec 15, 2023 - Jan 14, 2024" across a year
    ACCOUNT NAME Jul 1 Jul 31 THIS PERIOD
    360 Checking...0000 $1,500.00 $686.95 ...             <- the account summary: opening and closing
    All Accounts $1,500.00 $686.95
    DATE DESCRIPTION CATEGORY AMOUNT BALANCE
    Jul 1 Opening Balance $1,500.00
    Jul 3 Deposit from DEMO PAYER Credit + $0.05 $1,500.05     <- Mon D, the description, Credit/Debit,
    Jul 10 Withdrawal from DEMO SHOP Debit - $200.26 $1,299.79    a signed amount and the balance after it
    Jul 31 Closing Balance $686.95

Every row prints its sign and the balance after it, so the reader takes the bank's own figures and proves
itself: each balance is the one before plus the row, opening + rows = closing, and the summary page's
opening and closing against the detail. A statement can hold more than one account: each one has its own
Opening/Closing block, proved on its own, and the reader says so.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_MON = r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)'
_BAL = r'(-?\$-?[\d,]+\.\d{2})'
_ROW_RE = re.compile(r'^' + _MON + r' (\d{1,2})\s+(.*?)\s+(?:(?:Credit|Debit)\s+)?([+-])\s*\$([\d,]+\.\d{2})\s+'
                     + _BAL + r'$')
_OPEN_RE = re.compile(r'^' + _MON + r' (\d{1,2}) Opening Balance\s+' + _BAL + r'$')
_CLOSE_RE = re.compile(r'^' + _MON + r' (\d{1,2}) Closing Balance\s+' + _BAL + r'$')
_DATED_RE = re.compile(r'^' + _MON + r' \d{1,2}\b')
_HAS_AMT_RE = re.compile(r'\d\.\d{2}\b')
_NOISE_RE = re.compile(r'^(?:DATE DESCRIPTION CATEGORY AMOUNT BALANCE|Page \d+ of \d+|capitalone\.com\b|'
                       r'.*STATEMENT PERIOD$|' + _MON + r' \d{1,2}(?:, \d{4})? - ' + _MON + r' \d{1,2}, \d{4}$)')
_PERIOD_RE = re.compile(_MON + r' (\d{1,2})(?:, (\d{4}))? - ' + _MON + r' (\d{1,2}), (\d{4})')
_MONTHS = {m: i for i, m in enumerate(['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct',
                                       'Nov', 'Dec'], 1)}


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    neg = '-' in s
    try:
        v = float(s.replace(',', '').replace('$', '').replace('-', ''))
    except ValueError:
        return None
    return -v if neg else v


class CapitalOneBankParser(BaseBankParser):
    BANK_CODE = "capital_one_bank"
    BANK_NAME = "Capital One"
    DETECTION_KEYWORDS = ["capitalone.com", "DATE DESCRIPTION CATEGORY AMOUNT BALANCE"]
    # A row on another bank's statement can name Capital One (a card payment, a transfer), so the
    # statement's own furniture has to be there too.
    DETECTION_RULES = [
        (r"(?m)^DATE DESCRIPTION CATEGORY AMOUNT BALANCE", 3, True),
        (r"(?m)^" + _MON + r" \d{1,2} Opening Balance", 1, True),
        (r"Here's your [A-Z][a-z]+ \d{4} bank statement", 1, True),
        (r"(?m)^360 (?:Checking|Performance Savings)", 1, True),
        ("capitalone.com", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        start, end = self._period(text)

        blocks: List[Dict] = []
        unread: List[str] = []
        b: Optional[Dict] = None
        t: Optional[Dict] = None
        for raw in text.split('\n'):
            l = raw.strip()
            if not l:
                continue
            m = _OPEN_RE.match(l)
            if m:
                b = {'opening': _num(m.group(3)), 'closing': None, 'rows': []}
                blocks.append(b)
                t = None
                continue
            if b is None:
                continue
            m = _CLOSE_RE.match(l)
            if m:
                b['closing'] = _num(m.group(3))
                b = None
                t = None
                continue
            if _NOISE_RE.match(l):
                continue
            r = _ROW_RE.match(l)
            if r:
                amt = _num(r.group(5))
                t = {'mm': _MONTHS[r.group(1)], 'dd': int(r.group(2)), 'particulars': r.group(3),
                     'amount': amt if r.group(4) == '+' else -amt, 'balance': _num(r.group(6))}
                b['rows'].append(t)
                continue
            if _DATED_RE.match(l) and _HAS_AMT_RE.search(l):
                unread.append(l[:6])  # a dated line with money that is not a row: say so, never guess
                t = None
                continue
            if t is not None:
                t['particulars'] += ' ' + l

        transactions: List[Dict] = []
        breaks = 0
        for blk in blocks:
            prev = blk['opening']
            for x in blk['rows']:
                if prev is not None and abs(round(prev + x['amount'], 2) - x['balance']) >= 0.005:
                    breaks += 1
                prev = x['balance']
                y = self._year(x['mm'], x['dd'], start, end)
                p = re.sub(r'\s+', ' ', x['particulars']).strip()
                amt = x['amount']
                transactions.append({'date': f"{x['dd']:02d}-{x['mm']:02d}-{y:04d}", 'particulars': p,
                                     'chq_ref': '',
                                     'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                                     'deposit': f'{amt:.2f}' if amt > 0 else '',
                                     'balance': f"{x['balance']:.2f}"})

        opening = round(sum(x['opening'] for x in blocks), 2) if blocks and all(
            x['opening'] is not None for x in blocks) else None
        closing = round(sum(x['closing'] for x in blocks), 2) if blocks and all(
            x['closing'] is not None for x in blocks) else None
        proof = self._prove(text, blocks, opening, closing, transactions, breaks)
        warnings = list(proof['warnings'])
        if len(blocks) > 1:
            warnings.append(f'CAPONE_MANY_ACCOUNTS:{len(blocks)} accounts in one statement, each proved on its '
                            'own; import each account to its own bank account in Karr')
        if unread:
            warnings.append(f'{len(unread)} dated line(s) with money could not be read as a row: ' + ', '.join(unread))
        acct = re.search(r'(?m)^(360 [A-Za-z ]+?) - (\d{6,})$', text)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(2) if acct else '', 'account_holder': '',
                                 'branch': '', 'ifsc': '',
                                 'type': ('Savings' if acct and 'Savings' in acct.group(1) else 'Checking'),
                                 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{start:%d-%m-%Y} to {end:%d-%m-%Y}' if start and end else self._span(transactions)),
                'transactions': transactions, 'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _period(text: str) -> Tuple[Optional[date], Optional[date]]:
        m = _PERIOD_RE.search(text)
        if not m:
            return None, None
        ey = int(m.group(6))
        sm, em = _MONTHS[m.group(1)], _MONTHS[m.group(4)]
        sy = int(m.group(3)) if m.group(3) else (ey - 1 if sm > em else ey)
        try:
            return date(sy, sm, int(m.group(2))), date(ey, em, int(m.group(5)))
        except ValueError:
            return None, None

    @staticmethod
    def _year(mm: int, dd: int, start: Optional[date], end: Optional[date]) -> int:
        if start is None or end is None:
            return (end or start or date.today()).year
        return start.year if (mm, dd) >= (start.month, start.day) else end.year

    @staticmethod
    def _prove(text, blocks, opening, closing, txns, breaks) -> Dict:
        """Opening + rows = closing, every printed balance against the one before, the summary page against
        the detail."""
        checks: Dict[str, Tuple] = {}
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        if len(blocks) == 1 and blocks[0]['rows']:
            checks['last_row_balance'] = (blocks[0]['rows'][-1]['balance'], closing)
        checks['balance_chain'] = (breaks, 0)
        allacc = re.search(r'(?m)^All Accounts\s+' + _BAL + r'\s+' + _BAL, text)
        if allacc:
            checks['summary_opening'] = (opening, _num(allacc.group(1)))
            checks['summary_closing'] = (closing, _num(allacc.group(2)))
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'CAPONE_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _span(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
