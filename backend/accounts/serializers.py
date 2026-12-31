import re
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
            "username",
            "email",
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

    def validate_username(self, value):
        cleaned = (value or "").strip()
        if len(cleaned) < 2 or len(cleaned) > 150:
            raise serializers.ValidationError(
                "Username must be between 2 and 150 characters."
            )
        user = self.instance
        qs = User.objects.filter(username__iexact=cleaned)
        if user is not None:
            qs = qs.exclude(pk=user.pk)
        if qs.exists():
            raise serializers.ValidationError("An account with this username already exists.")
        return cleaned


class PublicRegisterSerializer(serializers.Serializer):
    username = serializers.CharField(min_length=3, max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True, min_length=8)

    def validate_username(self, value):
        cleaned = (value or "").strip()
        if len(cleaned) < 2 or len(cleaned) > 150:
            raise serializers.ValidationError(
                "Username must be between 2 and 150 characters."
            )
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("An account with this username already exists.")
        return cleaned

    def validate_email(self, value):
        normalized = User.objects.normalize_email(value).strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs.get("password") != attrs.get("confirm_password"):
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        return attrs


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
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Allow login with either username or email (sent as email, username, or identifier)
        self.fields[self.username_field].required = False
        self.fields["username"] = serializers.CharField(required=False, write_only=True)
        self.fields["identifier"] = serializers.CharField(required=False, write_only=True)

    def validate(self, attrs):
        raw_identifier = (
            attrs.get(self.username_field)
            or attrs.get("identifier")
            or attrs.get("username")
            or ""
        ).strip()
        if not raw_identifier:
            raise AuthenticationFailed(
                detail="Username or email is required.",
                code="missing_identifier",
            )
        if "@" in raw_identifier:
            matched = User.objects.filter(email__iexact=raw_identifier).first()
            attrs[self.username_field] = matched.email if matched else raw_identifier.lower()
        else:
            matched = User.objects.filter(username__iexact=raw_identifier).first()
            attrs[self.username_field] = matched.email if matched else raw_identifier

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
