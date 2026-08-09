"""
Phase 0 smoke test: confirm the local DataHub quickstart is reachable and
report what's registered, before any Keel code depends on it.

Usage:
    python -m scripts.check_datahub_connectivity
"""
import sys

from app.datahub.client import get_sdk_client, ping


def main() -> int:
    print(f"Pinging DataHub GMS...")
    try:
        ping()
    except Exception as exc:
        print(f"FAILED: {exc}")
        print("Is `docker ps` showing datahub-datahub-gms-quickstart-1 as healthy?")
        return 1
    print("  OK.")

    client = get_sdk_client()
    urns = []
    for urn in client.search.get_urns():
        urns.append(urn)
        if len(urns) >= 5:
            break
    print(f"\nSample of registered entities (showing 5):")
    for u in urns:
        print(f"  {u}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
