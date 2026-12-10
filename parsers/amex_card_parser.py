"""
American Express (United States) Card Statement Parser
======================================================
The monthly card statement PDF, Karr's USA line (usa-f5, 10 Dec 2026). Read from the sample statement
American Express publishes itself (online.americanexpress.com .../SampleStatement.pdf):

    Closing Date 01/17/14 Account Ending -21001
    Account Summary
    Previous Balance $2,749.22               <- printed beside other text (two columns): searched, not matched
    Payments/Credits -$1,530.00
    New Charges +$1,387.84
    Fees +$0.00
    Interest Charged +$19.84
    New Balance $2,626.90
    ...
    Payments Amount                          <- a section heading: its rows follow
    12/27/13* ONLINE PAYMENT - THANK YOU -$500.00     <- MM/DD/YY (* = posting date), description, -$ = to the card
    Credits Amount
    12/31/13 GUITAR CTR ... -$30.00
    New Charges / Detail / Detail Continued
    12/17/13 COURSEYS SMOKED MEAT ... $68.84          <- $ = a charge
    MISC/SPECIALTY RETAIL                             <- the description goes on
    Fees / Interest Charged
    01/17/14 Interest Charge on Purchases $19.84

A card is money owed, so the balance is below zero while something is owed (as Karr keeps a card:
OFX 2.3 3.2.9.2, src/shared/bankrec/cardFit.ts): a charge, fee or interest is a withdrawal, a payment
or credit a deposit. No balance is printed beside a row: the reader works it from the previous balance
and proves itself against the summary (payments and credits; new charges + fees + interest; the new
balance) and each section's own total.
"""
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from parsers.base_parser import BaseBankParser

_MONEY = r'(-?)\$(-?[\d,]+\.\d{2})'
# A row: the date (the sample's SAMPLE watermark can drop one letter into it or before the amount),
# an optional * (posting date), the description, then ONE signed dollar amount.
_ROW_RE = re.compile(r'^(\d)[A-Z]?(\d)/(\d{2})/(\d{2})\*?\s+(.*?)\s+[A-Z]?' + _MONEY + r'$')
_SECTIONS = {
    'Payments Amount': 'payments', 'Credits Amount': 'credits', 'New Charges': 'charges',
    'Fees': 'fees', 'Interest Charged': 'interest',
}
_TOTALS = [
    (re.compile(r'^Total Payments and Credits\s+' + _MONEY + r'$'), ('payments', 'credits')),
    (re.compile(r'^Total New Charges\s+(?:[A-Z]\s+)?' + _MONEY + r'$'), ('charges',)),
    (re.compile(r'^Total Fees for this Period\s+' + _MONEY + r'$'), ('fees',)),
    (re.compile(r'^Total Interest Charge[A-Za-z]* for this Period\s+' + _MONEY + r'$'), ('interest',)),
]
# After these nothing is a row of this statement (year-to-date totals, the interest table, the rewards page).
_END_RE = re.compile(r'^(?:\d{4} Fees and Interest Totals|Interest Charge Calculation|Account Summary \w)')
# Page furniture and sub-headings: skipped without ending the row (a description may go on over the page).
_NOISE_RE = re.compile(r'^(?:[A-Z]|Amount|Description|Summary|Total|Detail(?: Continued)?(?: \*Indicates posting date)?|'
                       r'Card Ending.*|Closing Date .*|.*\bp\.\d+/\d+|Blue from American Express.*|'
                       r'Payments\s+-\$.*|Credits\s+-\$.*|Payments and Credits)$')


def _num(sign: str, v: str) -> float:
    x = float(v.replace(',', ''))
    return -abs(x) if (sign == '-' or v.startswith('-')) else x


def _summary(text: str, label: str) -> Optional[float]:
    m = re.search(label + r'\s+([-+]?)\$(-?[\d,]+\.\d{2})', text)
    return _num('-' if m.group(1) == '-' else '', m.group(2)) if m else None


