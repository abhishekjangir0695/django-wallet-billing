import hmac

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .serializers import (
    RechargeCallbackSerializer,
    RechargeCreateSerializer,
    RechargeSerializer,
    WalletSerializer,
)


class WalletView(APIView):
    def get(self, request):
        wallet = services.get_wallet(request.user)
        return Response(WalletSerializer(wallet).data)


class RechargeView(APIView):
    """POST: initiate a recharge (status=pending). The mock gateway will call the callback."""

    def post(self, request):
        serializer = RechargeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        txn = services.initiate_recharge(request.user, serializer.validated_data["amount"])
        return Response(RechargeSerializer(txn).data, status=status.HTTP_201_CREATED)


class RechargeCallbackView(APIView):
    """
    Mock payment-gateway webhook. Not user-authenticated (the gateway calls it),
    but protected by a shared secret header. Safe to call repeatedly.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        secret = request.headers.get("X-Webhook-Secret", "")
        if not hmac.compare_digest(secret, settings.MOCK_WEBHOOK_SECRET):
            raise PermissionDenied("Invalid webhook secret.")
        serializer = RechargeCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        txn, credited = services.process_recharge_callback(
            serializer.validated_data["reference"], serializer.validated_data["status"]
        )
        return Response({**RechargeSerializer(txn).data, "credited_now": credited})
