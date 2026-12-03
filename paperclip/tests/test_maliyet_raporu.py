"""Maliyet sorgusunun pencere ve oturum kurallarını dener."""

from contextlib import redirect_stderr
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock, patch

SPEC = spec_from_file_location(
    "maliyet_raporu", Path(__file__).resolve().parents[1] / "maliyet" / "maliyet_raporu.py"
)
report = module_from_spec(SPEC)
SPEC.loader.exec_module(report)


class CostReportTests(unittest.TestCase):
    def test_previous_run_before_cutoff_and_new_session(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE agents (id INTEGER, name TEXT);
                INSERT INTO agents VALUES (1, 'A'), (2, 'B'), (3, 'A');
                CREATE TABLE runs (
                    id INTEGER, agent_id INTEGER, session_id TEXT, started_at INTEGER,
                    input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER,
                    usd NUMERIC, reused BOOLEAN
                );
                INSERT INTO runs VALUES
                    (1, 1, 'existing', 1, 10, 20, 30, 2, false),
                    (2, 1, 'existing', 3, 20, 20, 35, 5, true),
                    (3, 1, 'existing', 4, 25, 30, 40, 9, true),
                    (4, 1, 'new', 5, 30, 35, 50, 2, false),
                    (5, 1, 'existing', 5, 30, 29, 50, 6, true),
                    (6, 2, 'existing', 6, 80, 80, 80, 7, true),
                    (7, 2, NULL, 7, 90, 90, 90, 8, true),
                    (8, 2, NULL, 8, 95, 95, 95, 9, true),
                    (9, 3, 'same-name', 9, 1, 1, 1, 10, false);
            """)
            rows = db.execute(report.TOTALS_SQL.replace("$1", "2")).fetchall()

        self.assertEqual(rows, [
            ("B", 3, 0, 24, 24),
            ("A", 4, 2, 22, 15),
            ("A", 1, 0, 10, 10),
        ])

    def test_default_window_and_positive_override(self):
        self.assertEqual(report.parse_args([]).days, 7)
        self.assertEqual(report.parse_args(["--days", "14"]).days, 14)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            report.parse_args(["--days", "0"])

    def test_query_stops_if_read_only_transaction_cannot_start(self):
        lib = Mock()
        lib.PQconnectdb.return_value = 1
        lib.PQstatus.return_value = 0
        lib.PQexec.return_value = 2
        lib.PQresultStatus.return_value = 7
        with patch.object(report, "load_libpq", return_value=lib):
            with self.assertRaisesRegex(RuntimeError, "Salt okuma"):
                report.read_report(7)

        self.assertIn(b"default_transaction_read_only=on", lib.PQconnectdb.call_args.args[0])
        lib.PQexec.assert_called_once_with(1, b"BEGIN READ ONLY")
        lib.PQexecParams.assert_not_called()
        lib.PQclear.assert_called_once_with(2)
        lib.PQfinish.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
