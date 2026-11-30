"""Tests for the AVL-based ReadingTree."""

import math
import random
from datetime import datetime, timedelta, timezone
import unittest

from reading_tree import ReadingTree


def test_sorted_inserts_stay_balanced():
    # Database rows arrive sorted by time, the worst case for a plain BST.
    count = 10_000
    tree = ReadingTree(range(count), key=lambda value: value)

    assert len(tree) == count
    # An AVL tree's height is at most about 1.44 * log2(n).
    assert tree.height <= 1.45 * math.log2(count + 2)


def test_range_matches_brute_force():
    rng = random.Random(327)
    values = [rng.randint(0, 500) for _ in range(2_000)]
    tree = ReadingTree(values, key=lambda value: value)

    for _ in range(200):
        start = rng.randint(-20, 520)
        end = start + rng.randint(0, 120)
        expected = sorted(value for value in values if start <= value < end)
        assert tree.range(start, end) == expected


def test_duplicate_timestamps_are_all_kept():
    moment = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc)
    readings = [(moment, "moisture"), (moment, "thermistor"), (moment, "ammeter")]
    tree = ReadingTree(readings, key=lambda reading: reading[0])

    assert len(tree) == 3
    assert len(tree.range(moment, moment + timedelta(seconds=1))) == 3


def test_range_end_is_exclusive_and_iteration_is_ordered():
    tree = ReadingTree([5, 1, 4, 2, 3], key=lambda value: value)

    assert tree.range(2, 4) == [2, 3]
    assert tree.range(10, 20) == []
    assert list(tree) == [1, 2, 3, 4, 5]


class ReadingTreeTests(unittest.TestCase):
    """Expose the existing tree checks to unittest discovery."""

    def test_sorted_inserts_stay_balanced(self):
        test_sorted_inserts_stay_balanced()

    def test_range_matches_brute_force(self):
        test_range_matches_brute_force()

    def test_duplicate_timestamps_are_all_kept(self):
        test_duplicate_timestamps_are_all_kept()

    def test_range_end_is_exclusive_and_iteration_is_ordered(self):
        test_range_end_is_exclusive_and_iteration_is_ordered()


def main():
    test_sorted_inserts_stay_balanced()
    test_range_matches_brute_force()
    test_duplicate_timestamps_are_all_kept()
    test_range_end_is_exclusive_and_iteration_is_ordered()
    print("Reading-tree tests passed.")


if __name__ == "__main__":
    main()
