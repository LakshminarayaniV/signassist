import json
import logging
import os
import smtplib
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import quote

logger = logging.getLogger(__name__)

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .models import AccountActionToken, User
from .serializers import (
    ChangePasswordSerializer,
    EmailVerificationSerializer,
    ForgotPasswordSerializer,
    PublicRegisterSerializer,
    ResendVerificationSerializer,
    ResetPasswordSerializer,
    UserProfileSerializer,
    VerifiedTokenObtainPairSerializer,
    VerifiedTokenRefreshSerializer,
)


def _deliver_email(subject: str, message: str, recipient_email: str) -> None:
    """Send email via Brevo HTTPS API when BREVO_API_KEY is set, else Django SMTP."""
    brevo_key = (getattr(settings, "BREVO_API_KEY", "") or os.getenv("BREVO_API_KEY", "")).strip()
    sender_email = (getattr(settings, "DEFAULT_FROM_EMAIL", "") or getattr(settings, "EMAIL_HOST_USER", "")).strip()
    provider = "brevo_https" if brevo_key else "django_smtp"
    logger.info("Dispatching transactional email via provider=%s", provider)
    if brevo_key:
        if not sender_email:
            raise OSError("DEFAULT_FROM_EMAIL is not configured for Brevo.")
        payload = json.dumps({
            "sender": {"email": sender_email, "name": "SignAssist"},
            "to": [{"email": recipient_email}],
            "subject": subject,
            "textContent": message,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.brevo.com/v3/smtp/email",
            data=payload,
            method="POST",
            headers={
                "accept": "application/json",
                "content-type": "application/json",
                "api-key": brevo_key,
            },
        )
        timeout = int(getattr(settings, "EMAIL_TIMEOUT", 10))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status not in (200, 201, 202):
                    raise OSError(f"Brevo API returned HTTP {resp.status}")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            logger.warning("Brevo API error status=%s body=%s", exc.code, err_body)
            raise OSError(f"Brevo API HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            logger.warning("Brevo API connection error: %s", exc.reason)
            raise OSError(f"Brevo API connection error: {exc.reason}") from exc
        return

    send_mail(
        subject=subject,
        message=message,
        from_email=sender_email,
        recipient_list=[recipient_email],
        fail_silently=False,
    )


def _send_verification_email(user: User, raw_token: str) -> None:
    base_url = getattr(settings, "FRONTEND_BASE_URL", "http://127.0.0.1:5173").rstrip("/")
    verify_url = f"{base_url}/verify-email?token={quote(raw_token)}"
    _deliver_email(
        subject="Verify your SignAssist email address",
        message=(
            f"Welcome to SignAssist!\n\n"
            f"Please verify your email address by opening the link below:\n"
            f"{verify_url}\n\n"
            f"This link expires in 24 hours."
        ),
        recipient_email=user.email,
    )


def _send_password_reset_email(user: User, raw_token: str) -> None:
    base_url = getattr(settings, "FRONTEND_BASE_URL", "http://127.0.0.1:5173").rstrip("/")
    reset_url = f"{base_url}/reset-password?token={quote(raw_token)}"
    _deliver_email(
        subject="Reset your SignAssist password",
        message=(
            f"We received a request to reset your SignAssist password.\n\n"
            f"Open the link below to set a new password:\n"
            f"{reset_url}\n\n"
            f"This link expires in 1 hour. If you did not request this, you can ignore this email."
        ),
        recipient_email=user.email,
    )


class UserProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user


class VerifiedTokenObtainPairView(TokenObtainPairView):
    serializer_class = VerifiedTokenObtainPairSerializer


class VerifiedTokenRefreshView(TokenRefreshView):
    serializer_class = VerifiedTokenRefreshSerializer


class PublicRegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    def post(self, request):
        serializer = PublicRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            user = User.objects.create_user(
                email=data["email"],
                username=data["username"],
                password=data["password"],
                email_verified=False,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
            raw_token, _ = AccountActionToken.issue_token(
                user=user,
                purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
                ttl=timedelta(hours=24),
            )
        try:
            _send_verification_email(user, raw_token)
        except (smtplib.SMTPException, OSError) as exc:
            logger.warning(
                "Verification email delivery failed for user_id=%s: %s (%s)",
                user.id,
                exc.__class__.__name__,
                str(exc),
            )
            return Response(
                {
                    "detail": (
                        "Account created, but we could not send the verification email right now. "
                        "Please use Resend Verification shortly."
                    ),
                    "email": user.email,
                    "email_verified": False,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {
                "detail": "Registration successful. Please check your email to verify your account.",
                "email": user.email,
                "email_verified": False,
            },
            status=status.HTTP_201_CREATED,
        )


class VerifyEmailView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "verify_email"

    def post(self, request):
        serializer = EmailVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_token = serializer.validated_data["token"]

        with transaction.atomic():
            token_obj = AccountActionToken.consume_token(
                raw_token=raw_token,
                purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
            )
            if token_obj is None:
                return Response(
                    {"detail": "Invalid or expired verification token."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user = token_obj.user
            if not user.email_verified:
                user.email_verified = True
                user.save(update_fields=["email_verified"])

        return Response(
            {"detail": "Email verified successfully. You may now log in."},
            status=status.HTTP_200_OK,
        )


class ResendVerificationView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "resend_verification"

    def post(self, request):
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None and not user.email_verified:
            raw_token, _ = AccountActionToken.issue_token(
                user=user,
                purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
                ttl=timedelta(hours=24),
            )
            try:
                _send_verification_email(user, raw_token)
            except (smtplib.SMTPException, OSError) as exc:
                logger.warning(
                    "Resend verification email failed for user_id=%s: %s (%s)",
                    user.id,
                    exc.__class__.__name__,
                    str(exc),
                )
                return Response(
                    {"detail": "Unable to send verification email right now. Please try again shortly."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        return Response(
            {
                "detail": (
                    "If an unverified account exists for that email, "
                    "a new verification link has been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


class ForgotPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "forgot_password"

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None:
            raw_token, _ = AccountActionToken.issue_token(
                user=user,
                purpose=AccountActionToken.PURPOSE_RESET_PASSWORD,
                ttl=timedelta(hours=1),
            )
            _send_password_reset_email(user, raw_token)

        return Response(
            {
                "detail": (
                    "If an account exists for that email, "
                    "a password reset link has been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


class ResetPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reset_password"

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_token = serializer.validated_data["token"]
        new_password = serializer.validated_data["new_password"]

        with transaction.atomic():
            token_obj = AccountActionToken.consume_token(
                raw_token=raw_token,
                purpose=AccountActionToken.PURPOSE_RESET_PASSWORD,
            )
            if token_obj is None:
                return Response(
                    {"detail": "Invalid or expired password reset token."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user = token_obj.user
            user.set_password(new_password)
            user.save(update_fields=["password"])

            # Invalidate all existing refresh tokens for this user
            for outstanding in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=outstanding)

        return Response(
            {"detail": "Password has been reset successfully. Please log in with your new password."},
            status=status.HTTP_200_OK,
        )


class ChangePasswordView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        new_password = serializer.validated_data["new_password"]

        with transaction.atomic():
            user = request.user
            user.set_password(new_password)
            user.save(update_fields=["password"])

            # Invalidate all existing refresh tokens for this user
            for outstanding in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=outstanding)

        return Response(
            {"detail": "Password changed successfully. Please sign in again on other devices."},
            status=status.HTTP_200_OK,
        )
