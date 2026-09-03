"""
Salesforce REST API Client
Handles authentication (OAuth 2.0 Password / Connected App flow),
executing SOQL queries, handling pagination (nextRecordsUrl),
and extracting structured CRM records.
"""

import logging
import urllib.parse
from typing import Any, Dict, Generator, List, Optional
import requests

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
        api_version: str = "v59.0",
        use_mock: bool = True
    ):
        self.login_url = login_url.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.username = username
        self.password = password
        self.security_token = security_token or ""
        self.api_version = api_version
        self.use_mock = use_mock
        self.instance_url = instance_url.rstrip("/") if instance_url else None
        self.access_token: Optional[str] = None
        self.session = requests.Session()

    def authenticate(self) -> None:
        """
        Authenticates against Salesforce OAuth2 endpoint.
        Works for both real Salesforce Connected Apps and the local Mock server.
        """
        if self.use_mock:
            auth_url = f"{self.instance_url or 'http://127.0.0.1:8001'}/services/oauth2/token"
        else:
            auth_url = f"{self.login_url}/services/oauth2/token"

        payload = {
            "grant_type": "password",
            "client_id": self.client_id or "dummy_client_id",
            "client_secret": self.client_secret or "dummy_client_secret",
            "username": self.username or "dummy_user",
            "password": f"{self.password or 'dummy_pass'}{self.security_token}"
        }

        logger.info(f"Authenticating against {auth_url}...")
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
