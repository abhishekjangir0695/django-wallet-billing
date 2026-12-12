# Diagrams

## Session state machine

```mermaid
stateDiagram-v2
    [*] --> unassigned: user creates session
    unassigned --> assigned: user assigns provider
    assigned --> accepted_by_provider: provider accepts
    accepted_by_provider --> in_progress: user starts\n(balance >= 5 x rate, no other active session)
    in_progress --> completed: user ends
    in_progress --> completed: provider ends
    in_progress --> completed: system ends\n(insufficient balance)
    unassigned --> cancelled
    assigned --> cancelled
    accepted_by_provider --> cancelled
    completed --> [*]
    cancelled --> [*]
```

Any move not drawn above returns **HTTP 400** (`code: invalid_transition`).

## ER diagram

```mermaid
erDiagram
    USER ||--|| WALLET : has
    USER ||--o{ RECHARGE_TRANSACTION : initiates
    USER ||--o{ SESSION : "books (user)"
    USER ||--o{ SESSION : "serves (provider)"
    WALLET ||--o{ WALLET_ENTRY : ledger
    RECHARGE_TRANSACTION ||--o| WALLET_ENTRY : "credited once"
    SESSION ||--o{ WALLET_ENTRY : "minute charges"

    USER {
        int id
        string role "USER | PROVIDER"
        decimal rate_per_minute "providers only"
    }
    WALLET {
        decimal balance "CHECK >= 0"
    }
    RECHARGE_TRANSACTION {
        string reference UK
        decimal amount
        string status "pending | success | failed"
    }
    WALLET_ENTRY {
        string kind "recharge | session_charge"
        decimal amount "signed"
        decimal balance_after
        int minute "UK with session"
    }
    SESSION {
        string status
        decimal rate_per_minute "snapshot at start"
        datetime started_at
        datetime ended_at
        int billed_minutes
        decimal total_charged
        int talk_seconds
        string ended_by "user | provider | system"
        string end_reason "insufficient_balance"
    }
```

## Billing timeline (rate = ₹50)

```
t=0s      start      -> minute 1 charged  (₹50)
t=1..60s             -> still minute 1, nothing new
t=61s     bill/end   -> minute 2 charged  (₹50)   ceil(61/60) = 2
t=120s    end        -> total 2 minutes = ₹100, talk_seconds = 120
```
