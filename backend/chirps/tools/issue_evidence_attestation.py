"""Issue a signed irrigation-evidence attestation in a trusted admin environment.

The signing secret must be injected through ROOTPULSE_EVIDENCE_SIGNING_SECRET.
Never distribute the secret to Android clients or farmers.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from irrigation_advisory import create_evidence_attestation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload_json", help="Path to the exact advisory payload JSON.")
    parser.add_argument("--issuer-id", required=True, help="Approved agronomist/reviewer identifier.")
    parser.add_argument("--valid-days", type=int, default=30, choices=range(1, 366))
    args = parser.parse_args()

    secret = os.getenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        parser.error("ROOTPULSE_EVIDENCE_SIGNING_SECRET must contain at least 32 bytes.")

    approved_issuers = {
        item.strip()
        for item in os.getenv("ROOTPULSE_EVIDENCE_APPROVED_ISSUERS", "").split(",")
        if item.strip()
    }
    if args.issuer_id not in approved_issuers:
        parser.error("issuer-id must be listed in ROOTPULSE_EVIDENCE_APPROVED_ISSUERS.")

    payload_path = Path(args.payload_json)
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    attestation = create_evidence_attestation(
        payload=payload,
        issuer_id=args.issuer_id,
        issued_at_utc=now.isoformat(),
        expires_at_utc=(now + timedelta(days=args.valid_days)).isoformat(),
        secret=secret,
    )
    print(json.dumps(attestation, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
