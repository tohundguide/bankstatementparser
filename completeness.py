"""
Completeness: did the parser read every row? (parserscan, 6 Dec 2026)

The balance tie check proves each row follows from the one before it, but it cannot see a row
that was never read: a dropped first or last page ties at 100 %. This compares what was read with
what the statement itself PRINTS, when it prints it:

  closing   the stated closing balance ("Closing Balance : 1,234.00", a summary block's Closing Bal)
            against the balance on the last row read
  opening   a summary block's opening balance against the first row's balance less its amount
  debits / credits   a stated total of withdrawals / deposits against the sum of the rows read
  dr_count / cr_count   a stated number of debits / credits against the rows read
  pages     "Page 3 of 12" against the pages in the file

Only figures the statement prints are compared; nothing is guessed. A statement that prints none of
them gets complete = None (not known), never True.
"""
import re
from typing import Dict, List, Optional

AMT = r'-?\d[\d,]*\.\d{2}'
_AMT_RE = re.compile(r'(' + AMT + r')\s*(Cr|Dr)?\b', re.IGNORECASE)
_NUM_RE = re.compile(r'(?<![\w.])(\d[\d,]*(?:\.\d{2})?)(?:\s*(Cr|Dr)\b)?(?![\w])', re.IGNORECASE)
# same line only ([ \t], never \s): a column heading "Closing Balance" is followed by a row on the next line
_INLINE = {
    'closing': re.compile(r'Closing\s+Bal(?:ance)?\.?(?:[ \t]+as[ \t]+on[ \t]+\S+)?[ \t]*[:\-]?[ \t]*'
                          r'(?:INR|Rs\.?|₹)?[ \t]*(' + AMT + r')[ \t]*(Cr|Dr)?', re.IGNORECASE),
    'debits': re.compile(r'(?<!Page )Total[ \t]+(?:Debits?|Withdrawals?)(?:[ \t]+Amount)?[ \t]*[:\-]?[ \t]*'
                         r'(?:INR|Rs\.?|₹)?[ \t]*(' + AMT + r')', re.IGNORECASE),
    'credits': re.compile(r'(?<!Page )Total[ \t]+(?:Credits?|Deposits?)(?:[ \t]+Amount)?[ \t]*[:\-]?[ \t]*'
                          r'(?:INR|Rs\.?|₹)?[ \t]*(' + AMT + r')', re.IGNORECASE),
}
# a summary block: a heading line naming the figures, the numbers on the next line in the same order
_HEAD = [
    ('opening', re.compile(r'Opening\s+Bal', re.IGNORECASE)),
    ('dr_count', re.compile(r'\b(?:Dr|Debit)\.?\s*Count|No\.?\s+of\s+(?:Debits|Withdrawals)', re.IGNORECASE)),
    ('cr_count', re.compile(r'\b(?:Cr|Credit)\.?\s*Count|No\.?\s+of\s+(?:Credits|Deposits)', re.IGNORECASE)),
    ('debits', re.compile(r'(?<![Oo]f )\b(?:Total\s+)?(?:Debits|Withdrawals)\b', re.IGNORECASE)),
    ('credits', re.compile(r'(?<![Oo]f )\b(?:Total\s+)?(?:Credits|Deposits)\b', re.IGNORECASE)),
    ('closing', re.compile(r'Closing\s+Bal', re.IGNORECASE)),
]


def _num(s: str, side: Optional[str] = None) -> Optional[float]:
    try:
        v = float(str(s).replace(',', ''))
    except (TypeError, ValueError):
        return None
    return -abs(v) if (side or '').lower() == 'dr' else v


def _money(v) -> float:
    try:
        return float(str(v).replace(',', '')) if v not in (None, '') else 0.0
    except ValueError:
        return 0.0


def stated_figures(raw_text: str) -> Dict[str, float]:
    """The figures the statement prints about itself. The last one printed wins (a statement's own
    closing comes after any page's)."""
    text = re.sub(r'[|\[\]{}]', ' ', raw_text or '')
    out: Dict[str, float] = {}
    lines = [l.strip() for l in text.split('\n')]
    for i, line in enumerate(lines):
        hits = []
        for key, rx in _HEAD:
            m = rx.search(line)
            if m:
                hits.append((m.start(), key))
        keys = [k for _, k in sorted(hits)]
        if len(keys) >= 3 and ('closing' in keys or 'debits' in keys):
            nxt = next((l for l in lines[i + 1:i + 3] if l), '')
            if not re.search(r'[A-Za-z]{4,}', re.sub(r'\b(?:Cr|Dr|INR|Rs)\b', '', nxt, flags=re.IGNORECASE)):
                nums = _NUM_RE.findall(nxt)
                if len(nums) == len(keys):
                    for key, (n, side) in zip(keys, nums):
                        v = _num(n, side)
                        if v is not None and (key.endswith('_count') == ('.' not in n)):
                            out[key] = v
                    continue
        for key, rx in _INLINE.items():
            for m in rx.finditer(line):
                v = _num(m.group(1), m.group(2) if m.lastindex and m.lastindex >= 2 else None)
                if v is not None:
                    out[key] = v
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) < 0.02 or abs(abs(a) - abs(b)) < 0.02


