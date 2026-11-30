"""
Habib Bank AG Zurich (HBZ, UAE) Statement Parser
================================================
The HBZweb "Statement Of Account" in AED (Karr's uae-bankwps, ubk-2, 30 Nov 2026):

    Statement For The Period: Jan 01 2026 To Jan 31 2026
    Date Particulars Debit Credit
    Previous Balance 83,479.37
    Jan 02, 2026 Reference: 2-1-1-1838/105(Jan 02, 2026) 1.38     <- the date only on a day's first row
    VAT @5.00 % Fee- GSM Service Charges                           <- the rest of the row is its description
    Reference: 2-1-1-1838/7(Jan 02, 2026) 27.60                    <- a new row on the same day
    GSM Charge for the month of Dec 2025
    Balance (CR) 82,900.39                                         <- the day closes (DR when overdrawn)
    This statement is generated from HBZweb / Page 1 of 9 / ...    <- a page break: a row may go on after it
    Closing Balance 168,448.63

No balance on a row, and one amount per row with its side (Debit or Credit) lost in the text. So each
row's side is read from its words (a fee, its VAT, a card purchase, a withdrawal, our own cheque paid are
debits; a customer's cheque cleared, a transfer in, a deposit are credits), then every day is proved: the
day's balance before, plus its credits, less its debits, is the Balance printed for that day. A day the
words cannot settle is settled by the one assignment of sides that ties it, and refused with a warning
when no single one does. The day's last row carries the balance the bank printed; the rows before it carry
a running balance marked computed.
"""
import itertools
import re
from typing import Dict, List, Optional

from parsers.base_parser import BaseBankParser


_DAY = r'[A-Z][a-z]{2} \d{2}, \d{4}'
_AMT = r'[\d,]+\.\d{2}'
_REF_RE = re.compile(r'^Reference: (\S+?)\((' + _DAY + r')\)\s+(' + _AMT + r')$')
_DAY_ROW_RE = re.compile(r'^(' + _DAY + r') (Reference: .*)$')
_BAL_RE = re.compile(r'^Balance \((CR|DR)\) (' + _AMT + r')$')
_MON = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}

# The words that give a row its side. Checked against the whole description.
_DEBIT_WORDS = re.compile(
    r'^VAT @|Fee-|\bCharges?\b|\bPurchase\b|Cash Withdrawal|Inward Clearing|\bencashed\b|Outward (?:Remittance|Transfer)|'
    r'Standing Order|Salary Transfer|WPS',
    re.IGNORECASE)
_CREDIT_WORDS = re.compile(
    r'Clearance Of Outward Clearing|transfer from|^IPI #|^FTS - Msg#|ATM Deposit|Cash Deposit|\bProfit\b|\bRefund\b|'
    r'Inward (?:Remittance|Transfer)',
    re.IGNORECASE)
_MAX_SOLVE = 16   # rows in one day the solver may assign sides to (2^16 tries)


def _num(s: str) -> float:
    return float(s.replace(',', ''))


