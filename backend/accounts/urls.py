from django.urls import path
from .views import (
    ChangePasswordView,
    ForgotPasswordView,
    PublicRegisterView,
    ResendVerificationView,
    ResetPasswordView,
    UserProfileView,
    VerifyEmailView,
)

app_name = "accounts"

urlpatterns = [
    path("me/", UserProfileView.as_view(), name="user_profile"),
    path("change-password/", ChangePasswordView.as_view(), name="change_password"),
    path("register/", PublicRegisterView.as_view(), name="register"),
    path("verify-email/", VerifyEmailView.as_view(), name="verify_email"),
    path("resend-verification/", ResendVerificationView.as_view(), name="resend_verification"),
    path("forgot-password/", ForgotPasswordView.as_view(), name="forgot_password"),
    path("reset-password/", ResetPasswordView.as_view(), name="reset_password"),
]