def check_completeness(raw_text: str, transactions: List[Dict], *, pages_seen=None, pages_stated=None) -> Dict:
    """{'complete': True | False | None, 'checks': [{'check', 'stated', 'read', 'ok'}, ...]}"""
    stated = stated_figures(raw_text)
    checks = []
    tx = transactions or []

    def add(name, s, r, ok):
        checks.append({'check': name, 'stated': s, 'read': r, 'ok': bool(ok)})

    if tx:
        last = next((_num(t.get('balance')) for t in reversed(tx) if _num(t.get('balance')) is not None), None)
        if 'closing' in stated and last is not None:
            add('closing', round(stated['closing'], 2), round(last, 2), _same(stated['closing'], last))
        first = tx[0]
        fb = _num(first.get('balance'))
        if 'opening' in stated and fb is not None:
            before = fb - _money(first.get('deposit')) + _money(first.get('withdrawal'))
            add('opening', round(stated['opening'], 2), round(before, 2), _same(stated['opening'], before))
        wd = sum(_money(t.get('withdrawal')) for t in tx)
        dp = sum(_money(t.get('deposit')) for t in tx)
        if 'debits' in stated:
            add('debits', round(stated['debits'], 2), round(wd, 2), abs(stated['debits'] - wd) < 0.02)
        if 'credits' in stated:
            add('credits', round(stated['credits'], 2), round(dp, 2), abs(stated['credits'] - dp) < 0.02)
        if 'dr_count' in stated:
            n = sum(1 for t in tx if _money(t.get('withdrawal')))
            add('dr_count', int(stated['dr_count']), n, int(stated['dr_count']) == n)
        if 'cr_count' in stated:
            n = sum(1 for t in tx if _money(t.get('deposit')))
            add('cr_count', int(stated['cr_count']), n, int(stated['cr_count']) == n)
    if pages_stated and pages_seen:
        add('pages', int(pages_stated), int(pages_seen), int(pages_seen) >= int(pages_stated))
    return {'complete': (all(c['ok'] for c in checks) if checks else None), 'checks': checks}


def add_parser_proof(result: Dict, proof) -> Dict:
    """A parser that proves itself against what only its own bank prints (a section's total, a day's ledger
    balance: Bank of America) adds those checks. A check the contract names (closing, opening, debits,
    credits) joins the list; any other (a section total, a day's balance) stays out of the list but, when it
    fails, makes the read incomplete and is named in the warning. A figure missing on either side fails."""
    also = result.setdefault('also', [])
    for key, v in (proof or {}).items():
        if not (isinstance(v, dict) and 'read' in v and 'printed' in v):
            continue
        r, s = v['read'], v['printed']
        try:
            ok = r is not None and s is not None and abs(float(r) - float(s)) < 0.02
        except (TypeError, ValueError):
            ok = False
        if key in _SAYS and isinstance(r, (int, float)) and isinstance(s, (int, float)):
            result['checks'] = [c for c in result['checks'] if c['check'] != key]
            result['checks'].append({'check': key, 'stated': s, 'read': r, 'ok': ok})
        elif not ok:
            also.append(f'the statement prints {s} for {key}; the rows read give {r}')
    if result['checks'] or also:
        result['complete'] = all(c['ok'] for c in result['checks']) and not also
    return result


_SAYS = {
    'closing': 'the statement says the closing balance is {s:,.2f}; the last row read ends at {r:,.2f}',
    'opening': 'the statement says the opening balance is {s:,.2f}; the first row read starts from {r:,.2f}',
    'debits': 'the statement says withdrawals total {s:,.2f}; the rows read add to {r:,.2f}',
    'credits': 'the statement says deposits total {s:,.2f}; the rows read add to {r:,.2f}',
    'dr_count': 'the statement says {s} withdrawals; {r} were read',
    'cr_count': 'the statement says {s} deposits; {r} were read',
    'pages': 'the statement says it has {s} pages; the file has {r}',
}


def completeness_warning(result: Dict) -> Optional[str]:
    bad = [c for c in result.get('checks') or [] if not c['ok']]
    also = list(result.get('also') or [])
    if not bad and not also:
        return None
    parts = [_SAYS[c['check']].format(s=c['stated'], r=c['read']) for c in bad] + also
    return ('Rows may be missing: ' + '; '.join(parts) +
            '. Every row read may still tie, so compare with the statement before relying on it.')
