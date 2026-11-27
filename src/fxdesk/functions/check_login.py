"""Step 2 check: log in to IG demo and list the accounts on the login.

Read-only. Run from the repo root:

    uv run python -m fxdesk.functions.check_login
"""

from fxdesk.functions.client import IGApiError, IGClient
from fxdesk.functions.config import Settings


def main() -> None:
    settings = Settings()
    if settings.ig_environment != "DEMO":
        raise SystemExit("Set IG_ENVIRONMENT=DEMO in .env for this check")

    client = IGClient(settings)
    try:
        client.login()
    except IGApiError as error:
        # invalid key or details here usually means a live key in a demo setup
        raise SystemExit(f"Login failed: {error.error_code}")

    print(f"Logged in to {settings.ig_environment} ({settings.ig_base_url})")
    print(f"Session account: {client.current_account_id}\n")

    for account in client.get_accounts():
        marker = "<- active" if account["accountId"] == client.current_account_id else ""
        print(f"{account['accountId']:<12} {account['accountType']:<10} {account['accountName']:<24} {account.get('currency', '')} {marker}")

    print("\nSet IG_ACCOUNT_ID_DEMO in ~/.env to the SPREADBET account id above.")


# only runs when executed directly, never on import
if __name__ == "__main__":
    main()