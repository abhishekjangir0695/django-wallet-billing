"""
Session state machine + per-minute billing.

Locking order (always the same, to avoid deadlocks):  session row  ->  wallet row.
Every public function runs inside transaction.atomic().
"""
from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from accounts.models import User
from wallet import services as wallet_services

from .exceptions import ActiveSessionExists, InsufficientBalance, InvalidTransition
from .models import Session

S = Session.Status

# The state machine: current status -> statuses it may move to.
TRANSITIONS = {
    S.UNASSIGNED: {S.ASSIGNED, S.CANCELLED},
    S.ASSIGNED: {S.ACCEPTED, S.CANCELLED},
    S.ACCEPTED: {S.IN_PROGRESS, S.CANCELLED},
    S.IN_PROGRESS: {S.COMPLETED},
    S.COMPLETED: set(),
    S.CANCELLED: set(),
}


def now():
    """Single source of 'current time' so tests can control the clock."""
    return timezone.now()


# --------------------------------------------------------------------------- helpers
def _get_locked(session_id, actor=None) -> Session:
    """Row-lock the session. Non-participants get 404 (we don't leak that it exists)."""
    try:
        session = Session.objects.select_for_update().get(pk=session_id)
    except Session.DoesNotExist:
        raise NotFound("Session not found.")
    if actor is not None and actor.pk not in (session.user_id, session.provider_id):
        raise NotFound("Session not found.")
    return session


def _ensure_can_move_to(session: Session, target, action: str):
    if target not in TRANSITIONS[session.status]:
        allowed = sorted(TRANSITIONS[session.status])
        hint = f" Allowed next states: {', '.join(allowed)}." if allowed else " This session is final."
        raise InvalidTransition(f"Cannot {action}: session is '{session.status}'.{hint}")


def _billable_minutes(session: Session, at) -> int:
    """
    Minutes that must be paid for by time `at`. A minute is charged as soon as it
    starts (prepaid), and the first minute is charged at start:
        0s..60s -> 1,  60s+ -> 2,  120s+ -> 3 ...  (i.e. ceil(elapsed/60), minimum 1)
    """
    elapsed = (at - session.started_at).total_seconds()
    return max(1, ceil(elapsed / 60))


def _finish(session: Session, *, ended_by, reason="", at):
    """Move an in-progress session to completed and persist the paid talk time."""
    elapsed = int((at - session.started_at).total_seconds())
    session.talk_seconds = max(0, min(elapsed, session.billed_minutes * 60))
    session.status = S.COMPLETED
    session.ended_by = ended_by
    session.end_reason = reason
    # For a system stop the paid time ended when the money ran out, not when we noticed.
    session.ended_at = (
        session.started_at + timedelta(seconds=session.talk_seconds)
        if ended_by == Session.EndedBy.SYSTEM
        else at
    )
    session.save()


def _bill_locked(session: Session, at) -> bool:
    """
    Idempotent billing. `session` must be locked and in_progress.
    Charges every minute in (billed_minutes, due] that is not charged yet.
    Returns True if the session was ended because the wallet could not pay.
    """
    due = _billable_minutes(session, at)
    if session.billed_minutes >= due:
        return False  # nothing new to charge -> calling again is a no-op

    wallet = wallet_services.lock_wallet(session.user)
    while session.billed_minutes < due:
        minute = session.billed_minutes + 1
        if wallet.balance < session.rate_per_minute:
            _finish(
                session,
                ended_by=Session.EndedBy.SYSTEM,
                reason=Session.EndReason.INSUFFICIENT_BALANCE,
                at=at,
            )
            return True
        wallet_services.debit_for_session(wallet, session.rate_per_minute, session, minute)
        session.billed_minutes = minute
        session.total_charged += session.rate_per_minute
    session.save()
    return False


# --------------------------------------------------------------------------- transitions
@transaction.atomic
def create_session(user: User, provider_id=None) -> Session:
    if user.role != User.Role.USER:
        raise PermissionDenied("Only users (not providers) can create sessions.")
    session = Session.objects.create(user=user)
    if provider_id is not None:
        return assign_session(session.pk, user, provider_id)
    return session


