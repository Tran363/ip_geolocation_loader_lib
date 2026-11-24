"""Load and index IP-to-country CSV data for fast range lookup.

Public API:
    GeoIndex          - sorted range index with binary search lookup
    load_csv          - parse an iterable of CSV lines into a GeoIndex
    parse_ipv4        - convert dotted-quad IPv4 text to a 32-bit int
    format_ipv4       - convert a 32-bit int back to dotted-quad text
    GeoRange          - a single (start, end, country) record
"""

from .core import (
    GeoIndex,
    GeoRange,
    format_ipv4,
    load_csv,
    parse_ipv4,
)

__all__ = [
    "GeoIndex",
    "GeoRange",
    "format_ipv4",
    "load_csv",
    "parse_ipv4",
]
