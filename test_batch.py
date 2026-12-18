from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from batch import baseline, decide, open_progress, register_from, seal
from page_reader import Word, exact_value, parse
from score import score


def page(file="batch-001.pdf", number=1, sha="one", **overrides):
    return {"file": file, "page": number, "pixel_sha256": sha,
            "kind": "INV", "ref": "00100021", "date": "2026-10-22", "account": "000039",
            "net_cents": 1000, "tax_cents": 50, "total_cents": 1050,
            "title_kind": "INV", "intake_issues": [], "disputed": [], **overrides}


class Checks(unittest.TestCase):
    register = {"00100021": ("000039", 1050)}

    def test_preserve_leading_zeros_and_strict_formats(self):
        self.assertEqual(exact_value("ref", "00100021"), "00100021")
        self.assertEqual(exact_value("account", "000039"), "000039")
        self.assertIsNone(exact_value("ref", "0010021"))
        self.assertIsNone(exact_value("account", "O00039"))
        self.assertIsNone(exact_value("total_cents", "10.5"))
        self.assertIsNone(exact_value("date", "2026-02-30"))
        self.assertEqual(exact_value("total_cents", "10.50"), 1050)

    def test_french_title_and_leading_zero_fields(self):
        reading = parse([
            Word("Reçu", 10, 5, 88, 25, 83),
            Word("Type:", 10, 50, 70, 25, 90), Word("RCPT", 101, 50, 75, 25, 90),
            Word("Ref:", 10, 90, 66, 25, 90), Word("00100021", 101, 90, 140, 25, 90),
            Word("Account:", 10, 140, 96, 25, 90), Word("000039", 120, 140, 145, 25, 90),
        ])
        self.assertEqual((reading["title_kind"], reading["kind"], reading["language"]), ("RCPT", "RCPT", "fr"))
        self.assertEqual(reading["ref"], "00100021")
        self.assertEqual(reading["account"], "000039")

    def test_damaged_amount_remains_blank(self):
        row = page(total_cents=None)
        self.assertEqual(baseline(row, self.register), ["unreadable_fields"])
        self.assertIsNone(row["total_cents"])

    def test_arithmetic_and_register_are_independent_controls(self):
        self.assertEqual(baseline(page(net_cents=1010), self.register), ["printed_arithmetic"])
        self.assertEqual(baseline(page(net_cents=1020, total_cents=1070), self.register), ["register_mismatch"])

    def test_same_ref_conflict_holds_both_across_files(self):
        left = page("batch-001.pdf")
        right = page("batch-014.pdf", number=2, sha="other", net_cents=1020, total_cents=1070)
        observed = decide([right, left], self.register)
        self.assertTrue(all(row["disposition"] == "HOLD" for row in observed))
        self.assertEqual(left["linked_source"], ["batch-014.pdf", 2])
        self.assertEqual(right["issues"], ["conflicting_ref", "register_mismatch"])

    def test_duplicate_keeps_earliest_once(self):
        left = page("batch-001.pdf", 4)
        right = page("batch-020.pdf", 2)
        self.assertEqual([row["disposition"] for row in decide([right, left], self.register)],
                         ["DUPLICATE", "CLEAR"])
        self.assertEqual(right["linked_source"], ["batch-001.pdf", 4])

    def test_duplicate_reference_does_not_choose_a_control_row(self):
        with self.assertRaisesRegex(ValueError, "Duplicate key"):
            register_from(b"ref,account,expected_cents\n00100021,000039,1050\n00100021,000039,1050\n")

    def test_changed_manifest_rejected_without_editing_progress(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "data.db"
            with closing(open_progress(path, {"input": "first"})) as db:
                with db:
                    db.execute("INSERT INTO pages VALUES('batch-001.pdf',1,'value')")
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "changed"):
                open_progress(path, {"input": "changed"})
            self.assertEqual(path.read_bytes(), before)

    def test_prediction_publication_cannot_replace_an_existing_file(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "result.json"
            seal(path, b"pinned")
            with self.assertRaises(FileExistsError):
                seal(path, b"other")
            self.assertEqual(path.read_bytes(), b"pinned")

    def test_independent_score_detects_same_total_wrong_record_field(self):
        observed = {"pages": decide([page()], self.register)}
        truth = [page(layout="alpha", language="en", rotation=0, reason="", tax_cents=60, net_cents=990)]
        scored = score(observed, truth)
        self.assertEqual(scored["summary"]["false_clears"], 1)
        self.assertEqual(scored["difference_cents"], 0)

    def test_independent_score_rejects_dropped_pages(self):
        with self.assertRaisesRegex(ValueError, "accounting"):
            score({"pages": []}, [page()])


if __name__ == "__main__":
    unittest.main()
