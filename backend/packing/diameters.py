"""Fractional presentation of catalog measurements; never changes stored values."""
import re
from fractions import Fraction

# Match decimal dimensions without rewriting part codes, existing fractions or units.
DECIMAL = re.compile(r'(?<![\w/.,])(?:\d+[.,]\d+|[.,]\d+)(?![\d/.,])')
FRACTION = re.compile(r'(?<![\w/.,])(?:(\d+)\s+)?(\d+)\s*/\s*(\d+)(?![\d/.,])')

def mixed(value):
    whole, numerator = divmod(value.numerator, value.denominator)
    if not numerator: return str(whole)
    fraction = f'{numerator}/{value.denominator}'
    return f'{whole} {fraction}' if whole else fraction

def format_diameter(value):
    """Use exact reduced fractions, preserving material labels and metric units."""
    if value is None: return ''
    return DECIMAL.sub(lambda match: mixed(Fraction(match.group().replace(',', '.'))), str(value))

def diameter_search_terms(value):
    """Find the displayed fraction even when its catalog/snapshot stores a decimal."""
    value = str(value).strip()
    def decimal(match):
        whole, numerator, denominator = match.groups()
        if int(denominator) == 0: return match.group()
        number = Fraction(int(numerator), int(denominator)) + int(whole or 0)
        remaining, twos, fives = number.denominator, 0, 0
        while remaining % 2 == 0: remaining //= 2; twos += 1
        while remaining % 5 == 0: remaining //= 5; fives += 1
        if remaining != 1: return match.group()
        places = max(twos, fives)
        scaled = number.numerator * 10**places // number.denominator
        if not places: return str(scaled)
        digits = str(scaled).zfill(places + 1)
        return digits[:-places] + '.' + digits[-places:]
    return list(dict.fromkeys([value, format_diameter(value), FRACTION.sub(decimal, value)]))
