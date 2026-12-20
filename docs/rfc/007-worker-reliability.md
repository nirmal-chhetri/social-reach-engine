# RFC-007 — Reliable scheduled publishing

This implements PRD-001 FR-6 and FR-7 for the personal production pilot.

## Delivery contract

The worker and Publish Now share a database claim. Recheck workspace, enablement,
schedule and state under a write lock. Only due scheduled, pending and ready rows
can advance. Explicit retry first validates a failed or user-confirmed unknown
outcome and assigns a fresh schedule and key. Calendar edits lock the same rows.

Commit ARMING_FINALIZE before a provider operation that can create a post,
including direct Facebook creation. Use its update timestamp to fence completion.
An abandoned claim becomes UNKNOWN_OUTCOME after 15 minutes and requires
verification on the platform. Never replay an ambiguous write automatically.
Poll pending media fairly and resume ready rows after a restart.

## Maintenance contract

Only confirmed credential rejection revokes an account. Transient provider failures
leave credentials intact and are reported to the scheduler. Refresh before dispatch.
Cleanup is opt-in and limited to old media with no post or cover references.
Delete the object and its subtitle idempotently before removing the database row.

GitHub manual dispatch uses the existing X-Cron-Secret header. Supabase Cron
issues a random single-use X-Worker-Ticket per request. Store only its SHA-256
digest, endpoint, issue time and consumption time in a private operations schema.
The API accepts it only for the exact POST path with default parameters within
two minutes. Atomically consume and commit it before starting work. A replay
is unauthorized even if the first worker crashes. The HTTP queue never receives
the long-lived application secret. Worker runs must
report missing configuration, missed calls, failed items and ambiguous outcomes.
Enable publishing only after reviewing overdue posts. Verify a single private
upload, scheduling, token rotation and metrics collection before the wider pilot.
