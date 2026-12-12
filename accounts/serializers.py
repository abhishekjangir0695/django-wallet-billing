from django.contrib.auth import authenticate
from rest_framework import serializers

from .models import User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "rate_per_minute"]


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=6)

    class Meta:
        model = User
        fields = ["username", "password", "role", "rate_per_minute"]

    def validate(self, attrs):
        role = attrs.get("role", User.Role.USER)
        rate = attrs.get("rate_per_minute")
        if role == User.Role.PROVIDER:
            if rate is None or rate <= 0:
                raise serializers.ValidationError(
                    {"rate_per_minute": "Providers must set a rate_per_minute greater than 0."}
                )
        else:
            attrs["rate_per_minute"] = None
        return attrs

    def create(self, validated_data):
        # The wallet is created by a post_save signal (see wallet/signals.py).
        return User.objects.create_user(**validated_data)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField()

    def validate(self, attrs):
        user = authenticate(username=attrs["username"], password=attrs["password"])
        if user is None:
            raise serializers.ValidationError("Invalid username or password.")
        attrs["user"] = user
        return attrs
