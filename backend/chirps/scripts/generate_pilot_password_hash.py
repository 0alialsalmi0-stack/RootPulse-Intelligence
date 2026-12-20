#!/usr/bin/env python3
"""Generate a PBKDF2 password hash for ROOTPULSE_PILOT_PASSWORD_HASH."""
from getpass import getpass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot_auth import hash_password


def main() -> None:
    first = getpass("Pilot password (minimum 12 characters): ")
    second = getpass("Repeat pilot password: ")
    if first != second:
        raise SystemExit("Passwords do not match.")
    print("\nSet this value as ROOTPULSE_PILOT_PASSWORD_HASH in the hosting dashboard:")
    print(hash_password(first))


if __name__ == "__main__":
    main()
