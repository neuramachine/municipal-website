"""A bounded Python PDF reader; never load the native engine that crashed."""
import argparse
import json


def write_record(stream, value):
    # Escape Unicode paragraph/line separators too. They are source characters,
    # not record delimiters; a page must remain exactly one physical JSON line.
    stream.write(json.dumps(value, ensure_ascii=True) + '\n')
    stream.flush()


def write_pages(pages, stream):
    write_record(stream, {'total_pages': len(pages)})
    for number, page in enumerate(pages, 1):
        try:
            text = page.extract_text() or ''
        except Exception as exc:
            # Keep the parser's limits. Record this page explicitly and continue
            # to later pages instead of losing the remainder of the document.
            write_record(stream, {'page_error': number,
                                  'error': type(exc).__name__ + ': ' + str(exc)[:500]})
            continue
        write_record(stream, {'page': number, 'text': text})


def main():
    p = argparse.ArgumentParser()
    p.add_argument('source')
    p.add_argument('output')
    p.add_argument('--engine', choices=['pypdf'], default='pypdf')
    p.add_argument('--stream-work-limit', type=int, choices=[2_000_000, 6_000_000], default=2_000_000)
    a = p.parse_args()
    with open(a.output, 'w') as stream:
        from pypdf import PdfReader, apply_configuration
        document = PdfReader(a.source)
        if document.is_encrypted:
            # Some publicly readable PDFs carry an encryption flag but require
            # no password to open. Do not reject those solely for the flag;
            # genuinely password-protected files remain explicit failures.
            if not document.decrypt(''):
                raise ValueError('PDF requires an opening password')
            write_record(stream, {'encryption_status': 'opened_with_empty_password'})
        with apply_configuration(stream_parsing_work_maximum_count=a.stream_work_limit):
            write_pages(document.pages, stream)


if __name__ == '__main__':
    main()
