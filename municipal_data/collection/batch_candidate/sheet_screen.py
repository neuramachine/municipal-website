"""Conservative year partitions for annual tables. Never grant a date or a citation."""
from datetime import date
import re
from zipfile import ZipFile, BadZipFile

import ledger as L
import office_pages

YEAR = re.compile(r'(?:19|20)\d{2}')
PERIOD = re.compile(r'(?:(?:0?[1-9]|[12]\d|3[01])[./-])?(?:0?[1-9]|1[012])[./-]((?:19|20)\d{2})')
ISO = re.compile(r'((?:19|20)\d{2})-(?:0[1-9]|1[012])(?:-(?:0[1-9]|[12]\d|3[01]))?')


def period(value):
    if isinstance(value, date):
        return value.year
    if isinstance(value, str):
        match = PERIOD.fullmatch(value.strip()) or ISO.fullmatch(value.strip())
        if match:
            return int(match[1])


def annual(sheet, years):
    """Require a year tab and a consistent period column throughout its data rows."""
    if not YEAR.fullmatch(sheet.title.strip()):
        return
    year = int(sheet.title)
    rows = iter(sheet.rows)
    header = next(rows, ())
    if not header or any(c.value is not None and (
            not isinstance(c.value, str) or YEAR.search(c.value)) for c in header):
        return
    columns = set(range(len(header)))
    count = 0
    numeric_years, measures = set(), set()
    for row in rows:
        if not any(c.value is not None for c in row):
            continue
        dated = set()
        summary = False
        for i, cell in enumerate(row):
            value = cell.value
            if value is None:
                continue
            if cell.data_type == 'f':
                # Allow only local column totals after the data. Never evaluate them.
                if not re.fullmatch(r'=SUM\([A-Z]+\d+:[A-Z]+\d+\)', value):
                    return
                summary = True
            elif cell.data_type == 'e':
                return
            elif stamp := period(value):
                if stamp != year:
                    return
                dated.add(i)
            elif isinstance(value, str):
                if any(int(y) in years for y in re.findall(r'(?<!\d)((?:19|20)\d{2})(?!\d)', value)):
                    return
            elif type(value) in (int, float):
                if value in years:
                    numeric_years.add(i)
                elif value % 1 or value > 2100:
                    measures.add(i)
        if summary:
            if dated or any(any(c.value is not None for c in rest) for rest in rows):
                return
            break
        columns &= dated
        if not columns:
            return
        count += 1
    # A column of year-like integers could be a second reporting period.
    if count >= 2 and not numeric_years - measures:
        return year


def screen(item, packet):
    import openpyxl
    import pymupdf

    path = L.original(item)
    years = set(packet['scope_years'])
    with ZipFile(path) as book:
        if any(n.startswith(('xl/drawings/', 'xl/media/', 'xl/charts/', 'xl/comments',
                             'xl/pivot', 'xl/externalLinks/')) for n in book.namelist()):
            return
        for name in book.namelist():
            if name.startswith('xl/worksheets/') and name.endswith('.xml'):
                raw = book.read(name)
                if any(x in raw for x in (b'headerFooter', b'conditionalFormatting', b'hidden="1"', b'hidden="true"')):
                    return
    with path.open('rb') as stream:
        workbook = openpyxl.load_workbook(stream, read_only=True, keep_links=False)
        try:
            sheets = workbook.worksheets
            if (len(sheets)<2 or len(sheets)!=len(workbook.sheetnames)
                    or set(packet['excerpts']) != {str(i+1) for i in range(len(sheets))}
                    or any(s.sheet_state!='visible' for s in sheets)):
                return
            tabs = []
            for n, sheet in enumerate(sheets, 1):
                sheet.reset_dimensions()  # Do not trust a stale used range.
                tabs.append(dict(unit=str(n), name=sheet.title, year=annual(sheet, years)))
        finally:
            workbook.close()
    skipped = [t['unit'] for t in tabs if t['year'] and t['year'] not in years]
    if not skipped or not any(t['year'] in years for t in tabs):
        return
    pages = packet['coverage']['pages']
    if pages:
        with office_pages.printed(item, '.xlsx') as (folder, manifest):
            if manifest != packet['images']:
                if (not all(isinstance(v,str) for v in packet['images'].values())
                        or office_pages.read(folder,manifest,manifest)!=packet['images']):
                    return
            with pymupdf.open(folder/'source.pdf') as pdf:
                toc = pdf.get_toc()
                if len(pdf)!=pages or [(level,name) for level,name,_ in toc]!=[(1,t['name']) for t in tabs]:
                    return
                starts = [page for _,_,page in toc] + [pages+1]
                if starts[0]!=1 or any(a>=b for a,b in zip(starts, starts[1:])):
                    return
                for n, tab in enumerate(tabs):
                    tab.update(first=starts[n], last=starts[n+1]-1)
    return dict(version=1, years=sorted(years), sheets=tabs, skipped=skipped)


def exclusions(packet):
    plan = packet['sheet_screen']
    tabs = plan['sheets']
    years = packet['scope_years']
    pages = packet['coverage']['pages']
    skipped = {t['unit'] for t in tabs if t['year'] and t['year'] not in years}
    L.require(packet['format']=='.xlsx' and packet.get('require_year') and years
              and packet.get('date_relevance')==1 and packet.get('unit_delivery')==1
              and not packet['bound']['archive'] and plan['version']==1 and plan['years']==sorted(years)
              and (pages or packet.get('direct_cells'))
              and [t['unit'] for t in tabs]==sorted(packet['excerpts'], key=int)
              and skipped and skipped==set(plan['skipped']) and any(t['year'] in years for t in tabs),
              'Invalid workbook review scope')
    omitted = set()
    if pages:
        start = 1
        for tab in tabs:
            L.require(tab['first']==start and start<=tab['last']<=pages, 'Invalid workbook print range')
            if tab['unit'] in skipped:
                omitted.update(range(start, tab['last']+1))
            start = tab['last']+1
        L.require(start==pages+1, 'Incomplete workbook print ranges')
    return skipped, omitted
