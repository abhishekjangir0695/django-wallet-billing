"""Additional edge cases beyond the 6 required scenarios."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.core.management import call_command

from accounts.models import User
from consultations.models import Session
from wallet.models import Wallet, WalletEntry

from .helpers import WEBHOOK, BaseAPITest


class WalletTests(BaseAPITest):
    def test_wallet_created_automatically_and_viewable(self):
        r = self.user_client.get("/api/wallet/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Decimal(r.json()["balance"]), Decimal("0"))

    def test_db_refuses_negative_balance(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Wallet.objects.filter(user=self.user).update(balance=Decimal("-1"))

    def test_callback_requires_secret(self):
        ref = self.user_client.post("/api/wallet/recharge/", {"amount": "100"}, format="json").json()["reference"]
        r = self.client.post("/api/wallet/recharge/callback/", {"reference": ref, "status": "success"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.balance(), Decimal("0"))

    def test_failed_callback_does_not_credit_and_cannot_flip_to_success(self):
        ref = self.user_client.post("/api/wallet/recharge/", {"amount": "100"}, format="json").json()["reference"]
        r = self.client.post("/api/wallet/recharge/callback/", {"reference": ref, "status": "failed"}, format="json", **WEBHOOK)
        self.assertEqual(r.json()["status"], "failed")
        r = self.client.post("/api/wallet/recharge/callback/", {"reference": ref, "status": "success"}, format="json", **WEBHOOK)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.balance(), Decimal("0"))

    def test_recharge_amount_must_be_positive(self):
        for bad in ["0", "-5", "abc"]:
            r = self.user_client.post("/api/wallet/recharge/", {"amount": bad}, format="json")
            self.assertEqual(r.status_code, 400)


class SessionRuleTests(BaseAPITest):
    def test_exactly_minimum_balance_can_start(self):
        self.fund(250)
        sid = self.create_accepted_session()
        self.assertEqual(self.start(sid).status_code, 200)
        self.assertEqual(self.balance(), Decimal("200.00"))

    def test_only_one_in_progress_session_per_user(self):
        self.fund(1000)
        s1 = self.create_accepted_session()
        s2 = self.create_accepted_session()
        self.assertEqual(self.start(s1).status_code, 200)
        r = self.start(s2)
        self.assertEqual(r.status_code, 400)
        self.assertIn("already have a session in progress", r.json()["detail"])
        self.assertEqual(Session.objects.get(pk=s2).status, Session.Status.ACCEPTED)

    def test_rate_is_fixed_once_session_starts(self):
        self.fund(1000)
        sid = self.create_accepted_session()
        self.start(sid)
        User.objects.filter(pk=self.provider.pk).update(rate_per_minute=Decimal("500"))  # provider raises price
        self.bill(sid, seconds=120)  # minutes 1 and 2
        session = Session.objects.get(pk=sid)
        self.assertEqual(session.rate_per_minute, Decimal("50.00"))
        self.assertEqual(session.total_charged, Decimal("100.00"))  # 2 minutes x 50, not 2 x 500

    def test_partial_minute_is_charged_as_full_minute(self):
        self.fund(500)
        sid = self.create_accepted_session()
        self.start(sid)
        r = self.end(sid, seconds=90)  # 1.5 minutes -> 2 billed minutes
        self.assertEqual(r.json()["billed_minutes"], 2)
        self.assertEqual(r.json()["talk_seconds"], 90)
        self.assertEqual(self.balance(), Decimal("400.00"))

    def test_provider_can_end_session(self):
        self.fund(500)
        sid = self.create_accepted_session()
        self.start(sid)
        r = self.end(sid, seconds=60, client=self.provider_client)
        self.assertEqual(r.json()["ended_by"], "provider")
        self.assertEqual(self.balance(), Decimal("450.00"))

    def test_exact_balance_lasts_exactly_that_many_minutes(self):
        self.fund(250)  # 5 minutes exactly
        sid = self.create_accepted_session()
        self.start(sid)
        r = self.bill(sid, seconds=300)  # still within minute 5 -> still running
        self.assertEqual(r.json()["status"], "in_progress")
        self.assertEqual(self.balance(), Decimal("0.00"))
        r = self.bill(sid, seconds=301)  # minute 6 -> cannot pay
        self.assertEqual(r.json()["ended_by_display"], "system : Insufficient Balance")
        self.assertEqual(self.balance(), Decimal("0.00"))

    def test_billing_catches_up_on_missed_minutes_in_one_call(self):
        self.fund(1000)
        sid = self.create_accepted_session()
        self.start(sid)
        r = self.bill(sid, seconds=600)  # nobody billed for 10 minutes
        self.assertEqual(r.json()["billed_minutes"], 10)
        self.assertEqual(self.balance(), Decimal("500.00"))

    def test_cancel_paths(self):
        sid = self.create_accepted_session()
        self.assertEqual(self.user_client.post(f"/api/sessions/{sid}/cancel/").status_code, 200)
        self.assertEqual(self.user_client.post(f"/api/sessions/{sid}/cancel/").status_code, 400)  # already final

    def test_management_command_bills_active_sessions(self):
        from unittest.mock import patch
        from datetime import timedelta
        self.fund(1000)
        sid = self.create_accepted_session()
        self.start(sid)
        with patch("consultations.services.now", return_value=self.t0 + timedelta(seconds=180)):
            call_command("bill_active_sessions")
            call_command("bill_active_sessions")  # idempotent
        self.assertEqual(Session.objects.get(pk=sid).billed_minutes, 3)
        self.assertEqual(self.balance(), Decimal("850.00"))


class PermissionTests(BaseAPITest):
    def test_provider_cannot_create_session(self):
        r = self.provider_client.post("/api/sessions/", {}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_user_cannot_accept_and_provider_cannot_start(self):
        self.fund(500)
        r = self.user_client.post("/api/sessions/", {"provider_id": self.provider.id}, format="json")
        sid = r.json()["id"]
        self.assertEqual(self.user_client.post(f"/api/sessions/{sid}/accept/").status_code, 403)
        self.provider_client.post(f"/api/sessions/{sid}/accept/")
        self.assertEqual(self.provider_client.post(f"/api/sessions/{sid}/start/").status_code, 403)

    def test_stranger_cannot_see_or_touch_session(self):
        _, stranger = self.make_user("mallory", User.Role.USER)
        sid = self.create_accepted_session()
        self.assertEqual(stranger.get(f"/api/sessions/{sid}/").status_code, 404)
        self.assertEqual(stranger.post(f"/api/sessions/{sid}/end/").status_code, 404)

    def test_assign_requires_real_provider(self):
        sid = self.user_client.post("/api/sessions/", {}, format="json").json()["id"]
        r = self.user_client.post(f"/api/sessions/{sid}/assign/", {"provider_id": self.user.id}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.user_client.post(f"/api/sessions/{sid}/assign/", {"provider_id": self.provider.id}, format="json")
        self.assertEqual(r.json()["status"], "assigned")

    def test_authentication_required(self):
        self.assertEqual(self.client.get("/api/wallet/").status_code, 401)


class AuthTests(BaseAPITest):
    def test_register_login_and_token_auth(self):
        r = self.client.post("/api/auth/register/", {"username": "carol", "password": "secret12"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["user"]["role"], "USER")
        r = self.client.post("/api/auth/login/", {"username": "carol", "password": "secret12"}, format="json")
        token = r.json()["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(self.client.get("/api/wallet/").status_code, 200)

    def test_provider_registration_needs_rate(self):
        r = self.client.post(
            "/api/auth/register/", {"username": "p2", "password": "secret12", "role": "PROVIDER"}, format="json"
        )
        self.assertEqual(r.status_code, 400)
