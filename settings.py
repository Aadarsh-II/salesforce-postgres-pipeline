"""Runtime defaults. Studio edits are local to its process."""

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from salesforce_client import SalesforceClient


def sync_mode(mode=None):
    value = mode if mode is not None else os.getenv("SYNC_MODE", "full")
    if value not in ("full", "incremental"):
        raise ValueError("SYNC_MODE must be full or incremental")
    return value


def database_url():
    return os.getenv(
        "DATABASE_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/salesforce_crm"
    )


class SalesforceConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    use_mock: bool = True
    use_bulk_api: bool = False
    instance_url: str = "http://127.0.0.1:8001"
    login_url: str = "https://login.salesforce.com"
    auth_method: Literal["password", "jwt"] = "password"
    client_id: str = ""
    username: str = ""
    client_secret: SecretStr = SecretStr("")
    password: SecretStr = SecretStr("")
    security_token: SecretStr = SecretStr("")
    api_version: str = Field(default="v59.0", pattern=r"^v[0-9]+\.[0-9]+$")

    @classmethod
    def from_env(cls):
        fields = (
            "instance_url",
            "login_url",
            "client_id",
            "client_secret",
            "username",
            "password",
            "security_token",
            "api_version",
        )
        names = {f: "SALESFORCE_" + f.upper() for f in fields}
        names.update(
            use_mock="USE_MOCK_SALESFORCE", use_bulk_api="USE_BULK_API", auth_method="AUTH_METHOD"
        )
        values = {field: os.environ[key] for field, key in names.items() if os.environ.get(key)}
        if "auth_method" in values:
            values["auth_method"] = values["auth_method"].lower()
        return cls.model_validate(values)

    def client(self):
        if not self.use_mock and not self.login_url.startswith("https://"):
            raise ValueError("Live Salesforce login requires HTTPS")
        return SalesforceClient(
            **self.model_dump(exclude={"use_bulk_api", "client_secret", "password", "security_token"}),
            client_secret=self.client_secret.get_secret_value(),
            password=self.password.get_secret_value(),
            security_token=self.security_token.get_secret_value(),
            jwt_key_file=os.getenv("SALESFORCE_JWT_KEY_FILE"),
            jwt_key_pem=os.getenv("SALESFORCE_JWT_KEY_PEM"),
        )
