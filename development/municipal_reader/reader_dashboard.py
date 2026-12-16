"""Compatibility for stored Reader templates, without changing the source catalogue."""


def archive_availability(body):
    # Older exports treated an absent query snippet as an unsearchable file.
    # Only adapt that exact template hook, before the script policy is hashed.
    old = b"el('span',row.snippet||'"
    new = "el('span',row.snippet||(Number(row.text_pages)>0&&'ניתן לחפש בטקסט של המסמך.')||'"
    return body.replace(old, new.encode(), 1)
