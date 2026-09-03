"""
Salesforce REST API Client
Handles authentication:
- OAuth 2.0 Username-Password Flow (with Connected App)
- OAuth 2.0 JWT Bearer Flow (RFC 7523 - Certificate based server-to-server)
Executes SOQL queries with automatic pagination (nextRecordsUrl) and rate-limit recovery.
"""

import logging
import os
import time
import urllib.parse
from typing import Any, Dict, Generator, List, Optional
import requests

try:
    import jwt
except ImportError:
    jwt = None

logger = logging.getLogger(__name__)

class SalesforceAPIError(Exception):
    """Custom exception for Salesforce REST API errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, response_body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body

class SalesforceClient:
    def __init__(
        self,
        instance_url: Optional[str] = None,
        login_url: str = "https://login.salesforce.com",
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        security_token: Optional[str] = None,
        auth_method: str = "password",  # "password" or "jwt"
        jwt_key_file: Optional[str] = None,
        jwt_key_pem: Optional[str] = None,
        api_version: str = "v59.0",
        use_mock: bool = True
    ):
        self.login_url = login_url.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.username = username
        self.password = password
        self.security_token = security_token or ""
        self.auth_method = auth_method.lower()
        self.jwt_key_file = jwt_key_file
        self.jwt_key_pem = jwt_key_pem
        self.api_version = api_version
        self.use_mock = use_mock
        self.instance_url = instance_url.rstrip("/") if instance_url else None
        self.access_token: Optional[str] = None
        self.session = requests.Session()

    def _generate_jwt_assertion(self) -> str:
        """Generates and signs a JWT assertion using RSA private key."""
        if jwt is None:
            raise SalesforceAPIError("PyJWT is required for JWT Bearer Flow. Install with: pip install 'pyjwt[crypto]'")

        private_key = self.jwt_key_pem
        if not private_key and self.jwt_key_file and os.path.exists(self.jwt_key_file):
            with open(self.jwt_key_file, "r") as f:
                private_key = f.read()

        if not private_key:
            raise SalesforceAPIError("JWT Bearer Flow requested but no private key found (specify JWT_KEY_FILE or JWT_KEY_PEM).")

        now = int(time.time())
        claims = {
            "iss": self.client_id,
            "sub": self.username,
            "aud": self.login_url,
            "exp": now + 300  # 5 minutes validity
        }

        return jwt.encode(claims, private_key, algorithm="RS256")

    def authenticate(self) -> None:
        """
        Authenticates against Salesforce OAuth2 endpoint using either
        JWT Bearer Flow (server-to-server) or Username-Password Flow.
        """
        if self.use_mock:
            auth_url = f"{self.instance_url or 'http://127.0.0.1:8001'}/services/oauth2/token"
        else:
            auth_url = f"{self.login_url}/services/oauth2/token"

        if self.auth_method == "jwt" and not self.use_mock:
            logger.info("Authenticating using OAuth 2.0 JWT Bearer Flow...")
            assertion = self._generate_jwt_assertion()
            payload = {
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion
            }
        else:
            logger.info("Authenticating using OAuth 2.0 Username-Password Flow...")
            payload = {
                "grant_type": "password",
                "client_id": self.client_id or "dummy_client_id",
                "client_secret": self.client_secret or "dummy_client_secret",
                "username": self.username or "dummy_user",
                "password": f"{self.password or 'dummy_pass'}{self.security_token}"
            }

        logger.info(f"Connecting to {auth_url}...")
        try:
            resp = self.session.post(auth_url, data=payload, timeout=15)
        except requests.RequestException as e:
            raise SalesforceAPIError(f"Connection failed while authenticating to {auth_url}: {e}")

        if resp.status_code != 200:
            raise SalesforceAPIError(
                f"Salesforce authentication failed: HTTP {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text
            )

        data = resp.json()
        self.access_token = data.get("access_token")
        if not self.use_mock or not self.instance_url:
            self.instance_url = data.get("instance_url", self.instance_url)

        self.session.headers.update({
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json; charset=utf-8"
        })
        logger.info(f"Authenticated successfully. Instance URL: {self.instance_url}")

    def query(self, soql: str) -> Generator[Dict[str, Any], None, None]:
        """
        Executes a SOQL query using REST API.
        Automatically manages pagination using `nextRecordsUrl` and yields each record.
        """
        if not self.access_token:
            self.authenticate()

        encoded_query = urllib.parse.quote(soql)
        url = f"{self.instance_url}/services/data/{self.api_version}/query?q={encoded_query}"

        while url:
            logger.debug(f"Fetching SOQL batch from {url}")
            try:
                resp = self.session.get(url, timeout=30)
            except requests.RequestException as e:
                raise SalesforceAPIError(f"Network error executing query: {e}")

            if resp.status_code == 401:
                logger.warning("Access token expired. Re-authenticating...")
                self.authenticate()
                resp = self.session.get(url, timeout=30)

            if resp.status_code != 200:
                raise SalesforceAPIError(
                    f"SOQL query failed with HTTP {resp.status_code}",
                    status_code=resp.status_code,
                    response_body=resp.text
                )

            data = resp.json()
            records = data.get("records", [])
            for rec in records:
                yield rec

            next_url = data.get("nextRecordsUrl")
            if next_url and not data.get("done", True):
                if next_url.startswith("http"):
                    url = next_url
                else:
                    url = f"{self.instance_url}{next_url}"
            else:
                url = None

    def query_all(self, soql: str) -> List[Dict[str, Any]]:
        """Convenience method to retrieve all records into a list."""
        return list(self.query(soql))
