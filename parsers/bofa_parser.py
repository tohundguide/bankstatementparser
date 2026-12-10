"""
Bank of America (United States) Statement Parser
================================================
The business and personal checking statement PDF (eStmt_YYYY-MM-DD.pdf), Karr's USA line (usa-f5, 10 Dec 2026):

    for August 1, 2023 to August 31, 2023 Account number: 0000 0000 0000
    Account summary
    Beginning balance on August 1, 2023 $1,000.00
    Deposits and other credits 500.00
    Withdrawals and other debits -200.00
    Checks -0.00
    Service fees -1.00 Average ledger balance: $1,100.00
    Ending balance on August 31, 2023 $1,299.00
    ...
    Deposits and other credits                      <- a section: its rows, then "Total deposits ..."
    Date Description Amount
    08/02/23 WIRE TYPE:WIRE IN ... 500.00             <- MM/DD/YY, the description, ONE signed amount
    SEQ:... ORIG:...                                  <- the description goes on
    Withdrawals and other debits
    08/03/23 PURCHASE 0802 ... -16.89
    Card account # XXXX XXXX XXXX 0000                <- a sub-heading inside the section: not a row
    Subtotal for card account # ... -$16.89
    Total withdrawals and other debits -$200.00
    Service fees
    08/03/23 External transfer fee ... -1.00
    Daily ledger balances
    Date Balance ($) Date Balance($) Date Balance ($)
    08/01 1,000.00 08/02 1,500.00 08/03 1,483.11       <- the end-of-day balance of every day money moved

No running balance is printed beside a row: the rows come grouped by section, not by date. The reader
puts them in date order, works the balance from the opening one, and proves itself against what the
statement prints about itself: the summary's figure for each section, each section's own total,
opening + credits - debits = ending, and the end-of-day balance of EVERY day in the daily ledger.
A row of 0.00 (a waived fee) moves no money and is not a line.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_AMT = r'-?[\d,]+\.\d{2}'
_ROW_RE = re.compile(r'^(\d{2})/(\d{2})/(\d{2}) (.*?)\s*(' + _AMT + r')$')
_CHECK_RE = re.compile(r'(\d{2})/(\d{2})/(\d{2}) (\d+)\*?\s+(' + _AMT + r')')
_LEDGER_LINE_RE = re.compile(r'^(?:\d{2}/\d{2} ' + _AMT + r'\s*)+$')
_LEDGER_RE = re.compile(r'(\d{2})/(\d{2}) (' + _AMT + r')')

_CREDIT_SECTIONS = ('Deposits and other credits', 'Deposits and other additions')
_DEBIT_SECTIONS = ('Withdrawals and other debits', 'Withdrawals and other subtractions',
                   'ATM and debit card subtractions', 'Other subtractions', 'Checks', 'Service fees')
_SECTIONS = _CREDIT_SECTIONS + _DEBIT_SECTIONS
_SECTION_RE = re.compile(r'^(' + '|'.join(re.escape(s) for s in _SECTIONS + ('Daily ledger balances',)) +
                         r')(?: - continued)?$')
_SUMMARY_RE = re.compile(r'^(' + '|'.join(re.escape(s) for s in _SECTIONS) + r') (' + _AMT + r')\b')
_TOTAL_RE = re.compile(r'^Total (' + '|'.join(re.escape(s.lower()) for s in _SECTIONS) + r') (-?)\$?(' + _AMT + r')$',
                       re.IGNORECASE)
# Ends the row before it (what follows is not its description).
_STOP_RE = re.compile(r'^(?:Total |Subtotal |Card account #|Note your Ending|Your checking account|'
                      r'Your (?:savings|money market) account)')
# Page furniture: skipped without ending the row (a description may go on over the page).
_NOISE_RE = re.compile(r'^(?:continued on the next page|Page \d+ of \d+|Date (?:Transaction )?[Dd]escription Amount|'
                       r'Date Check #|.* ! Account # .* ! .*|PULL: )')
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


class BofaBankParser(BaseBankParser):
    BANK_CODE = "bofa_bank"
    BANK_NAME = "Bank of America"
    DETECTION_KEYWORDS = ["bankofamerica.com", "Bank of America, N.A.", "Daily ledger balances"]
    # No single anchor: another bank's row can name "Bank of America, N.A." (a wire's beneficiary bank),
    # so only the statement's own furniture together reaches 4.
    DETECTION_RULES = [
        (r"^Beginning balance on [A-Z][a-z]+ \d{1,2}, \d{4} -?\$", 3, True),
        (r"^Daily ledger balances", 3, True),
        ("bankofamerica.com", 2, False),
        (r"Bank of America, N\.A\.", 2, True),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        period = re.search(r'for ([A-Z][a-z]+ \d{1,2}, \d{4}) to ([A-Z][a-z]+ \d{1,2}, \d{4})', text)
        start = _long_date(period.group(1)) if period else None
        end = _long_date(period.group(2)) if period else None
        opening = self._balance(text, 'Beginning')
        closing = self._balance(text, 'Ending')

        summary: Dict[str, float] = {}
        totals: Dict[str, float] = {}
        ledger: List[Tuple[int, int, float]] = []
        rows: List[Dict] = []
        zero_rows = 0
        section: Optional[str] = None
        t: Optional[Dict] = None
        n = 0

        def close_row():
            nonlocal t
            if t is not None:
                rows.append(t)
            t = None

        for raw in text.split('\n'):
            l = raw.strip()
            if not l:
                continue
            s = _SECTION_RE.match(l)
            if s:
                close_row()
                section = s.group(1)
                continue
            if section is None:
                m = _SUMMARY_RE.match(l)
                if m and m.group(1) not in summary:
                    summary[m.group(1)] = abs(_num(m.group(2)) or 0.0)
                continue
            if section == 'Daily ledger balances':
                if _LEDGER_LINE_RE.match(l):
                    ledger += [(int(a), int(b), _num(c)) for a, b, c in _LEDGER_RE.findall(l)]
                elif not l.startswith('Date Balance'):
                    section = None
                continue
            tm = _TOTAL_RE.match(l)
            if tm:
                close_row()
                name = next(x for x in _SECTIONS if x.lower() == tm.group(1).lower())
                totals[name] = abs(_num(tm.group(3)) or 0.0)
                continue
            if _STOP_RE.match(l):
                close_row()
                continue
            if _NOISE_RE.match(l):
                continue
            if section == 'Checks':
                hits = _CHECK_RE.findall(l)
                if hits:
                    close_row()
                    for mm, dd, yy, no, amt in hits:
                        n += 1
                        rows.append({'_d': (2000 + int(yy), int(mm), int(dd)), '_n': n, '_section': section,
                                     'particulars': f'Check {no}', 'chq_ref': no, '_amount': -abs(_num(amt))})
                    continue
            r = _ROW_RE.match(l)
            if r:
                close_row()
                amt = _num(r.group(5))
                if amt is None or abs(amt) < 0.005:
                    zero_rows += 1
                    continue
                n += 1
                t = {'_d': (2000 + int(r.group(3)), int(r.group(1)), int(r.group(2))), '_n': n, '_section': section,
                     'particulars': r.group(4), 'chq_ref': '', '_amount': amt}
                continue
            if t is not None:
                t['particulars'] += ' ' + l
        close_row()

        rows.sort(key=lambda x: (x['_d'], x['_n']))
        printed_day = {(mm, dd): v for mm, dd, v in ledger}
        last_of_day = {(x['_d'][1], x['_d'][2]): i for i, x in enumerate(rows)}
        bal = opening
        per_day: Dict[Tuple[int, int], float] = {}
        transactions: List[Dict] = []
        for i, x in enumerate(rows):
            amt = x['_amount']
            if x['_section'] in _DEBIT_SECTIONS:
                amt = -abs(amt)
            elif x['_section'] in _CREDIT_SECTIONS:
                amt = abs(amt)
            if bal is not None:
                bal = round(bal + amt, 2)
                per_day[(x['_d'][1], x['_d'][2])] = bal
            y, m, d = x['_d']
            p = re.sub(r'\s+', ' ', x['particulars']).strip()
            row = {'date': f'{d:02d}-{m:02d}-{y:04d}', 'particulars': p,
                   'chq_ref': x['chq_ref'] or self._ref(p),
                   'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                   'deposit': f'{amt:.2f}' if amt > 0 else '',
                   'balance': f'{bal:.2f}' if bal is not None else '',
                   '_section': x['_section']}
            # The day's last row carries the end-of-day balance the bank printed (so a checker that ties
            # each printed balance to the one before tests something real); a row inside the day is worked.
            if last_of_day.get((m, d)) == i and (m, d) in printed_day:
                row['balance'] = f'{printed_day[(m, d)]:.2f}'
            else:
                row['balance_source'] = 'computed'
            transactions.append(row)

        proof = self._prove(opening, closing, summary, totals, ledger, per_day, transactions)
        for x in transactions:
            x.pop('_section')
        holder = re.search(r'^(.+?) ! Account # ', text, re.MULTILINE)
        acct = re.search(r'Account number: ([\d ]{4,})', text)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(1).replace(' ', '') if acct else '',
                                 'account_holder': holder.group(1).strip() if holder else '',
                                 'branch': '', 'ifsc': '', 'type': 'Checking', 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{start:%d-%m-%Y} to {end:%d-%m-%Y}' if start and end else self._period(transactions)),
                'transactions': transactions, 'proof': proof['checks'],
                'warnings': proof['warnings'] + ([f'{zero_rows} row(s) of 0.00 (a fee the bank waived) were left out: they move no money']
                                                if zero_rows else [])}

    @staticmethod
    def _balance(text: str, which: str) -> Optional[float]:
        m = re.search(which + r' balance on [A-Z][a-z]+ \d{1,2}, \d{4} (-?)\$(-?[\d,]+\.\d{2})', text)
        if not m:
            return None
        v = _num(m.group(2))
        return -abs(v) if (m.group(1) == '-' or m.group(2).startswith('-')) else v

    @staticmethod
    def _ref(p: str) -> str:
        m = (re.search(r'\bTRN:(\d{8,})', p) or re.search(r'Confirmation# ?([A-Za-z0-9]{6,})', p)
             or re.search(r'\bID:([A-Z0-9]{6,})', p))
        return m.group(1) if m else ''

    @staticmethod
    def _prove(opening, closing, summary, totals, ledger, per_day, txns) -> Dict:
        """The summary per section, each section's total, the ending balance and every daily ledger balance."""
        checks: Dict[str, Tuple] = {}
        for name in _SECTIONS:
            got = round(sum(float(t['withdrawal'] or 0) + float(t['deposit'] or 0)
                            for t in txns if t['_section'] == name), 2)
            if name in summary:
                checks[f'summary:{name}'] = (got, summary[name])
            if name in totals:
                checks[f'total:{name}'] = (got, totals[name])
        cr = sum(float(t['deposit'] or 0) for t in txns)
        dr = sum(float(t['withdrawal'] or 0) for t in txns)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        # All credits and all debits against the summary, under the contract's own check names.
        for side, names, got in (('credits', _CREDIT_SECTIONS, cr), ('debits', _DEBIT_SECTIONS, dr)):
            printed = [summary[n] for n in names if n in summary]
            if printed:
                checks[side] = (round(got, 2), round(sum(abs(v) for v in printed), 2))
        for mm, dd, printed in ledger:
            got = per_day.get((mm, dd))
            if got is None and opening is not None and not [k for k in per_day if k <= (mm, dd)]:
                got = opening  # the first day, before any row: the opening balance
            checks[f'ledger:{mm:02d}/{dd:02d}'] = (got, printed)
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'BOFA_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _period(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
