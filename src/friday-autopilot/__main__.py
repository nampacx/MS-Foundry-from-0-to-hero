"""Allow running the package as ``python -m friday_autopilot``."""

from .main import main

if __name__ == "__main__":
    raise SystemExit(main())
