from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class Session(models.Model):
    class Status(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        ASSIGNED = "assigned", "Assigned"
        ACCEPTED = "accepted_by_provider", "Accepted by provider"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class EndedBy(models.TextChoices):
        USER = "user", "User"
        PROVIDER = "provider", "Provider"
        SYSTEM = "system", "System"

    class EndReason(models.TextChoices):
        INSUFFICIENT_BALANCE = "insufficient_balance", "Insufficient Balance"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sessions")
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="provider_sessions"
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.UNASSIGNED)

    # Snapshot of the provider's rate, taken when the session starts and never changed afterwards.
    rate_per_minute = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    # Billing state. Minutes 1..billed_minutes are already charged.
    billed_minutes = models.PositiveIntegerField(default=0)
    total_charged = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    # Actual talk time that was paid for, in seconds.
    talk_seconds = models.PositiveIntegerField(default=0)

    ended_by = models.CharField(max_length=10, choices=EndedBy.choices, blank=True)
    end_reason = models.CharField(max_length=30, choices=EndReason.choices, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # A user can have at most one in_progress session, enforced by the DB
            # (partial unique index) so even concurrent "start" requests cannot both win.
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="in_progress"),
                name="one_in_progress_session_per_user",
            ),
        ]

    def __str__(self):
        return f"Session#{self.pk} {self.status}"

    @property
    def ended_by_display(self):
        if not self.ended_by:
            return ""
        if self.end_reason:
            return f"{self.ended_by} : {self.get_end_reason_display()}"
        return self.ended_by
