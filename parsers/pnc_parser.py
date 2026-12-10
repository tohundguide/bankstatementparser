"""
PNC Bank (United States) Statement Parser
=========================================
The PNC checking statement PDF (Virtual Wallet Spend/Reserve/Growth, Standard and Performance Checking),
Karr's USA line (usa-f5, 10 Dec 2026):

    Virtual Wallet Spend Statement
    For the period 02/29/2024 to 03/28/2024                <- the period
    Virtual Wallet Spend Account Summary                   <- one block per account
    Account number: 38-1000-0001
    Balance Summary
    770.78 .00 777.78 7.00-                                <- beginning, additions, deductions, ending
    Activity Detail
    Banking/Debit Card Withdrawals and Purchases There were 8 Debit Card/Bank card   <- a section; its side
    Date Amount Description                                    is in its name. The bank's own count and
    03/01 13.41 POS Purchase Walgreens Stor Oakland Ca             total for it sit in the right column
    03/04 58.08 1000 Debit Card Purchase Tmobile*Prepaid
    Web                                                    <- a description wraps
    Daily Balance Detail
    02/29 770.78 03/11 559.04 03/18 127.88 03/22 10.94      <- up to four date/balance pairs a line

Rows print no sign and no balance: the side comes from the section ("Deposits and Other Additions" in,
"Deductions", "Withdrawals", "Purchases", "Checks" out). So the reader proves itself on everything the bank
printed: beginning + additions - deductions = ending, its additions and deductions against the summary,
each section against the "There were N ... totaling $X" line, and every daily balance against the rows.
A trailing "-" is a negative figure (7.00- is an overdraft). More than one account: each block is proved
on its own and the reader says so.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser


_AMT = r'(\d[\d,]*\.\d{2}|\.\d{2})'
_SAMT = r'(\d[\d,]*\.\d{2}-?|\.\d{2}-?)'
_ROW_RE = re.compile(r'^(\d{2})/(\d{2})\s+' + _AMT + r'\s+(.+)$')
_CHECK_RE = re.compile(r'(?<![\d/])(\d{1,7})\s*[*^]?\s+' + _AMT + r'\s+(\d{2})/(\d{2})(?:\s+(\d{5,}))?')
_DATED_RE = re.compile(r'^\d{2}/\d{2}\b')
_HAS_AMT_RE = re.compile(r'\d?\.\d{2}\b')
_PERIOD_RE = re.compile(r'For the period (\d{2})/(\d{2})/(\d{4}) to (\d{2})/(\d{2})/(\d{4})')
_SUMMARY_FIGS_RE = re.compile(r'^' + _SAMT + r'\s+' + _SAMT + r'\s+' + _SAMT + r'\s+' + _SAMT + r'$')
_DAILY_RE = re.compile(r'(\d{2})/(\d{2})\s+' + _SAMT)
_BLOCK_RE = re.compile(r'^(.{3,60}?) Account Summary$')
# The bank's own count and total for a section, printed in the right-hand column beside the rows.
_TOTALING_RE = re.compile(r'There (?:were|was) (\d+) (.*?) totaling \$([\d,]+\.\d{2})\.?')
_HEAD_MARK_RE = re.compile(r'\s*(?:\(cid:\d+\)\s*)?-?\s*continued\s*$|\s+There (?:were|was)\b.*$')
_HEAD_WORDS_IN = ('Additions', 'Deposits', 'Credits')
_HEAD_WORDS_OUT = ('Deductions', 'Withdrawals', 'Purchases', 'Checks', 'Debits', 'Fees', 'Charges')
_COL_HEAD_RE = re.compile(r'^(?:Date|Check)\b.*\bAmount\b')
# Right-column words that land on the end of a row line while a "There were ..." sentence is open.
_RIGHT_TAIL_RE = re.compile(r'\s+((?:Machine/)?Debit Card(?:/Bank ?card)? deductions|(?:PIN )?POS purchases(?: totaling)?|'
                            r'Debit Card/Bank ?card|other Banking|Other Deductions?|Other Additions?|'
                            r'(?:ACH )?(?:deductions|additions|deposits|withdrawals|purchases)(?: totaling)?|totaling)$')
_NOISE_RE = re.compile(r'^(?:Page \d+ of \d+|.*continued on next page$|Account Number: .* - continued.*|'
                       r'Virtual Wallet .*Statement$|For the period .*|For 24-hour information.*|on pnc\.com.*)$')


def _num(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    neg = s.endswith('-') or s.startswith('-')
    try:
        v = float(s.replace(',', '').replace('$', '').strip('-'))
    except ValueError:
        return None
    return -v if neg else v


def _heading(lines: List[str], i: int) -> Optional[Tuple[str, int]]:
    """A section heading: a short title ending in a word that names its side, with the column header
    ("Date Amount Description") within the next few lines."""
    base = _HEAD_MARK_RE.sub('', lines[i]).strip()
    if not re.match(r"^[A-Z][A-Za-z/&' -]{2,70}$", base):
        return None
    last = base.split()[-1]
    side = 1 if last in _HEAD_WORDS_IN else (-1 if last in _HEAD_WORDS_OUT else 0)
    if not side:
        return None
    if not any(_COL_HEAD_RE.match(x) for x in lines[i + 1:i + 5]):
        return None
    return base, side


class PncBankParser(BaseBankParser):
    BANK_CODE = "pnc_bank"
    BANK_NAME = "PNC Bank"
    DETECTION_KEYWORDS = ["pnc.com", "Daily Balance Detail"]
    # A row on another bank's statement can name PNC (a transfer, a card payment), so the statement's own
    # furniture has to be there too.
    DETECTION_RULES = [
        (r"1-888-PNC-BANK", 2, False),
        (r"(?m)^Activity Detail$", 1, True),
        (r"(?m)^Daily Balance Detail$", 1, True),
        (r"For the period \d{2}/\d{2}/\d{4} to \d{2}/\d{2}/\d{4}", 1, True),
        (r"(?m)^Date Amount Description$", 1, True),
        ("pnc.com", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        start, end = self._period(text)
        lines = [l.strip() for l in text.split('\n') if l.strip()]

        blocks: List[Dict] = []
        unread: List[str] = []
        b: Optional[Dict] = None
        mode = None          # None, 'summary', 'activity', 'daily'
        section: Optional[Dict] = None
        t: Optional[Dict] = None
        sentence: Optional[str] = None   # an open "There were ..." sentence in the right column

        def take_sentence(frag: str):
            nonlocal sentence
            sentence = (sentence + ' ' + frag) if sentence else frag
            m = _TOTALING_RE.search(sentence)
            if m and section is not None:
                section['said'].append((int(m.group(1)), _num(m.group(3))))
                sentence = None

        for i, l in enumerate(lines):
            m = _BLOCK_RE.match(l)
            if m:
                b = {'name': m.group(1), 'acct': '', 'figs': None, 'rows': [], 'daily': [], 'sections': []}
                blocks.append(b)
                mode, section, t, sentence = 'summary', None, None, None
                continue
            if b is None:
                continue
            if mode == 'summary':
                a = re.match(r'^Account number: ([\d-]+)', l)
                if a and not b['acct']:
                    b['acct'] = a.group(1)
                f = _SUMMARY_FIGS_RE.match(l)
                if f and b['figs'] is None:
                    b['figs'] = tuple(_num(f.group(k)) for k in range(1, 5))
                if l == 'Activity Detail':
                    mode = 'activity'
                continue
            if l == 'Daily Balance Detail':
                mode, t, sentence = 'daily', None, None
                continue
            if mode == 'daily':
                pairs = _DAILY_RE.findall(l)
                if pairs and re.match(r'^\d{2}/\d{2}\s', l):
                    b['daily'].extend((int(mm), int(dd), _num(v)) for mm, dd, v in pairs)
                    continue
                if not l.startswith('Date Balance'):
                    mode = None
                continue
            if mode != 'activity' or _NOISE_RE.match(l) or _COL_HEAD_RE.match(l):
                continue
            h = _heading(lines, i)
            if h:
                same = [x for x in b['sections'] if x['name'] == h[0]]   # "- continued" on the next page
                section = same[-1] if same else {'name': h[0], 'side': h[1], 'said': [], 'rows': 0, 'sum': 0.0}
                if not same:
                    b['sections'].append(section)
                t = None
                s = re.search(r'There (?:were|was)\b.*$', l)
                if s:
                    sentence = None
                    take_sentence(s.group(0))
                continue
            r = _ROW_RE.match(l)
            if r and section is not None and 'Check' not in section['name']:
                desc = r.group(4)
                if sentence:
                    tail = _RIGHT_TAIL_RE.search(desc)
                    if tail:
                        desc = desc[:tail.start()]
                        take_sentence(tail.group(1))
                amt = _num(r.group(3))
                t = {'mm': int(r.group(1)), 'dd': int(r.group(2)), 'particulars': desc, 'chq': '',
                     'amount': amt * section['side']}
                b['rows'].append(t)
                section['rows'] += 1
                section['sum'] += amt
                continue
            if section is not None and 'Check' in section['name'] and _CHECK_RE.search(l):
                for no, amt, mm, dd, ref in _CHECK_RE.findall(l):
                    a = _num(amt)
                    b['rows'].append({'mm': int(mm), 'dd': int(dd), 'particulars': f'Check {no}', 'chq': no,
                                      'amount': -a})
                    section['rows'] += 1
                    section['sum'] += a
                t = None
                continue
            if l.startswith('There w') or sentence is not None or re.match(r'^(?:totaling )?\$[\d,]+\.\d{2}\.$', l):
                take_sentence(l)
                continue
            if (_DATED_RE.match(l) or section is None or 'Check' in section['name']) and _HAS_AMT_RE.search(l):
                unread.append(l[:5])  # a line with money that is not a row: say so, never guess
                t = None
                continue
            if t is not None:
                t['particulars'] += ' ' + l

        transactions: List[Dict] = []
        for blk in blocks:
            rows = sorted(blk['rows'], key=lambda x: self._when(x['mm'], x['dd'], start, end))
            daily = {(mm, dd): v for mm, dd, v in blk['daily']}
            for k, x in enumerate(rows):
                d = self._when(x['mm'], x['dd'], start, end)
                last_of_day = k + 1 == len(rows) or (rows[k + 1]['mm'], rows[k + 1]['dd']) != (x['mm'], x['dd'])
                bal = daily.get((x['mm'], x['dd'])) if last_of_day and len(blocks) == 1 else None
                amt = x['amount']
                transactions.append({'date': f'{d:%d-%m-%Y}',
                                     'particulars': re.sub(r'\s+', ' ', x['particulars']).strip(),
                                     'chq_ref': x['chq'],
                                     'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                                     'deposit': f'{amt:.2f}' if amt > 0 else '',
                                     'balance': f'{bal:.2f}' if bal is not None else ''})

        figs = [blk['figs'] for blk in blocks]
        have = bool(blocks) and all(f is not None for f in figs)
        opening = round(sum(f[0] for f in figs), 2) if have else None
        closing = round(sum(f[3] for f in figs), 2) if have else None
        proof = self._prove(blocks, figs if have else None, opening, closing, transactions, start, end)
        warnings = list(proof['warnings'])
        if len(blocks) > 1:
            warnings.append(f'PNC_MANY_ACCOUNTS:{len(blocks)} accounts in one statement, each proved on its own; '
                            'import each account to its own bank account in Karr')
        if unread:
            warnings.append(f'{len(unread)} line(s) with money could not be read as a row: ' + ', '.join(unread))
        name = blocks[0]['name'] if blocks else ''
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': blocks[0]['acct'] if blocks else '', 'account_holder': '',
                                 'branch': '', 'ifsc': '',
                                 'type': ('Savings' if re.search(r'Reserve|Growth|Savings', name) else 'Checking'),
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
        try:
            return (date(int(m.group(3)), int(m.group(1)), int(m.group(2))),
                    date(int(m.group(6)), int(m.group(4)), int(m.group(5))))
        except ValueError:
            return None, None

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

    @classmethod
    def _prove(cls, blocks, figs, opening, closing, txns, start, end) -> Dict:
        """Beginning + rows = ending, additions and deductions against the summary, each section against
        the bank's own count and total, every daily balance against the rows."""
        checks: Dict[str, Tuple] = {}
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks['closing'] = (round(opening + cr - dr, 2) if opening is not None else None, closing)
        if figs:
            checks['credits'] = (cr, round(sum(f[1] for f in figs), 2))
            checks['debits'] = (dr, round(sum(f[2] for f in figs), 2))
        said = [(s, n, v) for blk in blocks for s in blk['sections'] for n, v in s['said']]
        if said:
            secs = [s for blk in blocks for s in blk['sections'] if s['said']]
            checks['section_totals'] = (round(sum(s['sum'] for s in secs), 2), round(sum(v for _, _, v in said), 2))
            checks['section_counts'] = (sum(s['rows'] for s in secs), sum(n for _, n, _ in said))
        if figs and any(blk['daily'] for blk in blocks):
            off = 0
            for blk, f in zip(blocks, figs):
                for mm, dd, v in blk['daily']:
                    when = cls._when(mm, dd, start, end)
                    run = f[0] + sum(x['amount'] for x in blk['rows'] if cls._when(x['mm'], x['dd'], start, end) <= when)
                    if abs(round(run, 2) - v) >= 0.005:
                        off += 1
            checks['daily_balances'] = (off, 0)
        warnings = []
        for k, (got, printed) in checks.items():
            if printed is None or got is None or abs(got - printed) >= 0.005:
                warnings.append(f'PNC_DOES_NOT_TIE:{k}:read {got} printed {printed}')
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}

    @staticmethod
    def _span(txns: List[Dict]) -> str:
        if not txns:
            return 'N/A'
        return f"{txns[0]['date']} to {txns[-1]['date']}"
