"""Catalogue years from reviewed groups. Shared with Decision Desk without model dependencies."""
from datetime import date
import re


def season(value):
    return bool(re.fullmatch(r'[12]\d{3}/[12]\d{3}',value) and int(value[5:])==int(value[:4])+1)


def years(groups):
    """Only continuous periods span unprinted years. Document dates are a fallback."""
    content = [g for g in groups if g['kind']!='document' or g.get('indexed') is True]
    values = set()
    for group in content or groups:
        if group['kind']=='term':
            start,duration=group['dates']
            first=date.fromisoformat(start['value'])
            # Calendar years intersecting [start, anniversary). No inferred day is stored.
            stop=first.year+int(duration['value'][1:-1]) + int((first.month,first.day)!=(1,1))
            values.update(range(first.year,stop))
            continue
        stamps = [int(entry['value'][:4]) for entry in group['dates']]
        if group['kind']=='period':
            stamps = range(stamps[0], stamps[1]+1)
        values.update(stamps)
        values.update(int(d['value'][5:]) for d in group['dates'] if season(d['value']))
    return sorted(values)


def catalogue_years(result):
    """A verified meeting is itself an event, even when it discusses older facts."""
    values=years(result.get('information_dates',[]))
    label=result['label']
    if result.get('information_date_version')==6 and label.get('year_field')=='meeting':
        values=sorted(set(values) | {int(label['dates']['meeting'][:4])})
    return values
