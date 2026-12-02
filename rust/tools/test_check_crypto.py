"""Prevent a new crypto mismatch from being hidden by the weak-key exception."""
import unittest

from check_crypto import APPROVED, GateFailure, compare


class CryptoGateTests(unittest.TestCase):
    def test_ordinary_and_newly_named_mismatches_are_never_waived(self):
        for name in ("ordinary", "approved-weak-key/new", "approved-weak-key/raw-99"):
            with self.assertRaises(GateFailure):
                compare(name, "python-to-rust", True, False)

    def test_only_original_acceptance_and_strict_rejection_are_allowed(self):
        for name in APPROVED:
            self.assertEqual(compare(name, "python-to-rust", True, False)["approved_difference"],
                             "strict-weak-key")
            for expected, actual in [(False, False), (True, True), (True, 0),
                                     ({"ok": True}, False), ({"ok": True}, {"ok": False}),
                                     ({"ok": True}, {"ok": False, "code": "OTHER"})]:
                with self.assertRaises(GateFailure):
                    compare(name, "python-to-rust", expected, actual)

    def test_equal_values_with_different_wire_types_are_rejected(self):
        for expected, actual in [(True, 1), (False, 0)]:
            with self.assertRaises(GateFailure):
                compare("typed-result", "rust-to-python", expected, actual)
        result = compare("accepted", "rust-to-python", True, True)
        self.assertEqual(result["expected_sha256"], result["actual_sha256"])
        self.assertIsNone(result["approved_difference"])


if __name__ == "__main__":
    unittest.main()
