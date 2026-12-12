"""Wallet business logic. All money movement goes through this module."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from .models import RechargeTransaction, Wallet, WalletEntry


class InsufficientFunds(Exception):
    """Raised if a debit would make the balance negative."""


class ConflictingCallback(APIException):
    status_code = 400
    default_code = "conflicting_callback"
    default_detail = "This transaction was already finalised with a different status."


def get_wallet(user) -> Wallet:
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


def lock_wallet(user) -> Wallet:
    """Fetch the user's wallet row with a row lock. Must be called inside transaction.atomic()."""
    get_wallet(user)  # make sure it exists
    return Wallet.objects.select_for_update().get(user=user)


def initiate_recharge(user, amount: Decimal) -> RechargeTransaction:
    return RechargeTransaction.objects.create(user=user, amount=amount)


@transaction.atomic
def process_recharge_callback(reference: str, outcome: str):
    """
    Mock payment-gateway webhook. Idempotent.

    Returns (transaction, credited) where `credited` is True only for the call
    that actually moved money.
    """
    try:
        txn = RechargeTransaction.objects.select_for_update().get(reference=reference)
    except RechargeTransaction.DoesNotExist:
        raise NotFound("Unknown recharge reference.")

    if txn.status == RechargeTransaction.Status.PENDING:
        txn.status = outcome
        txn.completed_at = timezone.now()
        txn.save(update_fields=["status", "completed_at"])
        if outcome == RechargeTransaction.Status.SUCCESS:
            wallet = lock_wallet(txn.user)
            wallet.balance += txn.amount
            wallet.save(update_fields=["balance", "updated_at"])
            WalletEntry.objects.create(
                wallet=wallet,
                kind=WalletEntry.Kind.RECHARGE,
                amount=txn.amount,
                balance_after=wallet.balance,
                recharge=txn,
            )
            return txn, True
        return txn, False

    # Already finalised: a repeat of the same outcome is a harmless no-op.
    if txn.status == outcome:
        return txn, False
    raise ConflictingCallback()


def debit_for_session(wallet: Wallet, amount: Decimal, session, minute: int) -> WalletEntry:
    """
    Charge one minute of a session. `wallet` must already be row-locked by the caller.
    Never lets the balance go below zero.
    """
    if wallet.balance < amount:
        raise InsufficientFunds()
    wallet.balance -= amount
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletEntry.objects.create(
        wallet=wallet,
        kind=WalletEntry.Kind.SESSION_CHARGE,
        amount=-amount,
        balance_after=wallet.balance,
        session=session,
        minute=minute,
    )
