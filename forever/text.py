"""Small text helpers shared by every command: printable text, money, ages, numbers."""
import time
import unicodedata

# control (but tab and newline), format (zero-width, bidi, the tag block, soft hyphen, BOM), surrogate, private use,
# unassigned
REMOVED = ('Cc', 'Cf', 'Cs', 'Co', 'Cn')
# the other line and page breaks: each becomes a space, so that the words on its two sides stay apart, no text can
# start a line of its own and `me json` stays JSON (a CR right before a newline goes: CR LF is one line break)
SPACED = '\r\x0b\x0c\x85\u2028\u2029'


class _Decided(dict):
    """str.translate's table: what each code point becomes (itself, a space, or None: it goes), decided the first
    time it is seen and kept, so that a 15 MB `me json --all` does not ask unicodedata 15 million times. Kept for
    at most 65536 code points (all of them would take about 90 MB); the rest are decided each time."""

    def __missing__(self, cp):
        c = chr(cp)
        to = ' ' if c in SPACED else cp if c in '\t\n' or unicodedata.category(c) not in REMOVED else None
        if len(self) < 65536:
            self[cp] = to
        return to


DECIDED = _Decided()


def printable(s):
    """Text as it may reach a terminal and Claude: names and texts from other sites and files may hold terminal
    sequences or invisible characters, so those go; the other line breaks and separators become spaces. Letters of
    every script, digits, punctuation, symbols, combining marks and spaces stay."""
    if s.isprintable():
        return s
    return s.replace('\r\n', '\n').translate(DECIDED)


def money(copper):
    """12345 -> '1g 23s 45c' (the game's own way of writing copper)."""
    try:
        c = int(float(copper or 0))
    except (TypeError, ValueError):
        return '?'
    sign = '-' if c < 0 else ''
    g, rest = divmod(abs(c), 10000)
    s, cc = divmod(rest, 100)
    parts = [p for p in ('%dg' % g if g else '', '%ds' % s if s else '', '%dc' % cc if cc or not (g or s) else '') if p]
    return sign + ' '.join(parts)


def ago(ts, now=None):
    """A unix time -> '5 min ago', '3.2 h ago', '4 days ago'; 'never' for nothing."""
    if not ts:
        return 'never'
    now = time.time() if now is None else now
    d = max(0.0, now - float(ts))
    if d < 90:
        return '%d s ago' % d
    if d < 5400:
        return '%d min ago' % (d // 60)
    if d < 172800:
        return '%.1f h ago' % (d / 3600)
    return '%d days ago' % (d // 86400)


def num(n):
    """34000 -> '34,000'."""
    try:
        return format(int(n), ',')
    except (TypeError, ValueError):
        return str(n)


def coords(x, y):
    try:
        return '%.1f, %.1f' % (float(x), float(y))
    except (TypeError, ValueError):
        return '?'
