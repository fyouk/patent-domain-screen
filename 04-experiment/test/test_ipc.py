import sys
import unittest
from pathlib import Path


CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.ipc import IPCFormatError, canonical_ipc_main_group, unordered_pairs


class CanonicalIPCMainGroupTests(unittest.TestCase):
    def test_preserves_variable_length_main_group(self):
        self.assertEqual(
            canonical_ipc_main_group("H", "3", "m", "007"),
            "H03M7",
        )

    def test_builds_two_digit_class_and_multi_digit_main_group(self):
        self.assertEqual(
            canonical_ipc_main_group("a", "1", "K", "67"),
            "A01K67",
        )

    def test_rejects_non_ipc_section(self):
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("Y", "2", "E", "10")

    def test_rejects_non_ascii_subclass_letter(self):
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("G", "06", "中", "20")

    def test_rejects_zero_class(self):
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("G", "00", "N", "20")

    def test_rejects_non_ascii_digits(self):
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("G", "０６", "N", "20")
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("G", "06", "N", "２０")

    def test_rejects_missing_main_group(self):
        with self.assertRaises(IPCFormatError):
            canonical_ipc_main_group("G", "06", "N", "")


class UnorderedPairTests(unittest.TestCase):
    def test_deduplicates_codes_before_pairing(self):
        pairs = unordered_pairs(["C07H21", "A01K67", "C07H21", "H03M7"])

        self.assertEqual(
            pairs,
            [
                ("A01K67", "C07H21"),
                ("A01K67", "H03M7"),
                ("C07H21", "H03M7"),
            ],
        )

    def test_k_unique_codes_produce_k_choose_two_pairs(self):
        codes = ["A01K67", "C07H21", "G06T5", "H03M7"]

        self.assertEqual(len(unordered_pairs(codes)), 6)

    def test_fewer_than_two_unique_codes_produce_no_pairs(self):
        self.assertEqual(unordered_pairs([]), [])
        self.assertEqual(unordered_pairs(["G06N10"]), [])
        self.assertEqual(unordered_pairs(["G06N10", "G06N10"]), [])


if __name__ == "__main__":
    unittest.main()
