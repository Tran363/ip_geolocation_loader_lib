"""Tests for the ip_geolocation_loader_lib range index."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ip_geolocation_loader_lib import (  # noqa: E402
    GeoIndex,
    GeoRange,
    format_ipv4,
    load_csv,
    parse_ipv4,
)


SAMPLE_CSV = """start,end,country
1.0.0.0,1.0.0.255,AU
1.0.1.0,1.0.3.255,CN
1.0.4.0,1.0.7.255,AU
2.0.0.0,2.255.255.255,US
"""


class ParseIPv4Tests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(parse_ipv4("0.0.0.0"), 0)
        self.assertEqual(parse_ipv4("255.255.255.255"), 0xFFFFFFFF)
        self.assertEqual(parse_ipv4("1.2.3.4"), (1 << 24) | (2 << 16) | (3 << 8) | 4)

    def test_roundtrip(self):
        for value in (0, 1, 0x01020304, 0xFFFFFFFF, 0x0A000001):
            self.assertEqual(parse_ipv4(format_ipv4(value)), value)

    def test_rejects_bad_octet_count(self):
        with self.assertRaises(ValueError):
            parse_ipv4("1.2.3")
        with self.assertRaises(ValueError):
            parse_ipv4("1.2.3.4.5")

    def test_rejects_out_of_range_octet(self):
        with self.assertRaises(ValueError):
            parse_ipv4("256.0.0.1")

    def test_rejects_leading_zero(self):
        with self.assertRaises(ValueError):
            parse_ipv4("01.2.3.4")

    def test_rejects_non_string(self):
        with self.assertRaises(TypeError):
            parse_ipv4(1234)  # type: ignore[arg-type]

    def test_format_rejects_out_of_range(self):
        with self.assertRaises(ValueError):
            format_ipv4(-1)
        with self.assertRaises(ValueError):
            format_ipv4(1 << 32)


class GeoRangeTests(unittest.TestCase):
    def test_country_normalised(self):
        self.assertEqual(GeoRange(0, 1, " au ").country, "AU")

    def test_start_after_end_rejected(self):
        with self.assertRaises(ValueError):
            GeoRange(10, 5, "US")

    def test_empty_country_rejected(self):
        with self.assertRaises(ValueError):
            GeoRange(0, 1, "   ")

    def test_contains_is_inclusive(self):
        r = GeoRange(10, 20, "US")
        self.assertTrue(r.contains(10))
        self.assertTrue(r.contains(20))
        self.assertFalse(r.contains(9))
        self.assertFalse(r.contains(21))


class GeoIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = load_csv(SAMPLE_CSV.splitlines())

    def test_header_skipped(self):
        self.assertEqual(len(self.index), 4)

    def test_lookup_inside_range(self):
        self.assertEqual(self.index.lookup("1.0.0.5"), "AU")
        self.assertEqual(self.index.lookup("1.0.2.0"), "CN")
        self.assertEqual(self.index.lookup("2.128.0.1"), "US")

    def test_lookup_at_boundaries(self):
        self.assertEqual(self.index.lookup("1.0.0.0"), "AU")
        self.assertEqual(self.index.lookup("1.0.0.255"), "AU")
        self.assertEqual(self.index.lookup("1.0.1.0"), "CN")

    def test_lookup_in_gap_returns_none(self):
        # 1.0.8.0 sits between 1.0.7.255 and 2.0.0.0.
        self.assertIsNone(self.index.lookup("1.0.8.0"))

    def test_lookup_below_first_range_returns_none(self):
        self.assertIsNone(self.index.lookup("0.255.255.255"))

    def test_lookup_above_last_range_returns_none(self):
        self.assertIsNone(self.index.lookup("255.255.255.255"))

    def test_lookup_accepts_int(self):
        self.assertEqual(self.index.lookup(parse_ipv4("1.0.2.0")), "CN")

    def test_lookup_rejects_bad_type(self):
        with self.assertRaises(TypeError):
            self.index.lookup(1.5)  # type: ignore[arg-type]

    def test_lookup_rejects_out_of_range(self):
        with self.assertRaises(ValueError):
            self.index.lookup(-1)
        with self.assertRaises(ValueError):
            self.index.lookup(1 << 32)

    def test_ranges_sorted_by_start(self):
        starts = [r.start for r in self.index.ranges()]
        self.assertEqual(starts, sorted(starts))

    def test_lookup_range_uniform_span(self):
        self.assertEqual(self.index.lookup_range("1.0.0.0", "1.0.0.255"), "AU")

    def test_lookup_range_straddling_boundary_returns_none(self):
        self.assertIsNone(self.index.lookup_range("1.0.0.255", "1.0.1.0"))

    def test_lookup_range_in_gap_returns_none(self):
        self.assertIsNone(self.index.lookup_range("1.0.8.0", "1.0.8.5"))

    def test_lookup_range_inverted_rejected(self):
        with self.assertRaises(ValueError):
            self.index.lookup_range(10, 1)

    def test_add_keeps_sorted(self):
        self.index.add(GeoRange(parse_ipv4("0.0.0.0"), parse_ipv4("0.0.0.1"), "ZZ"))
        self.assertEqual(self.index.lookup("0.0.0.0"), "ZZ")
        starts = [r.start for r in self.index.ranges()]
        self.assertEqual(starts, sorted(starts))

    def test_add_rejects_non_georange(self):
        with self.assertRaises(TypeError):
            self.index.add("nope")  # type: ignore[arg-type]

    def test_overlapping_ranges_prefer_greatest_start(self):
        idx = GeoIndex()
        idx.add(GeoRange(parse_ipv4("10.0.0.0"), parse_ipv4("10.0.0.255"), "AA"))
        idx.add(GeoRange(parse_ipv4("10.0.0.128"), parse_ipv4("10.0.0.255"), "BB"))
        self.assertEqual(idx.lookup("10.0.0.200"), "BB")
        self.assertEqual(idx.lookup("10.0.0.1"), "AA")


class LoadCsvTests(unittest.TestCase):
    def test_no_header_when_disabled(self):
        text = "1.0.0.0,1.0.0.255,AU\n"
        idx = load_csv(text.splitlines(), has_header=False)
        self.assertEqual(len(idx), 1)
        self.assertEqual(idx.lookup("1.0.0.5"), "AU")

    def test_header_forced(self):
        text = "start,end,country\n1.0.0.0,1.0.0.255,AU\n"
        idx = load_csv(text.splitlines(), has_header=True)
        self.assertEqual(len(idx), 1)

    def test_extra_columns_ignored(self):
        text = "1.0.0.0,1.0.0.255,AU,extra,more\n"
        idx = load_csv(text.splitlines(), has_header=False)
        self.assertEqual(idx.lookup("1.0.0.5"), "AU")

    def test_short_row_rejected(self):
        text = "1.0.0.0,1.0.0.255\n"
        with self.assertRaises(ValueError):
            load_csv(text.splitlines(), has_header=False)

    def test_empty_country_rejected(self):
        text = "1.0.0.0,1.0.0.255,   \n"
        with self.assertRaises(ValueError):
            load_csv(text.splitlines(), has_header=False)

    def test_blank_lines_ignored(self):
        text = "1.0.0.0,1.0.0.255,AU\n\n2.0.0.0,2.0.0.255,US\n"
        idx = load_csv(text.splitlines(), has_header=False)
        self.assertEqual(len(idx), 2)

    def test_empty_input_yields_empty_index(self):
        idx = load_csv([], has_header=False)
        self.assertEqual(len(idx), 0)
        self.assertIsNone(idx.lookup("1.2.3.4"))


if __name__ == "__main__":
    unittest.main()
