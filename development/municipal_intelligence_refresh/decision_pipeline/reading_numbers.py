"""Mechanical comparison only. A word join requires two independent source judgments."""
import re
import unicodedata

TOKEN = re.compile(r"[-+−]?\d+(?:[.,]\d+)*%?")
WORD = re.compile(r"(?<!\w)(?<!\d[-/.])[^\W\d_]+(?P<join>-)\d+(?:[.,]\d+)?%?(?!\w|[-/.,]\d)")


def currency(text):
    tokens = re.findall(r"₪|\$|€|£|\b(?:ILS|NIS|USD|EUR|GBP)\b|ש[\"״]?ח", text)
    return sorted("ILS" if v in ("₪","NIS","ILS") or v.startswith("ש") else v for v in tokens)


def monetary(text):
    return bool(currency(text)) or any(unicodedata.category(c)=="Sc" for c in text)


def interpreted(original, word_joins=()):
    """Return a comparison string with unchanged offsets. Never change the source."""
    if not word_joins:
        return original
    if monetary(original):
        raise ValueError("Word joins cannot change a value in monetary evidence")
    spans = [m for m in WORD.finditer(original) if m.group() in word_joins]
    if [m.group() for m in spans] != word_joins or len(set(word_joins)) != len(word_joins):
        raise ValueError("Cite each unique word-hyphen-number exactly once in printed order")
    chars = list(original)
    for match in spans:
        chars[match.start("join")] = " "
    return "".join(chars)


def profile(original, word_joins=()):
    """A literal with its source span and checked reading, never an inferred amount or unit."""
    text = interpreted(original, word_joins)
    return [dict(start=m.start(), end=m.end(), printed=m.group(),
                 reading=text[m.start():m.end()].strip(),
                 role="word_join" if text[m.start()] == " " else "literal")
            for m in TOKEN.finditer(original)]
