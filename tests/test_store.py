import sqlite3
import tempfile
import unittest
from pathlib import Path

from eco_government_event_ledger import GovernmentEventLedger


class GovernmentEventLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "ledger.sqlite"
        self.ledger = GovernmentEventLedger(self.database)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_append_persists_ordered_hash_chain(self) -> None:
        first = self.ledger.append(
            "application.received",
            "permit-104",
            {"department": "transport", "status": "received"},
            "2026-03-01T10:00:00+01:00",
        )
        second = self.ledger.append(
            "application.reviewed", "permit-104", {"status": "approved"}
        )

        self.assertEqual(first.sequence, 1)
        self.assertEqual(first.occurred_at, "2026-03-01T09:00:00.000000Z")
        self.assertEqual(second.sequence, 2)
        self.assertEqual(second.previous_digest, first.digest)
        self.assertEqual([event.sequence for event in self.ledger.events()], [1, 2])
        self.assertEqual([event.sequence for event in self.ledger.events(after_sequence=1)], [2])
        self.assertTrue(self.ledger.verify())

    def test_invalid_values_are_rejected_before_append(self) -> None:
        with self.assertRaises(ValueError):
            self.ledger.append("bad event", "permit-1", {"status": "received"})
        with self.assertRaises(ValueError):
            self.ledger.append("received", "permit-1", {"value": float("nan")})
        with self.assertRaises(ValueError):
            self.ledger.append("received", "permit-1", {"status": "received"}, "2026-01-01")
        self.assertEqual(self.ledger.events(), [])

    def test_database_triggers_enforce_append_only_rows(self) -> None:
        self.ledger.append("application.received", "permit-104", {"status": "received"})
        connection = sqlite3.connect(self.database)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "UPDATE government_events SET payload_json = '{}' WHERE sequence = 1"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM government_events WHERE sequence = 1")
        finally:
            connection.close()

    def test_verification_detects_out_of_band_tampering(self) -> None:
        self.ledger.append("application.received", "permit-104", {"status": "received"})
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("DROP TRIGGER government_events_no_update")
            connection.execute(
                "UPDATE government_events SET payload_json = '{}' WHERE sequence = 1"
            )
            connection.commit()
        finally:
            connection.close()
        self.assertFalse(self.ledger.verify())

    def test_in_memory_database_stays_open_across_connections(self) -> None:
        ledger = GovernmentEventLedger(":memory:")
        ledger.append("application.received", "permit-104", {"status": "received"})
        self.assertTrue(ledger.verify())


if __name__ == "__main__":
    unittest.main()
