from rest_framework import serializers

from .models import Session


class SessionSerializer(serializers.ModelSerializer):
    ended_by_display = serializers.CharField(read_only=True)

    class Meta:
        model = Session
        fields = [
            "id", "user", "provider", "status", "rate_per_minute",
            "started_at", "ended_at", "billed_minutes", "total_charged", "talk_seconds",
            "ended_by", "end_reason", "ended_by_display", "created_at",
        ]
        read_only_fields = fields


class CreateSessionSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(required=False)


class AssignSessionSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField()
