"""
Wells Fargo (United States) Statement Parser
============================================
The checking statement PDF (Everyday Checking and the like), Karr's USA line (usa-f5, 10 Dec 2026):

    Wells Fargo Everyday Checking
    January 9, 2023 Page 1 of 5                       <- the statement date: the year of the period's end
    Statement period activity summary Account number: 0000000000
    Beginning balance on 12/8 $179.24
    Deposits/Additions 3,133.93
    Withdrawals/Subtractions - 3,323.12
    Ending balance on 1/9 -$9.95
    Transaction history
    Check Deposits/ Withdrawals/ Ending daily
    Date Number Description Additions Subtractions balance
    12/8 Purchase authorized on 12/07 ... 27.31 151.93 <- M/D, the description, the amount, the day's balance
    Carrollton TX P547783120617601 Card 1002          <- the description goes on
    12/9 Money Transfer ... From ... 93.93            <- not the day's last row: no balance
    12/9 Purchase authorized on 12/08 ... 8.82 226.06
    Ending balance on 1/9 -9.95
    Totals $3,133.93 $3,323.12

The amount is printed with no sign: the column it sits in says which side it is, and a text read loses
the columns. So the reader takes the side from the balances the bank prints. A day's rows move the
balance from the last printed one to the day's: of every way to give each row a side, only those that
land on the printed balance are possible, and the words of the row (Purchase, Withdrawal, Fee, to, From,
Deposit, Credit) pick among them. Then it proves itself: every printed daily balance, opening + rows =
ending, and the deposits and the withdrawals each against the summary and the Totals line.
"""
import re
from datetime import date
from itertools import product
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_AMT = r'[\d,]+\.\d{2}'
_ROW_RE = re.compile(r'^(\d{1,2})/(\d{1,2})\s+(.*?)\s+(' + _AMT + r')(?:\s+(-?' + _AMT + r'))?$')
_DATED_RE = re.compile(r'^\d{1,2}/\d{1,2}\s')
_OUT_WORDS = re.compile(r'\b(?:Purchase authorized|Withdrawal|Fee|Zelle to|Transfer to|Payment to|Bill Pay|'
                        r'Check\b|Recurring Payment|ATM Withdrawal|Debit)', re.IGNORECASE)
_IN_WORDS = re.compile(r'\b(?:From|Deposit|Credit|Refund|Reversal|Payroll|Interest Payment|Return)\b',
                       re.IGNORECASE)
