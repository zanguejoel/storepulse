"""Settings come from environment variables (or a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# attribute name -> environment variable, used for friendly "missing setting" messages
ENV_NAMES = {
    "warehouse_path": "WAREHOUSE_PATH",
    "store_timezone": "STORE_TIMEZONE",
    "shopify_store": "SHOPIFY_STORE",
    "shopify_token": "SHOPIFY_ACCESS_TOKEN",
    "shopify_api_version": "SHOPIFY_API_VERSION",
    "recharge_token": "RECHARGE_API_TOKEN",
    "klaviyo_api_key": "KLAVIYO_API_KEY",
    "klaviyo_placed_order_metric": "KLAVIYO_PLACED_ORDER_METRIC",
    "google_sheet_id": "GOOGLE_SHEET_ID",
    "google_service_account_file": "GOOGLE_SERVICE_ACCOUNT_FILE",
}


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    warehouse_path: Path = Path("storepulse.duckdb")
    store_timezone: str = "America/Toronto"
    shopify_store: str | None = None
    shopify_token: str | None = None
    shopify_api_version: str = "2025-07"
    recharge_token: str | None = None
    klaviyo_api_key: str | None = None
    klaviyo_placed_order_metric: str = "Placed Order"
    google_sheet_id: str | None = None
    google_service_account_file: str | None = None

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()
        values = {attr: os.environ.get(env) for attr, env in ENV_NAMES.items()}
        values = {k: v for k, v in values.items() if v}
        if "warehouse_path" in values:
            values["warehouse_path"] = Path(values["warehouse_path"])
        return cls(**values)

    def require(self, *attrs: str) -> None:
        missing = [ENV_NAMES[a] for a in attrs if not getattr(self, a)]
        if missing:
            raise ConfigError(
                f"Missing setting(s): {', '.join(missing)}. Add them to your .env file. See .env.example for what each one is."
            )
