# Implementation notes (key decisions)

1. **Thin views, fat services.** Views only parse input and call `consultations/services.py` /
   `wallet/services.py`. All rules (state machine, billing, locking) live in one place and are easy to test.

2. **State machine = one dict.** `TRANSITIONS` maps each status to the statuses it may move to.
   Every action calls `_ensure_can_move_to()` first; a bad move raises `InvalidTransition` -> HTTP 400 with
   a message that says the current state and what is allowed. Extra `cancelled` state added for unassigned/assigned/accepted.

3. **Money correctness is enforced by the database, not only by Python.**
   - `CHECK (balance >= 0)` on `Wallet` -> balance can never be negative.
   - `OneToOne(WalletEntry.recharge)` -> one recharge can be credited at most once.
   - `UNIQUE (session, minute)` on `WalletEntry` -> one minute can be charged at most once.
   - Partial unique index `UNIQUE (user) WHERE status='in_progress'` -> one active session per user, even under races.

4. **Concurrency.** `transaction.atomic()` + `select_for_update()`, always in the order *session row -> wallet row*
   (no deadlocks). On SQLite `select_for_update` is a no-op but SQLite serialises writers; on PostgreSQL the row locks do the work.

5. **Idempotent recharge callback.** The transaction row is locked; only `pending -> success/failed` moves money.
   A repeated identical callback returns 200 with `credited_now: false`; a conflicting one (failed after success) returns 400.
   The webhook is protected by a shared secret header (`X-Webhook-Secret`).

6. **Billing model: prepaid per minute, charged when the minute starts.**
   `due_minutes = max(1, ceil(elapsed_seconds / 60))`; we charge minutes `billed_minutes+1 .. due_minutes`.
   - Minute 1 is charged when the session starts (that is why starting needs >= 5 x rate).
   - A started minute is paid in full (so ending at 90s = 2 minutes). Ending at exactly 180s = 3 minutes = 3 x rate.
   - Calling billing again for the same time is a no-op (`billed_minutes` already >= due) -> no double charge.
   - If billing was not run for a while, the next call catches up on all missed minutes.
   - Because minutes are charged *before* they are consumed, we never give free talk time and never need negative balance.

7. **Insufficient balance.** If the next minute cannot be paid the session is completed with
   `ended_by = system`, `end_reason = insufficient_balance` (shown as `system : Insufficient Balance`).
   `talk_seconds = min(elapsed, billed_minutes * 60)` and `ended_at` = the moment the paid time ran out.
   The unpaid minute is not charged and the wallet stays as it was.

8. **Rate snapshot.** The provider's `rate_per_minute` is copied to `Session.rate_per_minute` at start and never changes.

9. **Periodic billing.** `POST /api/sessions/{id}/bill/` (per session) and `python manage.py bill_active_sessions`
   (all active sessions, for cron/every minute). Both are synchronous and idempotent. No Celery, as allowed.

10. **Time is injectable.** `consultations.services.now()` is the only clock; tests patch it, so there are no `sleep()` calls.

11. **Ledger.** `WalletEntry` is an append-only history of every credit and debit with `balance_after`, so any balance can be audited.

## Known simplifications
- Provider earnings / payouts are not modelled (not requested).
- Token auth (DRF `authtoken`) instead of JWT.
- Billing is only as precise as how often it is triggered; the *amount* is always exact because it is computed from timestamps.
