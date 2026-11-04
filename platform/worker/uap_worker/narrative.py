"""Reject unsupported numeric literals in model explanations; semantic quality is evaluated separately."""
from decimal import Decimal, InvalidOperation
import re
from .common import WorkerError

NUMBER = re.compile(r'(?<![\w.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?!\w)')


def _number(value):
    try:
        text=str(value).replace(',', '')
        return Decimal(text[:-1])/100 if text.endswith('%') else Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def verify_numbers(summary: str, evidence: object, counts: tuple[int, ...] = ()) -> dict:
    allowed={Decimal(n) for n in counts}
    def visit(value):
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, (int, float, Decimal)):
            number=_number(value)
            if number is not None: allowed.add(number)
        elif isinstance(value, str):
            for item in NUMBER.findall(value):
                number=_number(item)
                if number is not None: allowed.add(number)
        elif isinstance(value, dict):
            for child in value.values(): visit(child)
        elif isinstance(value, list):
            for child in value: visit(child)
    visit(evidence)
    claims=NUMBER.findall(summary)
    if any(_number(claim) not in allowed for claim in claims):
        raise WorkerError('NARRATIVE_NUMBER_UNSUPPORTED', 'Model explanation contains a numeric value absent from its supplied evidence; no report was accepted', 502)
    return {'numericLiteralsChecked':len(claims),'numericLiteralPolicy':'must-occur-in-supplied-evidence-or-deterministic-count','semanticQuality':'requires-separate-business-evaluation'}
