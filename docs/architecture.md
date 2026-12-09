# Architecture

## Purpose and domain

The ledger records administrative lifecycle events associated with a government
service resource, such as an application, permit, or benefit case. The persisted
event sequence is the source of truth; current-state projections are outside this
package's scope.

## Write path

`GovernmentEventLedger.append` validates stable identifiers, requires an object
payload containing finite JSON values, enforces a 1 MiB payload ceiling, and
normalizes timezone-aware timestamps to UTC. Payloads are serialized canonically
(sorted keys, compact separators, UTF-8).

SQLite starts an immediate transaction before selecting the current tail. This
serializes sequence allocation across concurrent writers. Each row stores its
sequence, event metadata, canonical payload, prior digest, and its own SHA-256
digest. The digest covers every stored field and the prior digest, starting from
a fixed all-zero genesis digest.

## Integrity and reads

SQLite triggers reject normal updates and deletes. `verify()` checks contiguous
sequence numbers, previous-digest links, and recomputed digests from the beginning
of the chain. Paginated reads preserve ascending sequence order. Triggers are
defense-in-depth, not a security boundary: a database administrator can remove
them, so verification and protected backups are still required.

## Boundaries

The library is a local SQLite component; it does not authenticate actors, sign
events, replicate data, encrypt databases, or establish legal non-repudiation.
Applications handling sensitive records must add suitable authorization, data
minimization, retention, encryption, backup, and audit controls.
