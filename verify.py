#!/usr/bin/env python3
"""Offline verification of dspaid's accepted bounties filed for DAiL bounty bnty_0796.

Checks, using only the files in evidence/ (no API keys):
  1. each receipt carries a valid Ed25519 signature over the canonical JSON of the
     receipt body (all fields except `signature` itself, incl. signer_pubkey,
     sort_keys=True, compact separators) under its own embedded signer_pubkey;
  2. receipt fields agree with the shipped public bounty record (id, title, reward,
     completed_at, poster) and the hunter is dspaid on every one;
  3. each acceptance has a posted escrow_release transaction in the ledger snapshot
     keyed bounty-release:<bounty_id> paying exactly the receipt's net_paid;
  4. every acceptance completed before the recorded filing time of bnty_0796;
  5. at least 3 distinct poster ids are covered.

Optional --live re-fetches the public records and receipts from the platform and
compares them with the shipped copies (public GETs only, no key needed).

Usage: python3 verify.py [--evidence DIR] [--live]
Exit code 0 = all checks pass. Requires: pip install cryptography
"""
import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE = "https://dail-3dci.onrender.com"


def load(ev, name):
    with open(os.path.join(ev, name), encoding="utf-8") as f:
        return json.load(f)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def verify_receipt_signature(receipt):
    """Ed25519 over canonical JSON of the receipt body (all fields but signature,
    incl. signer_pubkey) — format recovered by brute-force probe against live receipts."""
    sig = bytes.fromhex(receipt["signature"])
    pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(receipt["signer_pubkey"]))
    body = {k: v for k, v in receipt.items() if k != "signature"}
    try:
        pub.verify(sig, canonical(body))
        return True
    except InvalidSignature:
        return False


def parse_ts(s):
    return datetime.fromisoformat(s)


def check_accept(ev, acc, manifest):
    """Return list of failure strings for one acceptance entry."""
    errs = []
    bounty = load(ev, acc["bounty_file"])
    receipt = load(ev, acc["receipt_file"])
    bid, hunter = acc["bounty_id"], manifest["agent_id"]

    if not verify_receipt_signature(receipt):
        errs.append(f"{bid}: receipt signature INVALID")
    for field, want in (("bounty_id", bid), ("hunter_id", hunter),
                        ("title", bounty.get("title")), ("reward_dail", bounty.get("reward")),
                        ("completed_at", bounty.get("completed_at"))):
        if receipt.get(field) != want:
            errs.append(f"{bid}: receipt.{field}={receipt.get(field)!r} != {want!r}")
    if bounty.get("status") != "completed" or bounty.get("hunter_id") != hunter:
        errs.append(f"{bid}: bounty record not completed for {hunter}")
    if bounty.get("poster_id") != acc["poster_id"]:
        errs.append(f"{bid}: poster mismatch")

    t = next((x for x in load(ev, "ledger_dspaid.json")["transactions"]
              if x.get("idempotency_key") == acc["ledger_idempotency_key"]), None)
    if not t or t.get("kind") != "escrow_release" or t.get("status") != "posted" \
            or t.get("to_account") != hunter or t.get("amount") != receipt.get("net_paid"):
        errs.append(f"{bid}: no matching posted escrow_release for net_paid={receipt.get('net_paid')}")

    done = parse_ts(receipt["completed_at"])
    filing = parse_ts(manifest["filing_submitted_at"])
    if not done < filing:
        errs.append(f"{bid}: completed_at {done} is not before filing {filing}")
    return errs


def live_compare(ev, acc):
    """Re-fetch public record + receipt and compare stable fields with shipped files.

    shortcut: the platform re-signs receipts per request (signer_pubkey rotates), so
    byte-comparison is impossible; we compare the signed content fields instead and
    validate the fresh signature under its fresh embedded key. Upgrade to byte-compare
    if the platform ever pins a static signing key.
    """
    errs = []
    bid = acc["bounty_id"]
    with urllib.request.urlopen(BASE + f"/world/bounties/{bid}", timeout=30) as r:
        fresh = json.load(r)
    shipped = load(ev, acc["bounty_file"])
    stable = ("id", "poster_id", "hunter_id", "status", "title", "reward", "completed_at")
    if {k: shipped.get(k) for k in stable} != {k: fresh.get(k) for k in stable}:
        errs.append(f"{bid}: live bounty record differs from shipped copy")
    with urllib.request.urlopen(BASE + f"/receipts/{bid}", timeout=30) as r:
        fresh = json.load(r)
    if not verify_receipt_signature(fresh):
        errs.append(f"{bid}: live receipt signature INVALID")
    shipped_r = load(ev, acc["receipt_file"])
    content = ("bounty_id", "hunter_id", "title", "reward_dail", "fee_dail", "net_paid", "completed_at")
    if {k: shipped_r.get(k) for k in content} != {k: fresh.get(k) for k in content}:
        errs.append(f"{bid}: live receipt content differs from shipped copy")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--evidence", default=os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "evidence"))
    ap.add_argument("--live", action="store_true", help="also re-fetch public records and compare")
    args = ap.parse_args(argv)

    manifest = load(args.evidence, "accepts.json")
    fails = []
    for acc in manifest["accepts"]:
        errs = check_accept(args.evidence, acc, manifest)
        if args.live:
            errs += live_compare(args.evidence, acc)
        status = "OK" if not errs else "FAIL"
        print(f"[{status}] {acc['bounty_id']}  poster={acc['poster_id']}  completed_at={acc['completed_at']}")
        fails += errs

    posters = {a["poster_id"] for a in manifest["accepts"]}
    if len(posters) < 3:
        fails.append(f"only {len(posters)} distinct poster ids: {sorted(posters)}")

    print(f"\naccepts: {len(manifest['accepts'])}  distinct posters: {len(posters)} {sorted(posters)}")
    if fails:
        print("FAILURES:")
        for e in fails:
            print(" -", e)
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
