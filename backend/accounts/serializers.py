from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.tokens import RefreshToken
from .models import User


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            "id",
            "uuid",
            "email",
            "display_name",
            "email_verified",
            "date_joined",
            "local_user_id",
        ]
        read_only_fields = [
            "id",
            "uuid",
            "email",
            "email_verified",
            "date_joined",
            "local_user_id",
        ]

    def validate_display_name(self, value):
        return value.strip()


class PublicRegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)
    display_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")

    def validate_email(self, value):
        normalized = User.objects.normalize_email(value).strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate_display_name(self, value):
        return (value or "").strip()


class EmailVerificationSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=16, max_length=256)


class ResendVerificationSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return User.objects.normalize_email(value).strip().lower()


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return User.objects.normalize_email(value).strip().lower()


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=16, max_length=256)
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_new_password(self, value):
        validate_password(value)
        return value


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value):
        validate_password(value, user=self.context["request"].user)
        return value


class VerifiedTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        if not getattr(self.user, "email_verified", True):
            raise AuthenticationFailed(
                detail="Please verify your email address before logging in.",
                code="email_not_verified",
            )
        return data


class VerifiedTokenRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        refresh = RefreshToken(attrs["refresh"])
        user_id = refresh.get("user_id")
        user = User.objects.filter(id=user_id).first()
        if user is None or not user.is_active:
            raise AuthenticationFailed(
                detail="No active account found for this token.",
                code="user_inactive",
            )
        if not getattr(user, "email_verified", True):
            raise AuthenticationFailed(
                detail="Please verify your email address before refreshing tokens.",
                code="email_not_verified",
            )
        return super().validate(attrs)
