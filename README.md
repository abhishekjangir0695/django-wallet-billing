# Wallet-Based Per-Minute Session Billing

Django + Django REST Framework backend for paid 1:1 consultations: prepaid wallet, mock recharge,
session state machine, idempotent per-minute billing, and auto-end when the wallet runs out.

explain every part (see `docs/IMPLEMENTATION_NOTES.md`).

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate       # Linux: .venv/bin/activate  
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

PostgreSQL (optional; SQLite is the default):

```bash
pip install -r requirements-postgres.txt
export POSTGRES_DB=wallet POSTGRES_USER=postgres POSTGRES_PASSWORD=secret POSTGRES_HOST=localhost
python manage.py migrate
```

## Run the tests

```bash
python manage.py test            # 27 tests
python manage.py test tests.test_required_scenarios -v 2   # the 6 required scenarios
```

| # | Required scenario | Test |
|---|---|---|
| 1 | Insufficient balance can't start | `test_1_insufficient_balance_cannot_start_session` |
| 2 | Happy path (recharge -> ... -> 2 min billed -> end) | `test_2_happy_path` |
| 3 | Balance runs out -> auto end | `test_3_balance_runs_out_session_auto_ends` |
| 4 | Invalid transition -> 400 | `test_4_invalid_state_transition_returns_400` |
| 5 | Duplicate recharge callback | `test_5_duplicate_recharge_callback_credits_once` |
| 6 | Duplicate billing | `test_6_duplicate_billing_does_not_double_charge` |

Tests control time by patching `consultations.services.now`, so they run instantly (no sleeping).

## Rules in one glance

- Rate per minute is set by the provider; copied to the session when it starts and then fixed.
- To start: balance >= **5 x rate**. Minute 1 is charged at start; each further minute is charged as it begins.
- A user can have only one `in_progress` session.
- Balance can never go negative; if the next minute cannot be paid the session is ended by the system.
- Diagrams: [`docs/DIAGRAMS.md`](docs/DIAGRAMS.md). Design decisions: [`docs/IMPLEMENTATION_NOTES.md`](docs/IMPLEMENTATION_NOTES.md).

## API (all JSON, header `Authorization: Token <token>`)

| Method & path | Who | Purpose |
|---|---|---|
| `POST /api/auth/register/` | anyone | `{username, password, role: USER|PROVIDER, rate_per_minute (providers)}` -> token |
| `POST /api/auth/login/` | anyone | -> token |
| `GET /api/wallet/` | any | balance + last 20 ledger entries |
| `POST /api/wallet/recharge/` | any | `{amount}` -> pending transaction with `reference` |
| `POST /api/wallet/recharge/callback/` | mock gateway (`X-Webhook-Secret`) | `{reference, status: success|failed}`; idempotent |
| `POST /api/sessions/` | USER | create (optional `{provider_id}` assigns immediately) |
| `GET /api/sessions/`, `GET /api/sessions/{id}/` | participants | list / detail |
| `POST /api/sessions/{id}/assign/` | session owner | `{provider_id}` |
| `POST /api/sessions/{id}/accept/` | assigned provider | accept |
| `POST /api/sessions/{id}/start/` | session owner | start (balance check, charges minute 1) |
| `POST /api/sessions/{id}/end/` | user or provider | bills consumed minutes, then completes |
| `POST /api/sessions/{id}/cancel/` | participants | before start only |
| `POST /api/sessions/{id}/bill/` | participants | trigger billing (idempotent) |

Periodic billing for all active sessions (cron, e.g. every minute): `python manage.py bill_active_sessions`

Errors: HTTP 400 with `{"detail": "...", "code": "invalid_transition" | "insufficient_balance" | "active_session_exists"}`.

## Quick manual walkthrough (curl)

```bash
H='Content-Type: application/json'
# users
U=$(curl -s localhost:8000/api/auth/register/ -H "$H" -d '{"username":"alice","password":"secret12"}')
P=$(curl -s localhost:8000/api/auth/register/ -H "$H" -d '{"username":"bob","password":"secret12","role":"PROVIDER","rate_per_minute":"50"}')
# (copy the tokens / provider id from the responses)
curl -s localhost:8000/api/wallet/recharge/ -H "$H" -H "Authorization: Token $UT" -d '{"amount":"500"}'
curl -s localhost:8000/api/wallet/recharge/callback/ -H "$H" -H "X-Webhook-Secret: dev-webhook-secret" \
     -d '{"reference":"rch_...","status":"success"}'
curl -s localhost:8000/api/sessions/ -H "$H" -H "Authorization: Token $UT" -d '{"provider_id":2}'
curl -s -X POST localhost:8000/api/sessions/1/accept/ -H "Authorization: Token $PT"
curl -s -X POST localhost:8000/api/sessions/1/start/  -H "Authorization: Token $UT"
curl -s -X POST localhost:8000/api/sessions/1/bill/   -H "Authorization: Token $UT"
curl -s -X POST localhost:8000/api/sessions/1/end/    -H "Authorization: Token $UT"
```

## Project layout

```
config/          settings, urls, error handler
accounts/        custom User (role USER/PROVIDER), register/login
wallet/          Wallet, RechargeTransaction, WalletEntry (ledger), recharge + webhook
consultations/   Session model, state machine + billing (services.py), API, management command
tests/           required scenarios + extra edge cases
docs/            diagrams, implementation notes
```

Settings: `MOCK_WEBHOOK_SECRET` (env, default `dev-webhook-secret`), `MIN_BALANCE_MINUTES_TO_START = 5`.
