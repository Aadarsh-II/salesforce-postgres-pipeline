"""
Salesforce REST API Client
Handles authentication:
- OAuth 2.0 Username-Password Flow (with Connected App)
- OAuth 2.0 JWT Bearer Flow (RFC 7523 - Certificate based server-to-server)
Executes SOQL queries with automatic pagination (nextRecordsUrl) and rate-limit recovery.
"""

import csv
import io
import logging
import os
import re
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

class ReplicationWindowError(SalesforceAPIError):
    pass


class DataSession(requests.Session):
    """Count data API attempts, including polling and cleanup, excluding login."""

    api_requests = 0

    def send(self, request, **kwargs):
        if urllib.parse.urlsplit(request.url).path.startswith("/services/data/"):
            self.api_requests += 1
        return super().send(request, **kwargs)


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
        if self.auth_method not in ("jwt", "password"):
            raise ValueError("AUTH_METHOD must be jwt or password")
        self.jwt_key_file = jwt_key_file
        self.jwt_key_pem = jwt_key_pem
        self.api_version = api_version
        self.use_mock = use_mock
        self.instance_url = instance_url.rstrip("/") if instance_url else None
        self.access_token: Optional[str] = None
        self.session = DataSession()
        self.source = "mock" if use_mock else None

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

        if self.use_mock:
            # Never send live credentials to the development service.
            payload = {"grant_type": "password", "client_id": "mock"}
        elif self.auth_method == "jwt":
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
            resp = self.session.post(auth_url, data=payload, headers={"Authorization": None},
                                     timeout=15, allow_redirects=False)
        except requests.RequestException as e:
            raise SalesforceAPIError(f"Connection failed while authenticating to {auth_url}: {e}")

        if resp.status_code != 200:
            raise SalesforceAPIError(
                f"Salesforce authentication failed: HTTP {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text
            )

        data = resp.json()
        if not self.use_mock:
            identity = urllib.parse.urlsplit(data.get("id", "")).path
            if re.fullmatch(r"/id/00D[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?/005[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?", identity):
                if self.source and self.source != identity:
                    raise SalesforceAPIError("Salesforce identity changed")
                self.source = identity
            elif self.source:
                raise SalesforceAPIError("Salesforce identity unavailable")
        self.access_token = data.get("access_token")
        if not self.access_token:
            raise SalesforceAPIError("Authentication returned no access token")
        if not self.use_mock or not self.instance_url:
            self.instance_url = data.get("instance_url")
            if not self.instance_url or (not self.use_mock and not self.instance_url.startswith("https://")):
                raise SalesforceAPIError("Authentication returned no valid Salesforce endpoint")

        self.session.headers.update({
            "Authorization": f"Bearer {self.access_token}",
        })
        logger.info(f"Authenticated successfully. Instance URL: {self.instance_url}")

    def _replication(self, method, path, **kwargs):
        url = f"{self.instance_url}/services/data/{self.api_version}/{path}"
        response = self.session.request(method, url, timeout=60, allow_redirects=False, **kwargs)
        if response.status_code != 200:
            try:
                error = response.json()[0]["errorCode"]
            except (ValueError, IndexError, KeyError, TypeError):
                error = None
            if error in ("EXCEEDED_ID_LIMIT", "INVALID_REPLICATION_DATE"):
                raise ReplicationWindowError(error)
            raise SalesforceAPIError("Salesforce replication request failed", response.status_code)
        return response.json()

    def changes(self, name, kind, start, end):
        params = {k: t.isoformat().replace("+00:00", "Z") for k, t in (("start", start), ("end", end))}
        return self._replication("GET", f"sobjects/{name}/{kind}/", params=params)

    def retrieve(self, name, fields, ids):
        return self._replication("POST", f"composite/sobjects/{name}",
                                 json={"fields": fields, "ids": ids})

    def account_count(self):
        url = f"{self.instance_url}/services/data/{self.api_version}/query"
        response = self.session.get(url, params={"q": "SELECT COUNT() FROM Account"}, timeout=30)
        response.raise_for_status()
        return response.json()["totalSize"]

    def query(self, soql: str) -> Generator[Dict[str, Any], None, None]:
        """
        Executes a SOQL query using REST API.
        Automatically manages pagination using `nextRecordsUrl` and yields each record.
        """
        for page in self.query_pages(soql):
            yield from page.get("records", [])

    def query_pages(self, soql: str) -> Generator[Dict[str, Any], None, None]:
        """Expose the REST envelope for consumers that must verify completeness."""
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
            yield data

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

    # ------------------------------------------------------------------
    # Salesforce Bulk API 2.0 (High-Volume Query Processing)
    # ------------------------------------------------------------------

    def create_bulk_query_job(self, soql: str) -> str:
        """
        Submits a query job using Salesforce Bulk API 2.0.
        Returns the created Bulk Job ID.
        """
        if not self.access_token:
            self.authenticate()

        url = f"{self.instance_url}/services/data/{self.api_version}/jobs/query"
        payload = {
            "operation": "query",
            "query": soql,
            "contentType": "CSV",
            "columnDelimiter": "COMMA",
            "lineEnding": "LF"
        }

        logger.info(f"Submitting Bulk API 2.0 query job to {url}...")
        try:
            resp = self.session.post(url, json=payload, timeout=30)
        except requests.RequestException as e:
            raise SalesforceAPIError(f"Network error creating Bulk API 2.0 job: {e}")

        if resp.status_code not in (200, 201):
            raise SalesforceAPIError(
                f"Failed to create Bulk API 2.0 job: HTTP {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text
            )

        data = resp.json()
        job_id = data.get("id")
        logger.info(f"Bulk API 2.0 job created successfully. Job ID: {job_id}")
        return job_id

    def get_bulk_job_status(self, job_id: str) -> Dict[str, Any]:
        """Fetches status details of a Bulk API 2.0 job."""
        if not self.access_token:
            self.authenticate()

        url = f"{self.instance_url}/services/data/{self.api_version}/jobs/query/{job_id}"
        try:
            resp = self.session.get(url, timeout=30)
        except requests.RequestException as e:
            raise SalesforceAPIError(f"Network error checking Bulk API job status: {e}")

        if resp.status_code != 200:
            raise SalesforceAPIError(
                f"Failed to get Bulk API job status: HTTP {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text
            )

        return resp.json()

    def iter_bulk_results(self, job_id: str, max_records: int) -> Generator[Dict[str, Any], None, None]:
        """
        Downloads and parses the CSV result stream for a completed Bulk API 2.0 job.
        Handles multi-page pagination using the Sforce-Locator header.
        """
        if not self.access_token:
            self.authenticate()

        base_url = f"{self.instance_url}/services/data/{self.api_version}/jobs/query/{job_id}/results"
        locator = None
        seen = set()

        while True:
            params = {"maxRecords": max_records}
            if locator:
                params["locator"] = locator

            headers = {"Accept": "text/csv"}
            try:
                resp = self.session.get(base_url, params=params, headers=headers, timeout=60)
            except requests.RequestException as e:
                raise SalesforceAPIError(f"Network error downloading Bulk API results: {e}")

            if resp.status_code != 200:
                raise SalesforceAPIError(
                    f"Failed to download Bulk API results: HTTP {resp.status_code}",
                    status_code=resp.status_code,
                    response_body=resp.text
                )

            # Parse CSV content
            csv_text = resp.content.decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(csv_text), strict=True)
            rows = 0
            for row in reader:
                if None in row or None in row.values():
                    raise SalesforceAPIError("Incomplete Bulk CSV row")
                rows += 1
                cleaned_row = {}
                for k, v in row.items():
                    if k is None:
                        continue
                    # Normalize empty string and null representations to Python None
                    if v == "":
                        cleaned_row[k] = None
                    else:
                        cleaned_row[k] = v
                yield cleaned_row

            # Check for next page locator
            locator = resp.headers.get("Sforce-Locator")
            if not locator or locator in seen or rows != int(resp.headers.get("Sforce-NumberOfRecords", -1)):
                raise SalesforceAPIError("Incomplete Bulk page")
            if locator == "null":
                break
            seen.add(locator)

    def get_bulk_job_results(self, job_id: str, max_records: int = 50000):
        return list(self.iter_bulk_results(job_id, max_records))

    def delete_bulk_job(self, job_id: str, *, abort=False) -> None:
        """Deletes/aborts a Bulk API 2.0 job to free Salesforce server resources."""
        if not self.access_token:
            return

        url = f"{self.instance_url}/services/data/{self.api_version}/jobs/query/{job_id}"
        if abort:
            try:
                self.session.patch(url, json={"state": "Aborted"}, timeout=15).raise_for_status()
            except requests.RequestException:
                logger.warning("Could not confirm Bulk query cancellation")
        try:
            self.session.delete(url, timeout=15).raise_for_status()
        except Exception as e:
            logger.debug(f"Could not delete Bulk API job {job_id}: {e}")

    def iter_bulk_query(
        self,
        soql: str,
        poll_interval: float = 1.0,
        timeout: int = 300,
        page_size: int = 1000,
    ) -> Generator[Dict[str, Any], None, None]:
        """
        High-level orchestrator for Salesforce Bulk API 2.0:
        1. Submits query job
        2. Polls until JobComplete (or Failed/Aborted)
        3. Downloads and parses CSV results
        4. Cleans up job
        """
        job_id = self.create_bulk_query_job(soql)
        start_time = time.monotonic()
        state = None

        try:
            while True:
                status_info = self.get_bulk_job_status(job_id)
                state = status_info.get("state")
                logger.info(f"Bulk Job #{job_id} state: {state}")

                if state == "JobComplete":
                    break
                elif state in ("Failed", "Aborted"):
                    err_msg = status_info.get("errorMessage") or f"Bulk job failed with state: {state}"
                    raise SalesforceAPIError(err_msg, response_body=status_info)

                if time.monotonic() - start_time > timeout:
                    raise SalesforceAPIError(f"Bulk API query timed out after {timeout}s (Job ID: {job_id})")

                time.sleep(poll_interval)

            total = 0
            for row in self.iter_bulk_results(job_id, page_size):
                total += 1
                yield row
            if total != status_info.get("numberRecordsProcessed"):
                raise SalesforceAPIError("Incomplete Bulk job")
        finally:
            self.delete_bulk_job(job_id, abort=state not in ("JobComplete", "Failed", "Aborted"))

    def bulk_query_all(self, soql: str, poll_interval: float = 1.0, timeout: int = 300):
        return list(self.iter_bulk_query(soql, poll_interval, timeout))
