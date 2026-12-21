import json
import secrets
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from devices.authentication import DeviceHMACSigner
from tests.helpers import generate_device_hmac_headers


class AuthenticatedDeviceClient(APIClient):
    """
    Composite test client combining SimpleJWT Bearer authentication
    and dynamic HMAC-SHA256 request signing via DeviceHMACSigner.
    """

    def __init__(self, user=None, device=None, device_secret=None):
        super().__init__()
        self.user = None
        self.device = None
        self.device_secret = None
        self.access_token = None
        self.refresh_token = None
        self.auth_headers = {}

        if user:
            self.set_user(user)
        if device:
            self.set_device(device, device_secret=device_secret)

    def set_user(self, user):
        """Generates SimpleJWT tokens for the user and configures Authorization header."""
        self.user = user
        refresh = RefreshToken.for_user(user)
        self.refresh_token = str(refresh)
        self.access_token = str(refresh.access_token)
        self.auth_headers = {"HTTP_AUTHORIZATION": f"Bearer {self.access_token}"}
        self.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access_token}")

    def set_device(self, device, device_secret=None):
        """Sets the active device and optional secret override for HMAC signing."""
        self.device = device
        self.device_secret = device_secret

    def build_hmac_headers(
        self,
        method: str,
        path: str,
        body=None,
        query_params=None,
        key_override=None,
        timestamp_override=None,
        nonce_override=None,
    ):
        """Generates valid or overridden device HMAC-SHA256 headers for APIClient."""
        if not self.device:
            return {}

        secret = key_override if key_override is not None else self.device_secret
        return generate_device_hmac_headers(
            device=self.device,
            method=method,
            path=path,
            body=body,
            query_params=query_params,
            key_override=secret,
            timestamp_override=timestamp_override,
            nonce_override=nonce_override,
            format_for_test_client=True,
        )

    def signed_post(
        self,
        path: str,
        data=None,
        format="json",
        query_params=None,
        key_override=None,
        timestamp_override=None,
        nonce_override=None,
        extra_headers=None,
        **extra,
    ):
        hmac_headers = self.build_hmac_headers(
            method="POST",
            path=path,
            body=data,
            query_params=query_params,
            key_override=key_override,
            timestamp_override=timestamp_override,
            nonce_override=nonce_override,
        )
        combined_headers = {**self.auth_headers, **hmac_headers}
        if extra_headers:
            combined_headers.update(extra_headers)
        return self.post(path, data=data, format=format, **combined_headers, **extra)

    def signed_get(
        self,
        path: str,
        data=None,
        key_override=None,
        timestamp_override=None,
        nonce_override=None,
        extra_headers=None,
        **extra,
    ):
        hmac_headers = self.build_hmac_headers(
            method="GET",
            path=path,
            query_params=data,
            key_override=key_override,
            timestamp_override=timestamp_override,
            nonce_override=nonce_override,
        )
        combined_headers = {**self.auth_headers, **hmac_headers}
        if extra_headers:
            combined_headers.update(extra_headers)
        return self.get(path, data=data, **combined_headers, **extra)

    def signed_patch(
        self,
        path: str,
        data=None,
        format="json",
        query_params=None,
        key_override=None,
        timestamp_override=None,
        nonce_override=None,
        extra_headers=None,
        **extra,
    ):
        hmac_headers = self.build_hmac_headers(
            method="PATCH",
            path=path,
            body=data,
            query_params=query_params,
            key_override=key_override,
            timestamp_override=timestamp_override,
            nonce_override=nonce_override,
        )
        combined_headers = {**self.auth_headers, **hmac_headers}
        if extra_headers:
            combined_headers.update(extra_headers)
        return self.patch(path, data=data, format=format, **combined_headers, **extra)

    def signed_delete(
        self,
        path: str,
        data=None,
        format="json",
        query_params=None,
        key_override=None,
        timestamp_override=None,
        nonce_override=None,
        extra_headers=None,
        **extra,
    ):
        hmac_headers = self.build_hmac_headers(
            method="DELETE",
            path=path,
            body=data,
            query_params=query_params,
            key_override=key_override,
            timestamp_override=timestamp_override,
            nonce_override=nonce_override,
        )
        combined_headers = {**self.auth_headers, **hmac_headers}
        if extra_headers:
            combined_headers.update(extra_headers)
        return self.delete(path, data=data, format=format, **combined_headers, **extra)

