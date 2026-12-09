"""Append-only, hash-chained SQLite ledger for public-service events."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

_GENESIS = "0" * 64
_MAX_PAYLOAD_BYTES = 1_048_576
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


@dataclass(frozen=True)
class GovernmentEvent:
    """A persisted, immutable public-service event."""

    sequence: int
    event_type: str
    resource_id: str
    occurred_at: str
    payload: dict[str, object]
    previous_digest: str
    digest: str


def _validate_identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be 1-128 safe identifier characters")
    return value


def _normalize_timestamp(value: str | None) -> str:
    if value is None:
        moment = datetime.now(timezone.utc)
    else:
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, ValueError) as error:
            raise ValueError("occurred_at must be an ISO-8601 timestamp with timezone") from error
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        moment = moment.astimezone(timezone.utc)
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _canonical_json(value: object) -> str:
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (RecursionError, TypeError, ValueError) as error:
        raise ValueError("payload must contain only finite JSON values") from error
    if len(encoded.encode("utf-8")) > _MAX_PAYLOAD_BYTES:
        raise ValueError("payload must be no larger than 1 MiB")
    return encoded


def _digest(
    sequence: int,
    event_type: str,
    resource_id: str,
    occurred_at: str,
    payload_json: str,
    previous_digest: str,
) -> str:
    content = json.dumps(
        [sequence, event_type, resource_id, occurred_at, payload_json, previous_digest],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class GovernmentEventLedger:
    """Persist validated events in SQLite with a verifiable append-only hash chain."""

    def __init__(self, database: str | Path) -> None:
        self._anchor: sqlite3.Connection | None = None
        self.database = str(database)
        if self.database == ":memory:":
            self.database = f"file:government-ledger-{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._anchor = sqlite3.connect(self.database, uri=True)
        if self.database != ":memory:":
            if self._anchor is None:
                Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(
            self.database, timeout=10, uri=self.database.startswith("file:")
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS government_events (
                    sequence INTEGER PRIMARY KEY CHECK (sequence > 0),
                    event_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    previous_digest TEXT NOT NULL CHECK (length(previous_digest) = 64),
                    digest TEXT NOT NULL CHECK (length(digest) = 64)
                )
                """
            )
            connection.execute(
                """
                CREATE TRIGGER IF NOT EXISTS government_events_no_update
                BEFORE UPDATE ON government_events
                BEGIN
                    SELECT RAISE(ABORT, 'government events are append-only');
                END
                """
            )
            connection.execute(
                """
                CREATE TRIGGER IF NOT EXISTS government_events_no_delete
                BEFORE DELETE ON government_events
                BEGIN
                    SELECT RAISE(ABORT, 'government events are append-only');
                END
                """
            )
            connection.commit()

    def append(
        self,
        event_type: str,
        resource_id: str,
        payload: dict[str, object],
        occurred_at: str | None = None,
    ) -> GovernmentEvent:
        """Validate and atomically append an event, returning its sequence and digest."""
        event_type = _validate_identifier(event_type, "event_type")
        resource_id = _validate_identifier(resource_id, "resource_id")
        if not isinstance(payload, dict) or any(not isinstance(key, str) for key in payload):
            raise ValueError("payload must be a JSON object with string keys")
        payload_json = _canonical_json(payload)
        timestamp = _normalize_timestamp(occurred_at)

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT sequence, digest FROM government_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            sequence = 1 if row is None else row["sequence"] + 1
            previous_digest = _GENESIS if row is None else row["digest"]
            digest = _digest(
                sequence, event_type, resource_id, timestamp, payload_json, previous_digest
            )
            connection.execute(
                """
                INSERT INTO government_events
                    (sequence, event_type, resource_id, occurred_at, payload_json,
                     previous_digest, digest)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sequence,
                    event_type,
                    resource_id,
                    timestamp,
                    payload_json,
                    previous_digest,
                    digest,
                ),
            )
            connection.commit()
        return GovernmentEvent(
            sequence,
            event_type,
            resource_id,
            timestamp,
            json.loads(payload_json),
            previous_digest,
            digest,
        )

    def events(self, after_sequence: int = 0, limit: int = 100) -> list[GovernmentEvent]:
        """Return events in sequence order, optionally paginated from a sequence number."""
        if (
            isinstance(after_sequence, bool)
            or not isinstance(after_sequence, int)
            or after_sequence < 0
        ):
            raise ValueError("after_sequence must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT sequence, event_type, resource_id, occurred_at, payload_json,
                       previous_digest, digest
                FROM government_events
                WHERE sequence > ?
                ORDER BY sequence
                LIMIT ?
                """,
                (after_sequence, limit),
            ).fetchall()
        return [
            GovernmentEvent(
                row["sequence"],
                row["event_type"],
                row["resource_id"],
                row["occurred_at"],
                json.loads(row["payload_json"]),
                row["previous_digest"],
                row["digest"],
            )
            for row in rows
        ]

    def verify(self) -> bool:
        """Recompute the complete chain and return false for gaps or altered rows."""
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT sequence, event_type, resource_id, occurred_at, payload_json,
                           previous_digest, digest
                    FROM government_events
                    ORDER BY sequence
                    """
                ).fetchall()
            previous_digest = _GENESIS
            for expected_sequence, row in enumerate(rows, start=1):
                if row["sequence"] != expected_sequence:
                    return False
                if row["previous_digest"] != previous_digest:
                    return False
                calculated = _digest(
                    row["sequence"],
                    row["event_type"],
                    row["resource_id"],
                    row["occurred_at"],
                    row["payload_json"],
                    previous_digest,
                )
                if not hmac.compare_digest(row["digest"], calculated):
                    return False
                previous_digest = row["digest"]
            return True
        except (sqlite3.Error, ValueError, TypeError, json.JSONDecodeError):
            return False


__all__ = ["GovernmentEvent", "GovernmentEventLedger"]
