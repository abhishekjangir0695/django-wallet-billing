import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class Wallet(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wallet")
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # Last line of defence: the DB itself refuses a negative balance.
            models.CheckConstraint(condition=Q(balance__gte=0), name="wallet_balance_non_negative"),
        ]

    def __str__(self):
        return f"Wallet({self.user_id}, {self.balance})"


def _new_reference():
    return f"rch_{uuid.uuid4().hex}"


class RechargeTransaction(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recharges")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=64, unique=True, default=_new_reference, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="recharge_amount_positive"),
        ]

    def __str__(self):
        return f"{self.reference} {self.status} {self.amount}"


class WalletEntry(models.Model):
    """Append-only ledger. Every balance change has exactly one row here."""

    class Kind(models.TextChoices):
        RECHARGE = "recharge", "Recharge credit"
        SESSION_CHARGE = "session_charge", "Session minute charge"

    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # Signed: +credit / -debit.
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)

    # OneToOne (nullable): a recharge can be credited at most once, enforced by the DB.
    recharge = models.OneToOneField(
        RechargeTransaction, null=True, blank=True, on_delete=models.PROTECT, related_name="entry"
    )
    session = models.ForeignKey(
        "consultations.Session", null=True, blank=True, on_delete=models.PROTECT, related_name="entries"
    )
    minute = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            # A given minute of a given session can be charged at most once, enforced by the DB.
            # (NULLs are distinct, so recharge rows with session=NULL are unaffected.)
            models.UniqueConstraint(fields=["session", "minute"], name="uniq_charge_per_session_minute"),
        ]