class AmexCardParser(BaseBankParser):
    BANK_CODE = "amex_card"
    BANK_NAME = "American Express"
    DETECTION_KEYWORDS = ["American Express", "Closing Date", "New Charges"]
    # A bank statement can name "American Express" in a row (a card payment): only the card
    # statement's own furniture together reaches 4.
    DETECTION_RULES = [
        (r"(?m)^Closing Date \d{2}/\d{2}/\d{2}\s*Account\s*Ending", 3, True),
        (r"(?m)^Total New Charges\b", 2, True),
        (r"Payments/Credits\s+-?\$", 1, True),
        ("American Express", 1, False),
    ]

    def parse(self, raw_text: str) -> Dict:
        text = raw_text or ''
        cm = re.search(r'Closing Date (\d{2})/(\d{2})/(\d{2})', text)
        closing_date = date(2000 + int(cm.group(3)), int(cm.group(1)), int(cm.group(2))) if cm else None
        acct = re.search(r'Account\s*Ending\s*(?:\d-)?-?\s*(\d{4,6})', text)
        holder = re.search(r'(?m)^([A-Z][A-Z .\'&-]{2,60})\n(?:Closing Date|Card Ending)', text)
        holder_name = holder.group(1).strip() if holder else ''

        prev = _summary(text, r'Previous\s*Balance')
        pay = _summary(text, r'Payments/Credits')
        new_charges = _summary(text, r'New\s*Charges')
        fees = _summary(text, r'(?<![A-Za-z])Fees')
        interest = _summary(text, r'Interest\s*Charged')
        new_bal = _summary(text, r'New\s*Balance')
        # The card owes when the statement prints a positive balance: Karr keeps it below zero.
        opening = -prev if prev is not None else None
        closing = -new_bal if new_bal is not None else None

        rows: List[Dict] = []
        totals: Dict[Tuple[str, ...], float] = {}
        section: Optional[str] = None
        t: Optional[Dict] = None
        zero_rows = 0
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
            if _END_RE.match(l):
                close_row()
                section = None
                continue
            if l in _SECTIONS:
                close_row()
                section = _SECTIONS[l]
                continue
            hit = next(((names, m) for rx, names in _TOTALS for m in [rx.match(l)] if m), None)
            if hit:
                close_row()
                totals[hit[0]] = abs(_num(hit[1].group(1), hit[1].group(2)))
                continue
            if section is None:
                continue
            r = _ROW_RE.match(l)
            if r:
                close_row()
                amt = _num(r.group(6), r.group(7))
                if abs(amt) < 0.005:
                    zero_rows += 1
                    continue
                n += 1
                # -$ is money to the card (a deposit), $ a charge (a withdrawal).
                t = {'_d': (2000 + int(r.group(4)), int(r.group(1) + r.group(2)), int(r.group(3))), '_n': n,
                     '_section': section, 'particulars': r.group(5), '_amount': -amt}
                continue
            if _NOISE_RE.match(l) or l == holder_name:
                continue
            if t is not None:
                t['particulars'] += ' ' + l
        close_row()

        rows.sort(key=lambda x: (x['_d'], x['_n']))
        bal = opening
        transactions: List[Dict] = []
        for x in rows:
            amt = x['_amount']
            if bal is not None:
                bal = round(bal + amt, 2)
            y, m, d = x['_d']
            p = re.sub(r'\s+', ' ', x['particulars']).strip()
            transactions.append({'date': f'{d:02d}-{m:02d}-{y:04d}', 'particulars': p, 'chq_ref': '',
                                 'withdrawal': f'{-amt:.2f}' if amt < 0 else '',
                                 'deposit': f'{amt:.2f}' if amt > 0 else '',
                                 'balance': f'{bal:.2f}' if bal is not None else '',
                                 'balance_source': 'computed', '_section': x['_section']})

        proof = self._prove(opening, closing, pay, new_charges, fees, interest, totals, transactions)
        for x in transactions:
            x.pop('_section')
        first = transactions[0]['date'] if transactions else ''
        return {'bank_name': self.BANK_NAME, 'bank_code': self.BANK_CODE,
                'account_info': {'account_number': acct.group(1) if acct else '', 'account_holder': holder_name,
                                 'branch': '', 'ifsc': '', 'type': 'Credit card', 'currency': 'USD',
                                 'opening_balance': f'{opening:.2f}' if opening is not None else '',
                                 'closing_balance': f'{closing:.2f}' if closing is not None else ''},
                'period': (f'{first} to {closing_date:%d-%m-%Y}' if first and closing_date else 'N/A'),
                'transactions': transactions, 'proof': proof['checks'],
                'warnings': proof['warnings'] + ([f'{zero_rows} row(s) of $0.00 were left out: they move no money']
                                                if zero_rows else [])}

    @staticmethod
    def _prove(opening, closing, pay, new_charges, fees, interest, totals, txns) -> Dict:
        """The new balance, the payments and credits, the charges with fees and interest, each section's total."""
        cr = round(sum(float(t['deposit'] or 0) for t in txns), 2)
        dr = round(sum(float(t['withdrawal'] or 0) for t in txns), 2)
        checks: Dict[str, Tuple] = {
            'closing': (round(opening + cr - dr, 2) if opening is not None else None, closing),
            'credits': (cr, abs(pay) if pay is not None else None),
        }
        printed_dr = [abs(v) for v in (new_charges, fees, interest) if v is not None]
        checks['debits'] = (dr, round(sum(printed_dr), 2) if new_charges is not None else None)
        for names, printed in totals.items():
            got = round(sum(float(t['withdrawal'] or 0) + float(t['deposit'] or 0)
                            for t in txns if t['_section'] in names), 2)
            checks['total:' + '+'.join(names)] = (got, printed)
        warnings = [f'AMEX_DOES_NOT_TIE:{k}:read {g} printed {p}' for k, (g, p) in checks.items()
                    if p is None or g is None or abs(g - p) >= 0.005]
        return {'checks': {k: {'read': g, 'printed': p} for k, (g, p) in checks.items()}, 'warnings': warnings}