@transaction.atomic
def assign_session(session_id, actor: User, provider_id) -> Session:
    session = _get_locked(session_id, actor)
    if actor.pk != session.user_id:
        raise PermissionDenied("Only the session owner can assign a provider.")
    _ensure_can_move_to(session, S.ASSIGNED, "assign provider")

    provider = User.objects.filter(pk=provider_id, role=User.Role.PROVIDER).first()
    if provider is None or not provider.rate_per_minute:
        raise ValidationError({"provider_id": "No such provider."})
    session.provider = provider
    session.status = S.ASSIGNED
    session.save()
    return session


@transaction.atomic
def accept_session(session_id, actor: User) -> Session:
    session = _get_locked(session_id, actor)
    if actor.pk != session.provider_id:
        raise PermissionDenied("Only the assigned provider can accept this session.")
    _ensure_can_move_to(session, S.ACCEPTED, "accept session")
    session.status = S.ACCEPTED
    session.save()
    return session


@transaction.atomic
def start_session(session_id, actor: User) -> Session:
    session = _get_locked(session_id, actor)
    if actor.pk != session.user_id:
        raise PermissionDenied("Only the user who booked the session can start it.")
    _ensure_can_move_to(session, S.IN_PROGRESS, "start session")

    rate = session.provider.rate_per_minute  # snapshot taken now, fixed for this session
    required = rate * settings.MIN_BALANCE_MINUTES_TO_START
    wallet = wallet_services.lock_wallet(session.user)
    if wallet.balance < required:
        raise InsufficientBalance(
            f"Insufficient balance: need at least {required} "
            f"({settings.MIN_BALANCE_MINUTES_TO_START} x {rate}/min), you have {wallet.balance}."
        )

    if Session.objects.filter(user=session.user, status=S.IN_PROGRESS).exists():
        raise ActiveSessionExists()

    session.rate_per_minute = rate
    session.started_at = now()
    session.status = S.IN_PROGRESS
    try:
        with transaction.atomic():  # savepoint so the IntegrityError is catchable
            session.save()
    except IntegrityError:  # lost a race against a concurrent start
        raise ActiveSessionExists()

    _bill_locked(session, session.started_at)  # charges minute 1
    return session


@transaction.atomic
def end_session(session_id, actor: User) -> Session:
    """User or provider ends the call. Bills the minutes consumed so far first."""
    session = _get_locked(session_id, actor)
    _ensure_can_move_to(session, S.COMPLETED, "end session")

    at = now()
    if _bill_locked(session, at):
        return session  # money ran out while settling -> already ended by system
    ended_by = Session.EndedBy.USER if actor.pk == session.user_id else Session.EndedBy.PROVIDER
    _finish(session, ended_by=ended_by, at=at)
    return session


@transaction.atomic
def cancel_session(session_id, actor: User) -> Session:
    session = _get_locked(session_id, actor)
    _ensure_can_move_to(session, S.CANCELLED, "cancel session")
    session.status = S.CANCELLED
    session.save()
    return session


# --------------------------------------------------------------------------- billing entry points
@transaction.atomic
def bill_session(session_id, actor: User) -> Session:
    """API-triggered billing for one active session (safe to call as often as you like)."""
    session = _get_locked(session_id, actor)
    if session.status != S.IN_PROGRESS:
        raise InvalidTransition(f"Cannot bill: session is '{session.status}', only 'in_progress' sessions are billed.")
    _bill_locked(session, now())
    return session


def bill_all_active_sessions() -> int:
    """For cron / the management command: bill every in-progress session. Returns how many were ended."""
    ended = 0
    for pk in Session.objects.filter(status=S.IN_PROGRESS).values_list("pk", flat=True):
        with transaction.atomic():
            session = Session.objects.select_for_update().get(pk=pk)
            if session.status == S.IN_PROGRESS and _bill_locked(session, now()):
                ended += 1
    return ended
