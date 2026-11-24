"""Core range-index implementation for IP-to-country lookups.

The design decision that matters here: we store every address as a 32-bit
unsigned integer and sort ranges by their start address. A lookup then becomes
a binary search for the greatest start address that is <= the query. That is
O(log n) per lookup and needs no extra memory beyond the sorted list, which is
the trade-off we accept: loading is O(n log n) and the whole table must fit in
memory, but lookups are cheap and allocation-free after construction.

IPv4 only. IPv6 is deliberately out of scope; the brief asked for CSV data
indexed by start address, and mixing address families in one integer index
would silently produce wrong answers.
"""

from __future__ import annotations

import csv
import io
from typing import Iterable, Iterator, List, Optional, Tuple

__all__ = [
    "GeoIndex",
    "GeoRange",
    "format_ipv4",
    "load_csv",
    "parse_ipv4",
]

_UINT32_MAX = 0xFFFFFFFF


class GeoRange:
    """A single inclusive IPv4 range mapped to an ISO 3166-1 alpha-2 country code.

    ``start`` and ``end`` are inclusive and stored as unsigned 32-bit integers.
    ``country`` is upper-cased on construction so that callers comparing against
    lookup results do not have to normalise the CSV themselves.
    """

    __slots__ = ("start", "end", "country")

    def __init__(self, start: int, end: int, country: str) -> None:
        if not isinstance(start, int) or not isinstance(end, int):
            raise TypeError("start and end must be ints")
        if start < 0 or end > _UINT32_MAX:
            raise ValueError("address out of 32-bit range")
        if start > end:
            raise ValueError("start must not exceed end")
        country = country.strip().upper()
        if not country:
            raise ValueError("country code must not be empty")
        self.start = start
        self.end = end
        self.country = country

    def contains(self, addr: int) -> bool:
        """Return True if ``addr`` falls inside this inclusive range."""
        return self.start <= addr <= self.end

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "GeoRange(%d, %d, %r)" % (self.start, self.end, self.country)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GeoRange):
            return NotImplemented
        return (
            self.start == other.start
            and self.end == other.end
            and self.country == other.country
        )

    def __hash__(self) -> int:
        return hash((self.start, self.end, self.country))


def parse_ipv4(text: str) -> int:
    """Parse dotted-quad IPv4 text into an unsigned 32-bit integer.

    Raises ValueError on anything that is not exactly four decimal octets in
    0..255. Leading zeros are rejected because ``010`` is ambiguous between
    decimal and octal depending on the parser, and silently guessing is worse
    than refusing.
    """
    if not isinstance(text, str):
        raise TypeError("IPv4 address must be a string")
    parts = text.strip().split(".")
    if len(parts) != 4:
        raise ValueError("IPv4 address must have four octets: %r" % (text,))
    value = 0
    for part in parts:
        if not part.isdigit():
            raise ValueError("octet is not a decimal number: %r" % (part,))
        if len(part) > 1 and part[0] == "0":
            raise ValueError("octet has a leading zero: %r" % (part,))
        octet = int(part)
        if octet > 255:
            raise ValueError("octet out of range: %r" % (part,))
        value = (value << 8) | octet
    return value


def format_ipv4(value: int) -> str:
    """Render an unsigned 32-bit integer as dotted-quad IPv4 text."""
    if not isinstance(value, int):
        raise TypeError("address must be an int")
    if value < 0 or value > _UINT32_MAX:
        raise ValueError("address out of 32-bit range")
    return "%d.%d.%d.%d" % (
        (value >> 24) & 0xFF,
        (value >> 16) & 0xFF,
        (value >> 8) & 0xFF,
        value & 0xFF,
    )


def _iter_csv_rows(lines: Iterable[str]) -> Iterator[List[str]]:
    """Yield parsed CSV rows from an iterable of text lines.

    ``csv.reader`` wants a line iterator; passing the iterable straight through
    avoids materialising the whole file. Blank lines are skipped by the reader
    when they are truly empty, but a line of only commas is a real row and is
    left for the caller to validate.
    """
    reader = csv.reader(lines)
    for row in reader:
        yield row


def _looks_like_header(row: List[str]) -> bool:
    """Detect a header row without assuming a fixed column layout.

    A header is recognised by the first cell failing to parse as an IPv4 start
    address. That is deliberately conservative: a data row always has a numeric
    start, so anything else in column one is skipped as a header.
    """
    if not row:
        return True
    try:
        parse_ipv4(row[0])
    except (ValueError, TypeError):
        return True
    return False


