# ip_geolocation_loader_lib

Load an IP-to-country CSV table into memory and answer range lookups with a
binary search over sorted start addresses.

```python
from ip_geolocation_loader_lib import load_csv, parse_ipv4

csv_text = """start,end,country
1.0.0.0,1.0.0.255,AU
1.0.1.0,1.0.3.255,CN
2.0.0.0,2.255.255.255,US
"""

index = load_csv(csv_text.splitlines())
print(index.lookup("1.0.2.7"))   # 'CN'
print(index.lookup("1.0.8.0"))   # None - the address falls in a gap
print(index.lookup(parse_ipv4("2.0.0.1")))  # 'US'
```

## Why this exists

The usual way to answer "which country is this IP in?" against a CSV dump is
to scan the rows until one range contains the address. That is O(n) per query
and becomes unusable once the table has tens of thousands of rows and the
caller is doing a lookup per request.

This library pays the sorting cost once, at load time, and stores each address
as a 32-bit integer. Lookups then binary-search for the largest start address
not greater than the query and verify the candidate range actually contains it.
The trade-off is explicit: the whole table must fit in memory and loading is
O(n log n), in exchange for O(log n) lookups that allocate nothing after
construction. Nothing is read lazily from disk.

## The awkward edge

Gaps are real. A CSV export of allocated blocks does not cover the whole
address space, so `lookup` returns `None` for an address that sits between two
ranges rather than the country of the nearest preceding range. The same applies
to `lookup_range`, which returns a country only when a single range covers both
endpoints — a span that straddles a boundary is reported as unmapped instead of
silently picking one side.

## API

- `parse_ipv4(text) -> int` — dotted-quad to unsigned 32-bit integer. Rejects
  wrong octet counts, out-of-range octets, and leading zeros (which are
  ambiguous between decimal and octal).
- `format_ipv4(value) -> str` — the inverse.
- `GeoRange(start, end, country)` — an inclusive range. `country` is stripped
  and upper-cased. `contains(addr)` tests membership.
- `GeoIndex(ranges=None)` — a sorted index. Methods: `add(range)`,
  `add_all(iterable)`, `ranges()` (immutable sorted snapshot),
  `lookup(addr)`, `lookup_range(start, end)`, plus `len()` and iteration.
- `load_csv(lines, has_header=None, delimiter=',') -> GeoIndex` — parse
  `start,end,country` rows. Extra columns are ignored. `has_header=None`
  auto-detects a header by checking whether the first cell parses as IPv4.

Addresses may be passed to `lookup` and `lookup_range` either as integers or as
dotted-quad strings. IPv4 only; IPv6 is out of scope.

## Design notes

The window stores values eagerly rather than keeping running aggregates. Running
sums drift with floating point over long streams, and recomputing from a small
buffer is cheap enough that the drift is not worth the speed.