_MAX_SPLIT = 16  # rows in one day before the sides are taken from the words alone (2**16 ways)
_MONTHS = {m: i for i, m in enumerate(['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                                       'September', 'October', 'November', 'December'], 1)}


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(s.replace(',', '').replace('$', '').replace(' ', ''))
    except ValueError:
        return None


def _cents(v: float) -> int:
    return int(round(v * 100))


class WellsFargoBankParser(BaseBankParser):
    BANK_CODE = "wells_fargo_bank"
    BANK_NAME = "Wells Fargo"
    DETECTION_KEYWORDS = ["wellsfargo.com", "Wells Fargo Bank, N.A.", "Statement period activity summary"]
    # Another bank's row can name Wells Fargo (a transfer, a card payment): the furniture decides.
    DETECTION_RULES = [
        (r"Statement period activity summary", 3, True),
        (r"(?m)^Beginning balance on \d{1,2}/\d{1,2} -?\$", 2, True),
        (r"(?m)^Totals \$?[\d,]+\.\d{2} \$?[\d,]+\.\d{2}$", 1, True),
        ("wellsfargo.com", 1, False),
        ("Wells Fargo Bank, N.A.", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        sd = re.search(r'(?m)^([A-Z][a-z]+) (\d{1,2}), (\d{4})\s+P\s?a\s?g\s?e', text)
        end = (date(int(sd.group(3)), _MONTHS[sd.group(1)], int(sd.group(2)))
               if sd and sd.group(1) in _MONTHS else None)
        opening = self._summary_balance(text, 'Beginning')
        closing = self._summary_balance(text, 'Ending')
        dep = re.search(r'(?m)^Deposits/Additions\s+(' + _AMT + r')', text)
        wd = re.search(r'(?m)^Withdrawals/Subtractions\s+-?\s*(' + _AMT + r')', text)
        tot = re.search(r'(?m)^Totals \$?(' + _AMT + r') \$?(' + _AMT + r')$', text)

        rows: List[Dict] = []
        unread: List[str] = []
        in_history = False
        t: Optional[Dict] = None
        for raw in text.split('\n'):
            l = raw.strip()
            if not l:
                continue
            if l.startswith('Transaction history'):
                in_history = True
                continue
            if not in_history:
                continue
            if l.startswith('Ending balance on') or l.startswith('Totals '):
                in_history = False
                t = None
                continue
            if re.match(r'^(?:Check Deposits/|Date Number Description|Date Description|[A-Z][a-z]+ \d{1,2}, \d{4}'
                        r'\s+P\s?a\s?g\s?e|Transaction history \(continued\))', l):
                continue
            r = _ROW_RE.match(l)
            if r:
                t = {'mm': int(r.group(1)), 'dd': int(r.group(2)), 'particulars': r.group(3),
                     'amount': _num(r.group(4)), 'balance': _num(r.group(5))}
                rows.append(t)
                continue
            if _DATED_RE.match(l) and re.search(r'\d\.\d{2}\b', l):
                unread.append(l.split()[0])
                t = None
                continue
            if t is not None:
                t['particulars'] += ' ' + l

        guessed = self._sides(rows, opening)
        transactions: List[Dict] = []
        bal = opening
        per_row_printed = 0
        breaks = 0
        for x in rows:
            amt = x['amount'] * x['side']
            if bal is not None:
                bal = round(bal + amt, 2)
            y = self._year(x['mm'], x['dd'], end)
            p = re.sub(r'\s+', ' ', x['particulars']).strip()
            row = {'date': f"{x['dd']:02d}-{x['mm']:02d}-{y:04d}", 'particulars': p, 'chq_ref': self._ref(p),
                   'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                   'deposit': f'{amt:.2f}' if amt > 0 else '',
                   'balance': f'{bal:.2f}' if bal is not None else ''}
            if x['balance'] is not None:
                per_row_printed += 1
                if bal is not None and abs(bal - x['balance']) >= 0.005:
                    breaks += 1
                row['balance'] = f"{x['balance']:.2f}"
                bal = x['balance']
            else:
                row['balance_source'] = 'computed'
            transactions.append(row)

        proof = self._prove(opening, closing, dep, wd, tot, transactions, breaks)
        warnings = proof['warnings']
        if unread:
            warnings.append(f'{len(unread)} dated line(s) with money could not be read as a row: ' + ', '.join(unread))
        if guessed:
            warnings.append(f'{guessed} day(s) where the balances allow more than one side for a row: the side '
                            'was taken from the words of the row (the totals still prove the sum)')
        acct = re.search(r'Account number:\s*(\d{6,})', text)
        start = None
        b = re.search(r'Beginning balance on (\d{1,2})/(\d{1,2})', text)
        if b and end:
            mm, dd = int(b.group(1)), int(b.group(2))
            start = date(self._year(mm, dd, end), mm, dd)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(1) if acct else '', 'account_holder': '',
                                 'branch': '', 'ifsc': '', 'type': 'Checking', 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{start:%d-%m-%Y} to {end:%d-%m-%Y}' if start and end else self._period(transactions)),
                'transactions': transactions, 'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _hint(p: str) -> int:
        if _OUT_WORDS.search(p):
            return -1
        if _IN_WORDS.search(p):
            return 1
        return 0

    def _sides(self, rows: List[Dict], opening: Optional[float]) -> int:
        """Give every row its side (+1 in, -1 out): each run of rows up to a printed balance must land on it."""
        guessed = 0
        prev = opening
        group: List[Dict] = []
        for x in rows:
            group.append(x)
            if x['balance'] is None:
                continue
            if prev is None or len(group) > _MAX_SPLIT:
                for g in group:
                    g['side'] = -1 if self._hint(g['particulars']) <= 0 else 1
            else:
                delta = _cents(x['balance'] - prev)
                best, ties = None, 0
                for signs in product((1, -1), repeat=len(group)):
                    if sum(s * _cents(g['amount']) for s, g in zip(signs, group)) != delta:
                        continue
                    miss = sum(1 for s, g in zip(signs, group)
                               if self._hint(g['particulars']) and s != self._hint(g['particulars']))
                    if best is None or miss < best[0]:
                        best, ties = (miss, signs), 1
                    elif miss == best[0]:
                        ties += 1
                if best is None:  # no way lands on the balance: the words decide, the proof will say it
                    for g in group:
                        g['side'] = -1 if self._hint(g['particulars']) <= 0 else 1
                else:
                    for s, g in zip(best[1], group):
                        g['side'] = s
                    if ties > 1:
                        guessed += 1
            prev = x['balance']
            group = []
        for g in group:  # rows after the last printed balance
            g['side'] = -1 if self._hint(g['particulars']) <= 0 else 1
        return guessed

    @staticmethod
    def _year(mm: int, dd: int, end: Optional[date]) -> int:
        if end is None:
            return date.today().year
        return end.year if (mm, dd) <= (end.month, end.day) else end.year - 1

    @staticmethod
    def _summary_balance(text: str, which: str) -> Optional[float]:
        m = re.search(r'(?m)^' + which + r' balance on \d{1,2}/\d{1,2}\s+(-?)\s*\$(-?[\d,]+\.\d{2})', text)
        if not m:
            return None
        v = _num(m.group(2))
        return -abs(v) if (m.group(1) == '-' or m.group(2).startswith('-')) else v

    @staticmethod
    def _ref(p: str) -> str:
        m = re.search(r'Ref ?# ?([A-Za-z0-9]{6,})', p) or re.search(r'\b([PS]\d{15})\b', p)
        return m.group(1) if m else ''

    @staticmethod
    def _prove(opening, closing, dep, wd, tot, txns, breaks) -> Dict:
        checks: Dict[str, Tuple] = {}
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        checks['daily_balances'] = (breaks, 0)
        if dep:
            checks['credits'] = (cr, _num(dep.group(1)))
        if wd:
            checks['debits'] = (dr, _num(wd.group(1)))
        if tot:
            checks['totals_line_credits'] = (cr, _num(tot.group(1)))
            checks['totals_line_debits'] = (dr, _num(tot.group(2)))
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'WELLS_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _period(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
