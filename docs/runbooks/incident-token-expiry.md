# Runbook: OAuth Token Expiry & Revocation Handling

## Symptoms
- Scheduled publish variant fails with `error_code = AUTH_REVOKED` or HTTP `401`/`190` (Meta).
- `social_accounts.status` transitions to `expiring` or `revoked`.

## Immediate Mitigation
1. Halt further scheduled publish attempts for the affected `social_account_id` (do not burn retry budget).
2. Surface a clear **"Reconnect \<Platform\>"** banner in the web UI (`GET /v1/oauth/{platform}/start`).
3. Keep queued variants intact in `FAILED` / paused state with their `idempotency_key` preserved so the operator can retry once re-authenticated.

## Root Cause Checks
- **Meta (Instagram / Facebook Page):** Confirm background refresh daemon ran before the 60-day expiry window (`token_expires_at < now() + 7 days`).
- **LinkedIn:** Remember `refresh_token` is throttled and expires cleanly unless rotated on schedule; verify `client_secret` matches active developer portal secret.
- **YouTube / Google:** Check whether user password changed or Testing Mode refresh token expired after 7 days (Google unverified Testing Mode apps issue **7-day refresh tokens** until published/verified!).

## Prevention
- Run the daily token-refresh job at `02:00 UTC`.
- In Phase 1 Google Testing Mode, explicitly label YouTube connection age (`days_since_auth`) and prompt gentle 1-click re-consent at Day 6.
