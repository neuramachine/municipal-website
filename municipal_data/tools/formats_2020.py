"""Bounded native-text readers for additional archived source formats.

These readers preserve source parts and do not execute Office content. Native
text is only a retrieval aid; images, charts and embedded objects need review.
"""
import posixpath
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
XLS = 'application/vnd.ms-excel'
DOC = 'application/msword'


def reviewed_xls_pages(path, ranges, witnesses):
    """Read only source-reviewed visible cell ranges from a legacy workbook."""
    import xlrd
    from openpyxl.utils.cell import get_column_letter, range_boundaries

    if Path(path).stat().st_size > 50_000_000 or not ranges or not witnesses:
        raise ValueError('Legacy workbook is too large or its reviewed scope is missing')
    bounds = {sheet: [range_boundaries(area) for area in areas] for sheet, areas in ranges.items()}
    if any(not areas or any(None in bound for bound in areas) for areas in bounds.values()):
        raise ValueError('Legacy workbook scope needs finite visible ranges')
    book = xlrd.open_workbook(path, on_demand=True, formatting_info=True)
    pages, sections, values = [], [], {}
    try:
        if not bounds.keys() <= set(book.sheet_names()):
            raise ValueError('Reviewed sheet is absent from the legacy workbook')
        for number, name in enumerate(book.sheet_names(), 1):
            if name not in bounds:
                pages.append((number, ''))
                continue
            sheet = book.sheet_by_index(number - 1)
            if sheet.visibility:
                raise ValueError('Reviewed legacy workbook sheet is hidden')
            selected = set()
            for left, first, right, last in bounds[name]:
                if (right - left + 1) * (last - first + 1) > 500_000:
                    raise ValueError('Reviewed legacy workbook range is too large')
                for row in range(first - 1, min(last, sheet.nrows)):
                    for col in range(left - 1, min(right, sheet.row_len(row))):
                        selected.add((row, col))
            sheet_values = {}
            lines = {}
            for row, col in sorted(selected):
                has_hidden_row = getattr(sheet.rowinfo_map.get(row), 'hidden', False)
                has_hidden_column = getattr(sheet.colinfo_map.get(col), 'hidden', False)
                cell = sheet.cell(row, col)
                if has_hidden_row or has_hidden_column or cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                value = xlrd.xldate_as_datetime(cell.value, book.datemode) if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                coordinate = get_column_letter(col + 1) + str(row + 1)
                sheet_values[coordinate] = str(value)
                lines.setdefault(row, []).append(f'{coordinate}: {value}')
            values[name] = {coordinate: value for coordinate, value in sheet_values.items()
                            if coordinate in witnesses.get(name, ())}
            text = '\n'.join('\t'.join(line) for line in lines.values())
            pages.append((number, name + '\n' + text if text else ''))
            sections.append({'page': number, 'sheet': name, 'nonempty_cached_value_cells': len(sheet_values)})
    finally:
        book.release_resources()
    return pages, {'source_section_locators': sections, 'indexed_cell_witness_values': values,
                   'text_extent': 'reviewed_visible_legacy_workbook_cells', 'spreadsheet_reader': 'xlrd'}


