# eco-government-event-ledger

An offline-first, append-only record of government service events. It links each
validated event to the previous record with a SHA-256 digest and stores the chain
in SQLite.

## Features

- Atomic sequence assignment with SQLite `BEGIN IMMEDIATE` transactions.
- Canonical JSON payloads, bounded to 1 MiB, and timezone-aware ISO-8601 timestamps.
- Database triggers reject ordinary updates and deletes; `verify` recomputes every
  digest and detects sequence gaps or out-of-band changes.
- Ordered, paginated reads and a JSON command-line interface.

## Install

Python 3.11 or newer is required.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e '.[dev]'
```

## CLI

```powershell
eco-government-event-ledger init data\events.sqlite
'{"status":"received","department":"transport"}' |
  Set-Content -Encoding utf8 -NoNewline data\event.json
eco-government-event-ledger append data\events.sqlite `
  --event-type application.received --resource-id permit-104 `
  --payload-file data\event.json
eco-government-event-ledger list data\events.sqlite --after 0 --limit 100
eco-government-event-ledger verify data\events.sqlite
```

The same commands are available with `python -m eco_government_event_ledger`.
For small payloads, `--payload` accepts inline JSON instead. The CLI emits JSON;
verification returns a non-zero exit status if the chain fails.

## Python API

```python
from eco_government_event_ledger import GovernmentEventLedger

ledger = GovernmentEventLedger("data/events.sqlite")
event = ledger.append(
    "application.received",
    "permit-104",
    {"department": "transport", "status": "received"},
)
assert ledger.verify()
print(event.sequence, event.digest)
```

## Development

```powershell
python -m unittest discover -s tests -v
ruff check .
python -m compileall -q src tests
python -m pip wheel --no-deps --no-build-isolation . -w dist
```

See [architecture](docs/architecture.md) for storage and integrity details.
The [project site](https://simoouahbighalinoa.github.io/eco-government-event-ledger/)
is published from `main` / `docs`.

## Boundaries

This local ledger does not provide identity and access management, digital signatures,
replication, backups, or legal evidentiary guarantees. Protect the database and back it
up using operational controls appropriate to the data.
