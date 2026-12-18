import contextlib
import csv
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest

import orderlens


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "orders.db"

    def feed(self, rows):
        path = self.root / "feed.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(orderlens.HEADER)
            writer.writerows(rows)
        return path

    def row(self, identifier="A", amount="0.10", category="Books"):
        return [identifier, "2026-11-09", category, amount]

    def test_import_persistence_and_exact_cents(self):
        orderlens.import_orders(self.db, self.feed([self.row(), self.row("B", "0.20")]))
        self.assertEqual(orderlens.summary(self.db), [("Books", 2, 30)])

    def test_repeat_import_and_duplicate_in_file(self):
        path = self.feed([self.row(), self.row()])
        self.assertEqual(orderlens.import_orders(self.db, path), {"inserted": 1, "duplicates": 1})
        self.assertEqual(orderlens.import_orders(self.db, path), {"inserted": 0, "duplicates": 2})
        self.assertEqual(orderlens.summary(self.db), [("Books", 1, 10)])

    def test_conflict_rolls_back_earlier_insert(self):
        orderlens.import_orders(self.db, self.feed([self.row()]))
        with self.assertRaisesRegex(ValueError, "batch rolled back"):
            orderlens.import_orders(self.db, self.feed([self.row("B"), self.row(amount="9.99")]))
        self.assertEqual(orderlens.summary(self.db), [("Books", 1, 10)])

    def test_same_batch_conflict_rolls_back(self):
        with self.assertRaises(ValueError):
            orderlens.import_orders(self.db, self.feed([self.row(), self.row(amount="9.99")]))
        self.assertEqual(orderlens.summary(self.db), [])

    def test_validation_before_database_creation(self):
        for amount in ("NaN", "-1", "1.001", "1e3", "10000000", ""):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                orderlens.import_orders(self.db, self.feed([self.row(), self.row("B", amount)]))
            self.assertFalse(self.db.exists())

    def test_header_row_shape_and_dates(self):
        for content in (
            "wrong,header\n", "order_id,order_date,category,amount\nA,2026-11-09,Books\n",
            "order_id,order_date,category,amount\nA,2026-02-30,Books,1\n",
            "order_id,order_date,category,amount\nA,20261109,Books,1\n",
        ):
            with self.subTest(content=content):
                path = self.root / "invalid.csv"
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    orderlens.import_orders(self.db, path)

    def test_filter_and_escaped_report(self):
        category = "<script>alert(1)</script>"
        orderlens.import_orders(self.db, self.feed([self.row(category=category), self.row("B", "2.00", "Other")]))
        rows = orderlens.summary(self.db, category)
        self.assertEqual(rows, [(category, 1, 10)])
        report = orderlens.render_report(rows)
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertEqual(orderlens.summary(self.db, "Missing"), [])
        self.assertIn("No matching orders", orderlens.render_report([]))

    def test_read_does_not_create_database(self):
        with self.assertRaises(sqlite3.OperationalError):
            orderlens.summary(self.db)
        self.assertFalse(self.db.exists())

    def test_empty_feed_and_sql_constraint(self):
        orderlens.import_orders(self.db, self.feed([]))
        self.assertEqual(orderlens.summary(self.db), [])
        with contextlib.closing(sqlite3.connect(self.db)) as connection, connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO orders VALUES ('A','2026-11-09','Books',-1)")

    def test_report_protects_existing_files_and_database(self):
        orderlens.import_orders(self.db, self.feed([self.row()]))
        output = self.root / "report.html"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(orderlens.main(["--db", str(self.db), "report", "--output", str(output)]), 0)
            content = output.read_text(encoding="utf-8")
            self.assertEqual(orderlens.main(["--db", str(self.db), "report", "--output", str(output)]), 1)
            self.assertEqual(output.read_text(encoding="utf-8"), content)
            self.assertEqual(orderlens.main(["--db", str(self.db), "report", "--output", str(self.db)]), 1)
        self.assertEqual(orderlens.summary(self.db), [("Books", 1, 10)])


if __name__ == "__main__":
    unittest.main()
