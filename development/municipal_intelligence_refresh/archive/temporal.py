"""Filter source dates at their recorded precision without inventing a date."""
import calendar
import re


def in_date_range(value, start='', end=''):
    if not value:
        return not start and not end
    first = last = value
    if re.fullmatch(r'\d{4}', value):
        first, last = value + '-01-01', value + '-12-31'
    elif re.fullmatch(r'\d{4}-\d{2}', value):
        year, month = map(int, value.split('-'))
        first = value + '-01'
        last = value + '-' + str(calendar.monthrange(year, month)[1])
    return (not start or last >= start) and (not end or first <= end)