def xlsx_pages(path, reviewed_sheet_ranges=None, *, witnessed_cells=None):
    """Read stored cells without expanding a sheet's declared blank rectangle.

    openpyxl's public row iterator pads to the worksheet dimensions. Municipal
    files can declare almost a billion empty cells, so use its streaming parser
    directly (the collector pins openpyxl 3.1.5). Cell addresses preserve the
    sparse positions. As before, formulas contribute only their cached values;
    this reader never calculates formulas or claims rendered-sheet completeness.
    """
    from openpyxl import load_workbook
    from openpyxl.utils.cell import get_column_letter, range_boundaries
    from openpyxl.worksheet._reader import WorkSheetParser

    with zipfile.ZipFile(path) as archive:
        parts = archive.infolist()
        if len(parts) > 10000 or sum(p.file_size for p in parts) > 1024**3:
            raise ValueError('Spreadsheet container size guard; original retained')
        if any(p.filename.endswith('.xml') and p.file_size > 50_000_000 for p in parts):
            raise ValueError('Spreadsheet XML part exceeds memory guard; original retained')
    # A response may have an extension such as .response; the bytes determine
    # its previously checked format, not the download's temporary filename.
    pages, locators, total_bytes = [], [], 0
    witness_values = {}
    bounded = None
    if reviewed_sheet_ranges is not None:
        bounded = {sheet: [range_boundaries(area) for area in areas]
                   for sheet, areas in reviewed_sheet_ranges.items()}
        if not bounded or any(not areas for areas in bounded.values()):
            raise ValueError("A reviewed workbook scope needs at least one finite range per selected sheet")
        if any(None in bounds for areas in bounded.values() for bounds in areas):
            raise ValueError("Reviewed workbook ranges must have finite row and column limits")
    with open(path, 'rb') as source:
        book = load_workbook(source, read_only=True, data_only=True)
        try:
            if bounded is not None and not bounded.keys() <= {
                sheet.title for sheet in book.worksheets if sheet.sheet_state == "visible"
            }:
                raise ValueError("Reviewed workbook scope must match visible sheet names in the original")
            for page, sheet in enumerate(book.worksheets, 1):
                lines, explicit_cells, valued_cells = [sheet.title], 0, 0
                ranges = None if bounded is None else bounded.get(sheet.title, [])
                if ranges == []:
                    pages.append((page, ""))
                    locators.append({'page': page, 'sheet': sheet.title, 'part': sheet._worksheet_path,
                                     'explicit_cells': 0, 'nonempty_cached_value_cells': 0,
                                     'reviewed_scope': 'sheet_held'})
                    continue
                with sheet._get_source() as stream:
                    parser = WorkSheetParser(stream, sheet._shared_strings,
                        data_only=True, epoch=book.epoch,
                        date_formats=book._date_formats,
                        timedelta_formats=book._timedelta_formats)
                    for row_number, cells in parser.parse():
                        if ranges is not None:
                            if parser.row_dimensions.get(str(row_number), {}).get("hidden") in {"1", "true"}:
                                continue
                            columns = [(left, right) for left, first, right, last in ranges
                                       if first <= row_number <= last]
                            if not columns:
                                continue
                        row = []
                        for cell in cells:
                            if ranges is not None and not any(left <= cell['column'] <= right for left, right in columns):
                                continue
                            explicit_cells += 1
                            value = cell['value']
                            if value is None or value == '':
                                continue
                            address = get_column_letter(cell['column']) + str(cell['row'])
                            entry = address + ': ' + str(value)
                            if witnessed_cells and address in witnessed_cells.get(sheet.title, ()):
                                witness_values.setdefault(sheet.title, {})[address] = str(value)
                            total_bytes += len(entry.encode('utf-8')) + 1
                            if total_bytes > 50_000_000:
                                raise ValueError('Spreadsheet text exceeds 50 MB memory guard; original retained')
                            row.append(entry)
                            valued_cells += 1
                        if row:
                            lines.append('\t'.join(row))
                pages.append((page, '\n'.join(lines) if ranges is None or valued_cells else ""))
                locators.append({'page': page, 'sheet': sheet.title,
                                 'part': sheet._worksheet_path,
                                 'explicit_cells': explicit_cells,
                                 'nonempty_cached_value_cells': valued_cells})
        finally:
            book.close()
    diagnostics = {'source_section_locators': locators,
                   'spreadsheet_reader': 'openpyxl_explicit_cells_with_coordinates',
                   'text_extent': 'stored_cell_values_only; formulas_not_calculated; drawings_not_extracted',
                   'text_validation': 'validation_not_run'}
    if witnessed_cells:
        diagnostics['indexed_cell_witness_values'] = witness_values
    return pages, diagnostics


def identify_extra(path):
    with open(path, 'rb') as stream:
        head = stream.read(32)
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', '.png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', '.jpg'
    if head.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif', '.gif'
    if head.startswith((b'II*\x00', b'MM\x00*')):
        return 'image/tiff', '.tiff'
    if head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        return 'image/webp', '.webp'
    if head.startswith(b'PK'):
        with zipfile.ZipFile(path) as archive:
            if 'ppt/presentation.xml' in archive.namelist():
                return PPTX, '.pptx'
    if head.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):
        import olefile

        with olefile.OleFileIO(path) as archive:
            if archive.exists('WordDocument') and (archive.exists('0Table') or archive.exists('1Table')):
                return DOC, '.doc'
            if archive.exists('Workbook') or archive.exists('Book'):
                return XLS, '.xls'
    raise ValueError('Additional source format not supported')


def pptx_pages(path):
    ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
          'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    pages, locators = [], []
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 10000 or sum(i.file_size for i in archive.infolist()) > 1024**3:
            raise ValueError('Office container size guard; original retained')

        def read_xml(name):
            info = archive.getinfo(name)
            if info.file_size > 50_000_000:
                raise ValueError('Office XML part exceeds memory guard')
            return ET.fromstring(archive.read(name))

        relationships = {r.attrib['Id']: r for r in read_xml('ppt/_rels/presentation.xml.rels')}
        presentation = read_xml('ppt/presentation.xml')
        # The declared slide order, not filenames, determines page numbering.
        for slide in presentation.findall('./p:sldIdLst/p:sldId', ns):
            rel = relationships[slide.attrib['{' + ns['r'] + '}id']]
            if rel.get('TargetMode') == 'External':
                raise ValueError('External slide is not an archived source part')
            part = posixpath.normpath(posixpath.join('ppt', rel.attrib['Target']))
            if not part.startswith('ppt/'):
                raise ValueError('Invalid slide part path')
            tree = read_xml(part)
            text = '\n'.join(''.join(t.text or '' for t in p.findall('.//a:t', ns))
                             for p in tree.findall('.//a:p', ns))
            page = len(pages) + 1
            pages.append((page, text))
            locators.append({'page': page, 'part': part, 'kind': 'slide'})
        # Notes are separate source sections, not visible slide text.
        notes = sorted(n for n in archive.namelist()
                       if n.startswith('ppt/notesSlides/notesSlide') and n.endswith('.xml'))
        for part in notes:
            tree = read_xml(part)
            text = '\n'.join(''.join(t.text or '' for t in p.findall('.//a:t', ns))
                             for p in tree.findall('.//a:p', ns))
            page = len(pages) + 1
            pages.append((page, text))
            locators.append({'page': page, 'part': part, 'kind': 'notes'})
    return pages, {'source_section_locators': locators,
                   'text_extent': 'native_slide_and_notes_text_only',
                   'embedded_objects_and_image_text': 'not_extracted',
                   'text_validation': 'validation_not_run'}
