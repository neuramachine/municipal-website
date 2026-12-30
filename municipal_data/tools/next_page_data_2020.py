"""Read literal public page data without executing JavaScript or private APIs.

This helper only discovers pointers. Its output is not accepted rendered text,
publication dates, document classifications, or proof of account ownership.
The route conversion must have a separately reviewed public-client contract.
"""
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup


def records(path):
    chunks = []
    prefix = 'self.__next_f.push('
    for script in BeautifulSoup(Path(path).read_bytes(), 'html.parser').find_all('script'):
        value = (script.string or '').strip()
        if not (value.startswith(prefix) and value.endswith(')')):
            continue
        try:
            array = json.loads(value[len(prefix):-1])
        except ValueError:
            continue
        if isinstance(array, list) and len(array) > 1 and isinstance(array[1], str):
            chunks.append(array[1])
    result = {}
    # The public client uses byte-counted T records for long strings, including
    # HTML with newlines. Splitting all records on LF would lose the next record
    # and its page data. Keep UTF-8 byte lengths exact; never repair source text.
    raw = ''.join(chunks).encode('utf-8')
    cursor = 0
    while cursor < len(raw):
        if raw[cursor:cursor+1] == b'\n':
            cursor += 1
            continue
        header = re.match(rb'([0-9a-f]+):', raw[cursor:])
        if not header:
            raise ValueError('Unrecognized public page record boundary')
        key = header[1].decode('ascii')
        cursor += header.end()
        if raw[cursor:cursor+1] == b'T':
            length = re.match(rb'T([0-9a-f]+),', raw[cursor:])
            if not length:
                raise ValueError('Malformed public text record length')
            cursor += length.end()
            end = cursor + int(length[1], 16)
            if end > len(raw):
                raise ValueError('Truncated public text record')
            result[key] = raw[cursor:end].decode('utf-8')
            cursor = end
            continue
        end = raw.find(b'\n', cursor)
        if end < 0:
            end = len(raw)
        payload = raw[cursor:end]
        cursor = end + 1
        # Module imports, hints and other protocol records are not page data.
        if payload[:1] not in {b'[', b'{', b'"'}:
            continue
        try:
            result[key] = json.loads(payload)
        except ValueError:
            raise ValueError('Incomplete public JSON record: ' + key) from None
    return result


def objects(value, position='$'):
    if isinstance(value, dict):
        yield position, value
        for key, part in value.items():
            yield from objects(part, position + '.' + key)
    elif isinstance(value, list):
        for index, part in enumerate(value):
            yield from objects(part, f'{position}[{index}]')


def expand(value, data, seen=()):
    if isinstance(value, str) and re.fullmatch(r'\$[0-9a-f]+', value):
        key = value[1:]
        if key in data and key not in seen:
            return expand(data[key], data, (*seen, key))
    if isinstance(value, dict):
        return {key: expand(part, data, seen) for key, part in value.items()}
    if isinstance(value, list):
        return [expand(part, data, seen) for part in value]
    return value


def client_route(path, home, language):
    """Literal equivalent of the reviewed client's public locale URL helper."""
    if not isinstance(path, str) or not path.startswith('/'):
        return None
    if urlsplit(path).query or urlsplit(path).fragment:
        return None
    home = home or '/' + language + '/'
    if not home.endswith('/'):
        home += '/'
    if not path.endswith('/'):
        path += '/'
    path = path.replace(home, '', 1)
    if not path.startswith('/' + language + '/'):
        path = '/' + language + (path if path.startswith('/') else '/' + path)
    return path


def page_payloads(path, data=None):
    """Keep the public page's original values as JSON, without interpreting them."""
    data = records(path) if data is None else data
    result = []
    for key, record in data.items():
        for position, value in objects(record, key):
            if isinstance(value.get('data'), dict) and value['data'].get('contentType'):
                result.append({'record_position': position + '.data',
                               'value': expand(value['data'], data)})
    return result


def discover(path, source_url):
    data = records(path)
    information = []
    content = [(item['record_position'], item['value']) for item in page_payloads(path, data)]
    for key, record in data.items():
        for position, value in objects(record, key):
            if isinstance(value.get('siteInfo'), dict):
                information.append(value['siteInfo'])
    language = urlsplit(source_url).path.strip('/').split('/')[0]
    if not re.fullmatch('[a-z]{2}', language):
        raise ValueError('No literal public language segment')
    choices = set()
    for info in information:
        for item in info.get('languages') or []:
            if item.get('code') == language:
                choices.add(item.get('homePageUrl') or info.get('homePageUrl'))
    if len(choices) != 1:
        raise ValueError('Missing or conflicting public page-root mapping')
    home = choices.pop()
    result = []
    seen = set()
    for content_position, value in content:
        # Traverse actual page properties; site configuration is not a page list.
        for position, node in objects(value.get('properties') or {}, content_position + '.properties'):
            route = node.get('route')
            if isinstance(route, dict) and route.get('path') and not route.get('queryString'):
                literal = route['path']
                converted = client_route(literal, home, language)
                if converted:
                    target = urljoin(source_url, converted)
                    if target not in seen:
                        seen.add(target)
                        result.append({'url': target, 'literal': literal,
                                       'position': position + '.route.path',
                                       'method': 'public_client_route_candidate',
                                       'publisher_link_text': node.get('title') or node.get('name') or ''})
            for key, part in node.items():
                if not isinstance(part, str):
                    continue
                pointers = []
                if key.lower() in {'url', 'src', 'href', 'link'} and part.startswith(('http://', 'https://', '/')):
                    pointers.append(part)
                if '<' in part and '>' in part:
                    for tag in BeautifulSoup(part, 'html.parser').select('a[href],img[src]'):
                        pointers.append(tag.get('href') or tag.get('src'))
                for literal in pointers:
                    target = urljoin(source_url, literal)
                    parsed = urlsplit(target)
                    if parsed.scheme not in {'http', 'https'} or parsed.username or parsed.password or target in seen:
                        continue
                    seen.add(target)
                    result.append({'url': target, 'literal': literal,
                                   'position': position + '.' + key,
                                   'method': 'literal_public_pointer',
                                   'publisher_link_text': node.get('title') or node.get('name') or ''})
    return {'source_url': source_url, 'language': language, 'public_home_path': home,
            'json_record_count': len(data), 'links': result,
            'text_validation': 'validation_not_run', 'coverage_complete': False}
