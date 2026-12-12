from django.core.management.base import BaseCommand

from consultations.services import bill_all_active_sessions


class Command(BaseCommand):
    help = "Bill every in-progress session once (run from cron, e.g. every minute). Idempotent."

    def handle(self, *args, **options):
        ended = bill_all_active_sessions()
        self.stdout.write(self.style.SUCCESS(f"Billing done. Sessions ended for insufficient balance: {ended}"))
