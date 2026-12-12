from decimal import Decimal

from rest_framework import serializers

from .models import RechargeTransaction, Wallet, WalletEntry


class WalletEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletEntry
        fields = ["id", "kind", "amount", "balance_after", "session", "minute", "created_at"]


class WalletSerializer(serializers.ModelSerializer):
    recent_entries = serializers.SerializerMethodField()

    class Meta:
        model = Wallet
        fields = ["balance", "recent_entries"]

    def get_recent_entries(self, wallet):
        return WalletEntrySerializer(wallet.entries.all()[:20], many=True).data


class RechargeCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("1"), max_value=Decimal("100000")
    )


class RechargeSerializer(serializers.ModelSerializer):
    class Meta:
        model = RechargeTransaction
        fields = ["reference", "amount", "status", "created_at", "completed_at"]


class RechargeCallbackSerializer(serializers.Serializer):
    reference = serializers.CharField()
    status = serializers.ChoiceField(
        choices=[RechargeTransaction.Status.SUCCESS, RechargeTransaction.Status.FAILED]
    )
