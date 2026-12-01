from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from unittest import TestCase

from reporter import duration_from_packets


def packet(pts=None, duration=None, *, dts=None, size=1024):
    return SimpleNamespace(pts=pts, dts=dts, duration=duration, size=size, time_base=Fraction(1, 1000))


class PacketDurationTests(TestCase):
    def test_stream_without_timestamps_uses_measured_packet_durations(self):
        packets = [packet(duration=100) for _ in range(25)] + [packet(size=0)]
        self.assertEqual(duration_from_packets(packets), Decimal("2.5"))

    def test_reordered_timestamps_and_missing_final_packet_duration(self):
        packets = [packet(1000, 300), packet(1600), packet(1300, 300)]
        self.assertEqual(duration_from_packets(packets), Decimal("0.9"))

    def test_dts_used_when_pts_is_absent(self):
        packets = [packet(dts=500, duration=100), packet(dts=600, duration=200)]
        self.assertEqual(duration_from_packets(packets), Decimal("0.3"))

    def test_incomplete_timing_is_not_guessed_from_packet_count(self):
        self.assertIsNone(duration_from_packets([packet(duration=100), packet()]))
        self.assertIsNone(duration_from_packets([packet(size=0)]))
