"""Command-line tools for the government event ledger."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from . import GovernmentEventLedger


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="create the SQLite ledger schema").add_argument("database")

    append = commands.add_parser("append", help="append one event")
    append.add_argument("database")
    append.add_argument("--event-type", required=True)
    append.add_argument("--resource-id", required=True)
    payload = append.add_mutually_exclusive_group(required=True)
    payload.add_argument("--payload", help="JSON object")
    payload.add_argument("--payload-file", help="path to a UTF-8 JSON object")
    append.add_argument("--occurred-at", help="ISO-8601 timestamp with timezone")

    listing = commands.add_parser("list", help="list events in sequence order")
    listing.add_argument("database")
    listing.add_argument("--after", type=int, default=0)
    listing.add_argument("--limit", type=int, default=100)

    verify = commands.add_parser("verify", help="verify the complete event hash chain")
    verify.add_argument("database")
    return parser


def main() -> None:
    arguments = _parser().parse_args()
    ledger = GovernmentEventLedger(arguments.database)
    if arguments.command == "init":
        print(json.dumps({"database": arguments.database, "initialized": True}))
    elif arguments.command == "append":
        try:
            encoded_payload = (
                Path(arguments.payload_file).read_text(encoding="utf-8-sig")
                if arguments.payload_file
                else arguments.payload
            )
            payload = json.loads(encoded_payload)
        except OSError as error:
            raise SystemExit(f"cannot read payload file: {error}") from error
        except json.JSONDecodeError as error:
            raise SystemExit(f"invalid JSON payload: {error}") from error
        event = ledger.append(
            arguments.event_type,
            arguments.resource_id,
            payload,
            occurred_at=arguments.occurred_at,
        )
        print(json.dumps(asdict(event), ensure_ascii=False))
    elif arguments.command == "list":
        print(
            json.dumps(
                [asdict(event) for event in ledger.events(arguments.after, arguments.limit)],
                ensure_ascii=False,
            )
        )
    else:
        valid = ledger.verify()
        print(json.dumps({"valid": valid}))
        if not valid:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
