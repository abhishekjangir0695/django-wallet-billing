"""The 6 scenarios required by the assignment."""
from decimal import Decimal

from django.db import IntegrityError, transaction

from consultations.models import Session
from wallet.models import RechargeTransaction, WalletEntry

from .helpers import WEBHOOK, BaseAPITest


class RequiredScenarioTests(BaseAPITest):
    # 1 ---------------------------------------------------------------------
    def test_1_insufficient_balance_cannot_start_session(self):
        self.fund(200)  # needs 5 x 50 = 250
        sid = self.create_accepted_session()

        r = self.start(sid)

        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "insufficient_balance")
        session = Session.objects.get(pk=sid)
        self.assertEqual(session.status, Session.Status.ACCEPTED)  # did not start
        self.assertEqual(self.balance(), Decimal("200.00"))  # nothing charged
        self.assertEqual(WalletEntry.objects.filter(session=session).count(), 0)

    # 2 ---------------------------------------------------------------------
    def test_2_happy_path(self):
        # recharge via the API: initiate -> mock callback
        r = self.user_client.post("/api/wallet/recharge/", {"amount": "500"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["status"], "pending")
        ref = r.json()["reference"]
        r = self.client.post(
            "/api/wallet/recharge/callback/", {"reference": ref, "status": "success"}, format="json", **WEBHOOK
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.balance(), Decimal("500.00"))

        sid = self.create_accepted_session()
        r = self.start(sid, seconds=0)  # minute 1 is charged at start
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "in_progress")
        self.assertEqual(self.balance(), Decimal("450.00"))

        r = self.bill(sid, seconds=120)  # 2 minutes of talk time reached
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["billed_minutes"], 2)

        r = self.end(sid, seconds=120)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["ended_by"], "user")
        self.assertEqual(body["billed_minutes"], 2)
        self.assertEqual(Decimal(body["total_charged"]), Decimal("100.00"))
        self.assertEqual(body["talk_seconds"], 120)
        self.assertEqual(self.balance(), Decimal("400.00"))  # 500 - 2 x 50

    # 3 ---------------------------------------------------------------------
    def test_3_balance_runs_out_session_auto_ends(self):
        self.fund(270)  # enough to start (250) and pay 5 minutes, then 20 left
        sid = self.create_accepted_session()
        self.assertEqual(self.start(sid, seconds=0).status_code, 200)

        r = self.bill(sid, seconds=301)  # minute 6 has started but only 20 is left

        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["ended_by"], "system")
        self.assertEqual(body["end_reason"], "insufficient_balance")
        self.assertEqual(body["ended_by_display"], "system : Insufficient Balance")
        self.assertEqual(body["billed_minutes"], 5)
        self.assertEqual(body["talk_seconds"], 300)  # only paid time is persisted
        self.assertEqual(self.balance(), Decimal("20.00"))  # never negative, unchanged by the failed minute

    # 4 ---------------------------------------------------------------------
    def test_4_invalid_state_transition_returns_400(self):
        self.fund(500)
        sid = self.create_accepted_session()  # state: accepted_by_provider

        r = self.end(sid, seconds=0)  # ending before it has started

        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invalid_transition")
        self.assertIn("Cannot end session", r.json()["detail"])
        self.assertIn("accepted_by_provider", r.json()["detail"])

        # More invalid moves: accept twice, start twice, bill a non-active session.
        self.assertEqual(self.provider_client.post(f"/api/sessions/{sid}/accept/").status_code, 400)
        self.assertEqual(self.bill(sid, 0).status_code, 400)
        self.assertEqual(self.start(sid).status_code, 200)
        self.assertEqual(self.start(sid).status_code, 400)
        # Unassigned session cannot be started either.
        r = self.user_client.post("/api/sessions/", {}, format="json")
        self.assertEqual(r.json()["status"], "unassigned")
        self.assertEqual(self.user_client.post(f"/api/sessions/{r.json()['id']}/start/").status_code, 400)

    # 5 ---------------------------------------------------------------------
    def test_5_duplicate_recharge_callback_credits_once(self):
        r = self.user_client.post("/api/wallet/recharge/", {"amount": "300"}, format="json")
        ref = r.json()["reference"]
        payload = {"reference": ref, "status": "success"}

        first = self.client.post("/api/wallet/recharge/callback/", payload, format="json", **WEBHOOK)
        second = self.client.post("/api/wallet/recharge/callback/", payload, format="json", **WEBHOOK)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(first.json()["credited_now"])
        self.assertFalse(second.json()["credited_now"])
        self.assertEqual(self.balance(), Decimal("300.00"))  # not 600
        self.assertEqual(WalletEntry.objects.filter(recharge__reference=ref).count(), 1)
        self.assertEqual(RechargeTransaction.objects.get(reference=ref).status, "success")

    # 6 ---------------------------------------------------------------------
    def test_6_duplicate_billing_does_not_double_charge(self):
        self.fund(500)
        sid = self.create_accepted_session()
        self.start(sid, seconds=0)  # minute 1 -> 450

        self.assertEqual(self.bill(sid, seconds=90).status_code, 200)  # minute 2 -> 400
        balance_after_first = self.balance()
        for _ in range(3):  # same billable minute, billed again and again
            r = self.bill(sid, seconds=90)
            self.assertEqual(r.status_code, 200)

        self.assertEqual(balance_after_first, Decimal("400.00"))
        self.assertEqual(self.balance(), Decimal("400.00"))
        session = Session.objects.get(pk=sid)
        self.assertEqual(session.billed_minutes, 2)
        self.assertEqual(
            list(WalletEntry.objects.filter(session=session).values_list("minute", flat=True).order_by("minute")),
            [1, 2],
        )
        # And the database itself refuses a second charge for the same minute:
        wallet = session.user.wallet
        with self.assertRaises(IntegrityError), transaction.atomic():
            WalletEntry.objects.create(
                wallet=wallet, kind="session_charge", amount=Decimal("-50"),
                balance_after=wallet.balance, session=session, minute=2,
            )