class HBZParser(BaseBankParser):
    BANK_CODE = "hbz_uae"
    BANK_NAME = "Habib Bank AG Zurich (UAE)"
    DETECTION_KEYWORDS = ["Habib Bank AG Zurich", "HBZweb", "Balance (CR)"]
    DETECTION_RULES = [
        ("This statement is generated from HBZweb", 10, False),
        (r"Habib Bank AG Zurich\s*\n\s*\(Incorporated in switzerland", 10, True),
        ("Habib Bank AG Zurich", 3, False),
        (r"Reference: \d-\d-\d-\d+/\d+\(", 3, True),
        (r"Balance \((?:CR|DR)\) [\d,]+\.\d{2}", 1, True),
    ]
    NEGATIVE_RULES = [
        (r"First Abu Dhabi Bank PJSC \| PO Box", -20, True),
    ]

    def _date(self, s: str) -> str:
        m = re.match(r'([A-Za-z]{3}) (\d{2}), (\d{4})', s)
        return f"{m.group(2)}-{_MON[m.group(1).lower()]:02d}-{m.group(3)}"

    def parse(self, raw_text: str) -> Dict:
        lines = [l.strip() for l in raw_text.split('\n')]
        opening: Optional[float] = None
        closing: Optional[float] = None
        days: List[Dict] = []            # {'date', 'rows': [...], 'balance': float|None}
        day: Optional[Dict] = None
        t: Optional[Dict] = None
        in_body = False
        for l in lines:
            if not l:
                continue
            if l.startswith('Date Particulars Debit Credit'):
                in_body = True
                continue
            if re.match(r'^This statement is generated from HBZweb', l):
                in_body = False          # the page footer and the next page's header until its column line
                continue
            if not in_body:
                continue
            m = re.match(r'^Previous Balance (-?' + _AMT + r')(?:\s*(DR|CR))?$', l)
            if m:
                opening = -_num(m.group(1).lstrip('-')) if (m.group(2) == 'DR' or m.group(1).startswith('-')) else _num(m.group(1))
                continue
            m = re.match(r'^Closing Balance (-?' + _AMT + r')(?:\s*(DR|CR))?$', l)
            if m:
                closing = -_num(m.group(1).lstrip('-')) if (m.group(2) == 'DR' or m.group(1).startswith('-')) else _num(m.group(1))
                if day is not None and day['balance'] is None:
                    day['balance'] = closing
                in_body = False
                break
            dm = _DAY_ROW_RE.match(l)
            if dm:
                day = {'date': self._date(dm.group(1)), 'rows': [], 'balance': None}
                days.append(day)
                l = dm.group(2)
            r = _REF_RE.match(l)
            if r:
                if day is None or day['balance'] is not None:
                    # A row after a day closed with no new date: the bank left the date blank, so it is the same day
                    # carried down only when the reference says so; otherwise a new day from the reference's date.
                    day = {'date': self._date(r.group(2)), 'rows': [], 'balance': None}
                    days.append(day)
                t = {'date': day['date'], 'chq_ref': r.group(1), 'particulars': '', 'amount': _num(r.group(3))}
                day['rows'].append(t)
                continue
            b = _BAL_RE.match(l)
            if b and day is not None:
                day['balance'] = _num(b.group(2)) * (-1 if b.group(1) == 'DR' else 1)
                t = None
                continue
            if t is not None:
                t['particulars'] = (t['particulars'] + ' ' + l).strip()

        warnings: List[str] = []
        transactions: List[Dict] = []
        prev = opening
        days_tied = 0
        for d in days:
            rows = d['rows']
            for x in rows:
                x['particulars'] = re.sub(r'\s+', ' ', x['particulars']).strip()
            sides = self._sides(rows, prev, d['balance'])
            if sides is None:
                warnings.append(f"HBZ_DAY_DOES_NOT_TIE:{d['date']}")
                sides = [self._word_side(x['particulars']) or 'credit' for x in rows]
            elif d['balance'] is not None:
                days_tied += 1
            running = prev if prev is not None else 0.0
            for i, (x, side) in enumerate(zip(rows, sides)):
                amt = x.pop('amount')
                running = round(running + (amt if side == 'credit' else -amt), 2)
                x['withdrawal'] = f"{amt:.2f}" if side == 'debit' else ''
                x['deposit'] = f"{amt:.2f}" if side == 'credit' else ''
                last = i == len(rows) - 1
                if last and d['balance'] is not None:
                    x['balance'] = f"{d['balance']:.2f}"
                else:
                    x['balance'] = f"{running:.2f}"
                    x['balance_source'] = 'computed'
                transactions.append(x)
            prev = d['balance'] if d['balance'] is not None else running

        dr = sum(float(x['withdrawal']) for x in transactions if x['withdrawal'])
        cr = sum(float(x['deposit']) for x in transactions if x['deposit'])
        tied = opening is not None and closing is not None and abs(opening + cr - dr - closing) < 0.005
        if not tied:
            warnings.append(f"HBZ_DOES_NOT_TIE:closing:read {round((opening or 0) + cr - dr, 2)} printed {closing}")
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': '', 'account_holder': '', 'branch': '', 'ifsc': '',
                                 'type': self._type(raw_text), 'currency': 'AED',
                                 'opening_balance': f"{opening:.2f}" if opening is not None else '',
                                 'closing_balance': f"{closing:.2f}" if closing is not None else ''},
                'period': self._period(raw_text), 'transactions': transactions,
                'proof': {'days': len(days), 'days_tied': days_tied, 'closing_ties': tied},
                'warnings': warnings}

    @staticmethod
    def _word_side(p: str) -> Optional[str]:
        is_dr, is_cr = bool(_DEBIT_WORDS.search(p)), bool(_CREDIT_WORDS.search(p))
        if is_dr and not is_cr:
            return 'debit'
        if is_cr and not is_dr:
            return 'credit'
        return None

    def _sides(self, rows: List[Dict], prev: Optional[float], close: Optional[float]) -> Optional[List[str]]:
        """The sides of a day's rows: from the words when they tie the day, else the one assignment that does."""
        words = [self._word_side(x['particulars']) for x in rows]
        if prev is None or close is None:
            return [w or 'credit' for w in words] if all(words) else None
        target = round(close - prev, 2)

        def net(sides):
            return round(sum(x['amount'] if s == 'credit' else -x['amount'] for x, s in zip(rows, sides)), 2)

        unknown = [i for i, w in enumerate(words) if w is None]
        if len(unknown) <= _MAX_SOLVE:
            fits = []
            for combo in itertools.product(('credit', 'debit'), repeat=len(unknown)):
                s = list(words)
                for i, c in zip(unknown, combo):
                    s[i] = c
                if abs(net(s) - target) < 0.005:
                    fits.append(s)
                    if len(fits) > 1:
                        break
            if len(fits) == 1:
                return fits[0]
        # The words do not tie the day (or leave it open two ways): try every assignment, take it only if unique.
        if len(rows) > _MAX_SOLVE:
            return None
        fits = []
        for combo in itertools.product(('credit', 'debit'), repeat=len(rows)):
            if abs(net(combo) - target) < 0.005:
                fits.append(list(combo))
                if len(fits) > 1:
                    return None
        return fits[0] if fits else None

    @staticmethod
    def _type(raw_text: str) -> str:
        m = re.search(r'^Type (.+)$', raw_text, re.MULTILINE)
        return m.group(1).strip() if m else ''

    def _period(self, raw_text: str) -> str:
        m = re.search(r'Statement For The Period: ([A-Za-z]{3}) (\d{2}) (\d{4}) To ([A-Za-z]{3}) (\d{2}) (\d{4})', raw_text)
        if not m:
            return 'N/A'
        a = f"{m.group(2)}-{_MON[m.group(1).lower()]:02d}-{m.group(3)}"
        b = f"{m.group(5)}-{_MON[m.group(4).lower()]:02d}-{m.group(6)}"
        return f"{a} to {b}"
