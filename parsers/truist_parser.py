"""
Truist Bank (United States) Statement Parser
============================================
The Truist deposit statement PDF (checking, savings, money market), Karr's USA line (usa-f5, 10 Dec 2026):

    BACK TO BASICS 1234567890                                   <- the account's name and number
    Account summary                                             <- one block per account
    Your previous balance as of 07/06/2022 $860.88
    Checks - 0.00
    Other withdrawals, debits and service charges - 12,620.07
    Deposits, credits and interest + 13,985.29
    Your new balance as of 08/04/2022 = $503.34
    Other withdrawals, debits and service charges               <- a section; its side is in its name
    DATE DESCRIPTION AMOUNT($)
    07/07 INTERNET PAYMENT TO DEMO 10.00
    Total other withdrawals, debits and service charges = $12,620.07
    Checks
    DATE CHECK # AMOUNT($) DATE CHECK # AMOUNT($)               <- checks sit two or three to a line
    07/12 *1001 200.00 07/19 1002 45.00

Rows print no sign and no balance: the side is the section's ("Deposits, credits and interest" in, "Checks"
and "Other withdrawals, debits and service charges" out). So the reader proves itself on everything the bank
printed: previous + deposits - checks - withdrawals = new balance, each side against the account summary and
each section against its own "Total ... = $X" line. More than one account: each block is read on its own and
the reader says so. The years come from the summary's two dates.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_AMT = r'(\d[\d,]*\.\d{2})'
_MONEY = r'(-?)\s*\$?\s*(-?)\s*' + _AMT
_PREV_RE = re.compile(r'Your previous balance as of (\d{2})/(\d{2})/(\d{4})\s*' + _MONEY)
_NEW_RE = re.compile(r'Your new balance as of (\d{2})/(\d{2})/(\d{4})\s*=?\s*' + _MONEY)
_SUM_CHECKS_RE = re.compile(r'^Checks\b.*?-\s*\$?' + _AMT + r'$')
_SUM_OUT_RE = re.compile(r'^Other withdrawals, debits and service charges\s*-\s*\$?' + _AMT + r'$')
_SUM_IN_RE = re.compile(r'^Deposits, credits and interest\s*\+\s*\$?' + _AMT + r'$')
_SECTIONS = (('Checks', -1), ('Other withdrawals, debits and service charges', -1),
             ('Deposits, credits and interest', 1))
_TOTAL_RE = re.compile(r'^Total (checks|other withdrawals|deposits)[^=]*=\s*\$?\s*' + _AMT)
_ROW_RE = re.compile(r'^(\d{2})/(\d{2})[\s_|]+(.+?)\s+' + _AMT + r'$')
_CHECK_RE = re.compile(r'(\d{2})/(\d{2})[\s_|]+[*\s]*(\d{1,7})\s*[*^]?\s+' + _AMT)
_ACCT_RE = re.compile(r'^[=\W]*([A-Z][A-Z0-9&\'/ -]{2,60}?)\s+(\d{4,})(?:\s+\(continued\))?$')
_NOISE_RE = re.compile(r'^(?:[=\W]*PAGE \d+ OF \d+.*|.*\(continued\)$|DATE\b.*AMOUNT.*|.*Page ?\d+ ?of ?\d+.*)$', re.I)


def _money(m, k: int) -> float:
    """The amount at group k+2 of a _MONEY match, negative when a '-' stands before or after the '$'."""
    v = float(m.group(k + 2).replace(',', ''))
    return -v if (m.group(k) or m.group(k + 1)) else v


class TruistBankParser(BaseBankParser):
    BANK_CODE = "truist_bank"
    BANK_NAME = "Truist Bank"
    DETECTION_KEYWORDS = ["Truist.com", "Your previous balance as of"]
    # A row on another bank's statement can name Truist (a transfer, a card payment), so the statement's own
    # furniture has to be there too.
    DETECTION_RULES = [
        (r"844[-) ]*4TRUIST", 2, True),
        (r"Your previous balance as of \d{2}/\d{2}/\d{4}", 1, True),
        (r"Your new balance as of \d{2}/\d{2}/\d{4}", 1, True),
        (r"(?m)^Deposits, credits and interest$", 1, True),
        (r"(?m)^Other withdrawals, debits and service charges$", 1, True),
        ("Truist.com", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        lines = [l.strip() for l in text.split('\n') if l.strip()]

        blocks: List[Dict] = []
        unread: List[str] = []
        b: Optional[Dict] = None
        section: Optional[Dict] = None
        t: Optional[Dict] = None
        held: Optional[Tuple[str, str, str]] = None   # a dated line whose amount is on the next line
        prev_line = ''

        for l in lines:
            if re.match(r'^[=\W]*Account summary$', l, re.I):
                b = {'acct': '', 'name': '', 'start': None, 'end': None, 'figs': {}, 'rows': [], 'sections': []}
                a = _ACCT_RE.match(prev_line)
                if a:
                    b['name'], b['acct'] = a.group(1).strip(), a.group(2)
                blocks.append(b)
                section, t = None, None
                continue
            prev_line = l
            if b is None:
                continue
            m = _PREV_RE.search(l)
            if m:
                b['start'] = self._date(m.group(3), m.group(1), m.group(2))
                b['figs']['opening'] = _money(m, 4)
                continue
            m = _NEW_RE.search(l)
            if m:
                b['end'] = self._date(m.group(3), m.group(1), m.group(2))
                b['figs']['closing'] = _money(m, 4)
                continue
            if section is None:
                for rx, key in ((_SUM_CHECKS_RE, 'checks'), (_SUM_OUT_RE, 'other'), (_SUM_IN_RE, 'deposits')):
                    m = rx.match(l)
                    if m and key not in b['figs']:
                        b['figs'][key] = float(m.group(1).replace(',', ''))
                        break
                else:
                    m = None
                if m:
                    continue
            head = re.sub(r'\s*\(continued\)$', '', l)
            hit = [s for s in _SECTIONS if s[0] == head]
            if hit:
                same = [x for x in b['sections'] if x['name'] == hit[0][0]]
                section = same[-1] if same else {'name': hit[0][0], 'side': hit[0][1], 'total': None,
                                                 'rows': 0, 'sum': 0.0}
                if not same:
                    b['sections'].append(section)
                t = None
                continue
            m = _TOTAL_RE.match(l)
            if m:
                if section is not None:
                    section['total'] = float(m.group(2).replace(',', ''))
                section, t = None, None
                continue
            if section is None or _NOISE_RE.match(l):
                t = None if section is None else t
                continue
            if section['name'] == 'Checks':
                found = _CHECK_RE.findall(l)
                if found:
                    for mm, dd, no, amt in found:
                        a = float(amt.replace(',', ''))
                        b['rows'].append({'mm': int(mm), 'dd': int(dd), 'particulars': f'Check {no}', 'chq': no,
                                          'amount': -a})
                        section['rows'] += 1
                        section['sum'] += a
                    t = None
                    continue
            else:
                r = _ROW_RE.match(l)
                if r is None and held is not None and not re.match(r'^\d{2}/\d{2}\b', l):
                    r = _ROW_RE.match(f'{held[0]}/{held[1]} {held[2]} {l}')
                held = None
                if r is None:
                    h = re.match(r'^(\d{2})/(\d{2})[\s_|]+(.*[A-Za-z].*)$', l)
                    if h and not re.search(r'\d\.\d{2}\b', l):
                        held, t = (h.group(1), h.group(2), h.group(3)), None
                        continue
                if r:
                    a = float(r.group(4).replace(',', ''))
                    t = {'mm': int(r.group(1)), 'dd': int(r.group(2)), 'chq': '',
                         'particulars': r.group(3).strip(' _|'), 'amount': a * section['side']}
                    b['rows'].append(t)
                    section['rows'] += 1
                    section['sum'] += a
                    continue
            if re.match(r'^\d{2}/\d{2}\b', l) or re.search(r'\d\.\d{2}$', l):
                unread.append(l[:5])  # a line with money that is not a row: say so, never guess
                t = None
                continue
            if t is not None and len(l) <= 80:
                t['particulars'] += ' ' + l

        transactions: List[Dict] = []
        for blk in blocks:
            rows = sorted(blk['rows'], key=lambda x: self._when(x['mm'], x['dd'], blk['start'], blk['end']))
            for x in rows:
                d = self._when(x['mm'], x['dd'], blk['start'], blk['end'])
                amt = x['amount']
                transactions.append({'date': f'{d:%d-%m-%Y}',
                                     'particulars': re.sub(r'\s+', ' ', x['particulars']).strip(),
                                     'chq_ref': x['chq'],
                                     'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                                     'deposit': f'{amt:.2f}' if amt > 0 else '',
                                     'balance': ''})

        have = bool(blocks) and all('opening' in blk['figs'] and 'closing' in blk['figs'] for blk in blocks)
        opening = round(sum(blk['figs']['opening'] for blk in blocks), 2) if have else None
        closing = round(sum(blk['figs']['closing'] for blk in blocks), 2) if have else None
        proof = self._prove(blocks, opening, closing, transactions)
        warnings = list(proof['warnings'])
        if len(blocks) > 1:
            warnings.append(f'TRUIST_MANY_ACCOUNTS:{len(blocks)} accounts in one statement; '
                            'import each account to its own bank account in Karr')
        if unread:
            warnings.append(f'{len(unread)} line(s) with money could not be read as a row: ' + ', '.join(unread))
        first = blocks[0] if blocks else None
        start = min((blk['start'] for blk in blocks if blk['start']), default=None)
        end = max((blk['end'] for blk in blocks if blk['end']), default=None)
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': first['acct'] if first else '', 'account_holder': '',
                                 'branch': '', 'ifsc': '',
                                 'type': ('Savings' if first and re.search(r'SAVINGS|MONEY MARKET|MM\b',
                                                                           first['name']) else 'Checking'),
                                 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{start:%d-%m-%Y} to {end:%d-%m-%Y}' if start and end else self._span(transactions)),
                'transactions': transactions, 'proof': proof['checks'], 'warnings': warnings}

    @staticmethod
    def _date(y: str, m: str, d: str) -> Optional[date]:
        try:
            return date(int(y), int(m), int(d))
        except ValueError:
            return None

    @staticmethod
    def _when(mm: int, dd: int, start: Optional[date], end: Optional[date]) -> date:
        if start is None or end is None:
            y = (end or start or date.today()).year
        else:
            y = start.year if (mm, dd) >= (start.month, start.day) else end.year
        try:
            return date(y, mm, dd)
        except ValueError:
            return date(y, mm, 28)

    @staticmethod
    def _prove(blocks, opening, closing, txns) -> Dict:
        """Previous + rows = new balance, each side against the account summary, each section against its own
        Total line."""
        checks: Dict[str, Tuple] = {}
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        if blocks and all('deposits' in blk['figs'] for blk in blocks):
            checks['credits'] = (cr, round(sum(blk['figs']['deposits'] for blk in blocks), 2))
        if blocks and all('other' in blk['figs'] for blk in blocks):
            checks['debits'] = (dr, round(sum(blk['figs']['other'] + blk['figs'].get('checks', 0.0)
                                              for blk in blocks), 2))
        secs = [s for blk in blocks for s in blk['sections']]
        if secs:
            checks['section_totals'] = (round(sum(s['sum'] for s in secs), 2),
                                        round(sum(s['total'] for s in secs if s['total'] is not None), 2)
                                        if all(s['total'] is not None for s in secs) else None)
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'TRUIST_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _span(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
