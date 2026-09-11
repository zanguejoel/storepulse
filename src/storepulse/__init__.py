"""StorePulse: keep Shopify, Recharge and Klaviyo numbers in one place, and in agreement."""

__version__ = "0.1.0"


def main() -> None:
    from storepulse.cli import app

    app()