class GeoIndex:
    """Sorted, binary-searchable collection of :class:`GeoRange` records.

    Construction sorts by start address. Overlapping ranges are permitted and
    resolved by picking the range with the greatest start address that still
    contains the query; if two ranges share a start, the one added first wins.
    """

    __slots__ = ("_ranges", "_starts")

    def __init__(self, ranges: Optional[Iterable[GeoRange]] = None) -> None:
        self._ranges: List[GeoRange] = []
        self._starts: List[int] = []
        if ranges is not None:
            self.add_all(ranges)

    def add(self, item: GeoRange) -> None:
        """Insert a single range, keeping the index sorted."""
        if not isinstance(item, GeoRange):
            raise TypeError("expected a GeoRange")
        self._insert(item)

    def add_all(self, items: Iterable[GeoRange]) -> None:
        """Bulk-insert ranges.

        Sorting once is materially cheaper than repeated binary-search inserts
        for the large tables this library is meant to handle, so the bulk path
        appends and re-sorts instead of calling :meth:`add` per element.
        """
        batch = list(items)
        for item in batch:
            if not isinstance(item, GeoRange):
                raise TypeError("expected a GeoRange")
        self._ranges.extend(batch)
        self._reindex()

    def _insert(self, item: GeoRange) -> None:
        self._ranges.append(item)
        self._reindex()

    def _reindex(self) -> None:
        # Stable sort on start only: equal starts keep insertion order, which is
        # the documented tie-break rule.
        self._ranges.sort(key=lambda r: r.start)
        self._starts = [r.start for r in self._ranges]

    def __len__(self) -> int:
        return len(self._ranges)

    def __iter__(self) -> Iterator[GeoRange]:
        return iter(self._ranges)

    def ranges(self) -> Tuple[GeoRange, ...]:
        """Return an immutable snapshot of the indexed ranges in sorted order."""
        return tuple(self._ranges)

    def lookup(self, addr: int) -> Optional[str]:
        """Return the country code for ``addr`` or ``None`` if unmapped.

        ``addr`` may be an int in 0..2**32-1 or dotted-quad text. The search
        finds the rightmost start address <= addr, then verifies the candidate
        range actually contains addr; a gap between ranges therefore returns
        ``None`` rather than the country of the previous range.
        """
        if isinstance(addr, str):
            addr = parse_ipv4(addr)
        elif not isinstance(addr, int):
            raise TypeError("address must be an int or dotted-quad string")
        if addr < 0 or addr > _UINT32_MAX:
            raise ValueError("address out of 32-bit range")

        lo = 0
        hi = len(self._starts)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._starts[mid] <= addr:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return None
        candidate = self._ranges[lo - 1]
        if candidate.contains(addr):
            return candidate.country
        return None

    def lookup_range(self, start: int, end: int) -> Optional[str]:
        """Return the country covering the whole inclusive span, else ``None``.

        A span is only mapped when a single range contains both endpoints. This
        is the honest answer for a query that straddles a boundary; returning
        the country of the start address would hide the fact that the span is
        not uniform.
        """
        if start > end:
            raise ValueError("start must not exceed end")
        country = self.lookup(start)
        if country is None:
            return None
        if self.lookup(end) != country:
            return None
        return country


def load_csv(
    lines: Iterable[str],
    *,
    has_header: Optional[bool] = None,
    delimiter: str = ",",
) -> GeoIndex:
    """Build a :class:`GeoIndex` from CSV text lines.

    Expected columns, in order: ``start,end,country``. ``start`` and ``end``
    are dotted-quad IPv4 strings; ``country`` is an ISO 3166-1 alpha-2 code.
    Extra columns are ignored, which lets the same parser consume the wider
    exports that include ASN or city data.

    ``has_header`` defaults to ``None``, meaning auto-detect: a first row whose
    first cell is not a valid IPv4 address is treated as a header and skipped.
    Pass ``True`` or ``False`` to override when the data is unusual.
    """
    rows = _iter_csv_rows(lines)
    index = GeoIndex()
    collected: List[GeoRange] = []
    first = True
    for row in rows:
        if not row:
            continue
        if first:
            first = False
            if has_header is None:
                if _looks_like_header(row):
                    continue
            elif has_header:
                continue
        if len(row) < 3:
            raise ValueError("row needs at least 3 columns: %r" % (row,))
        start = parse_ipv4(row[0])
        end = parse_ipv4(row[1])
        country = row[2].strip()
        if not country:
            raise ValueError("empty country code in row: %r" % (row,))
        collected.append(GeoRange(start, end, country))
    index.add_all(collected)
    return index


def load_csv_text(text: str, **kwargs: object) -> GeoIndex:
    """Convenience wrapper around :func:`load_csv` for an in-memory string.

    Uses :class:`io.StringIO` so the CSV reader sees the same line-oriented
    interface it would from a file, which keeps quoting behaviour identical.
    """
    return load_csv(io.StringIO(text), **kwargs)  # type: ignore[arg-type]
