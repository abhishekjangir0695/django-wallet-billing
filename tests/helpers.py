from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from accounts.models import User
from wallet import services as wallet_services
from wallet.models import RechargeTransaction

WEBHOOK = {"HTTP_X_WEBHOOK_SECRET": "dev-webhook-secret"}


@override_settings(MOCK_WEBHOOK_SECRET="dev-webhook-secret")
class BaseAPITest(APITestCase):
    RATE = Decimal("50.00")

    def setUp(self):
        self.t0 = timezone.now().replace(microsecond=0)
        self.user, self.user_client = self.make_user("alice", User.Role.USER)
        self.provider, self.provider_client = self.make_user("dr_bob", User.Role.PROVIDER, self.RATE)

    # -- factories -----------------------------------------------------------
    def make_user(self, username, role, rate=None):
        user = User.objects.create_user(username=username, password="pass1234", role=role, rate_per_minute=rate)
        client = APIClient()
        client.force_authenticate(user)
        return user, client

    def fund(self, amount, user=None):
        """Credit the wallet through the real recharge + callback flow."""
        txn = wallet_services.initiate_recharge(user or self.user, Decimal(str(amount)))
        wallet_services.process_recharge_callback(txn.reference, RechargeTransaction.Status.SUCCESS)

    def balance(self, user=None):
        return wallet_services.get_wallet(user or self.user).balance

    # -- clock control -------------------------------------------------------
    @contextmanager
    def at(self, seconds):
        """Run the block as if `seconds` had passed since t0."""
        with patch("consultations.services.now", return_value=self.t0 + timedelta(seconds=seconds)):
            yield

    # -- API shortcuts -------------------------------------------------------
    def create_accepted_session(self):
        r = self.user_client.post("/api/sessions/", {"provider_id": self.provider.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        sid = r.json()["id"]
        self.assertEqual(self.provider_client.post(f"/api/sessions/{sid}/accept/").status_code, 200)
        return sid

    def start(self, sid, seconds=0, client=None):
        with self.at(seconds):
            return (client or self.user_client).post(f"/api/sessions/{sid}/start/")

    def bill(self, sid, seconds, client=None):
        with self.at(seconds):
            return (client or self.user_client).post(f"/api/sessions/{sid}/bill/")

    def end(self, sid, seconds, client=None):
        with self.at(seconds):
            return (client or self.user_client).post(f"/api/sessions/{sid}/end/")
