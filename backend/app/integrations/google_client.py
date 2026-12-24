"""Build authorized Google API clients from the encrypted credentials."""

from typing import Any

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.auth.google_oauth import GoogleOAuthService


def build_google_service(
    encrypted_credentials: str, oauth_service: GoogleOAuthService, api: str, version: str
) -> Any:
    creds_data = oauth_service.decrypt_credentials(encrypted_credentials)
    credentials = Credentials(
        token=creds_data.get("access_token"),
        refresh_token=creds_data.get("refresh_token"),
        token_uri=creds_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=creds_data.get("client_id"),
        client_secret=creds_data.get("client_secret"),
    )
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(GoogleAuthRequest())
    return build(api, version, credentials=credentials, cache_discovery=False)
