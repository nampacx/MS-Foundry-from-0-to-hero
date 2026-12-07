"""Entry point: starts the generic Microsoft 365 host (host_agent_server.py) with the invoice desk."""
from __future__ import annotations

import sys

from .agent import FridayInvoiceDesk
from .host_agent_server import create_and_run_host


def main() -> int:
    try:
        print("Starting the F.R.I.D.A.Y. invoice desk (autopilot)...")
        create_and_run_host(FridayInvoiceDesk)
    except Exception as ex:  # noqa: BLE001 - print the reason into the container log, then exit non-zero
        import traceback
        print(f"Failed to start server: {ex}")
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
