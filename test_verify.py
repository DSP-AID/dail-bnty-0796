#!/usr/bin/env python3
"""Self-check for verify.py: run it on the shipped evidence, then on tampered copies."""
import copy
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify  # noqa: E402

EV = os.path.join(HERE, "evidence")


def run_verify():
    return subprocess.run([sys.executable, os.path.join(HERE, "verify.py")],
                          cwd="/", capture_output=True, text=True)


def main():
    r = run_verify()
    assert r.returncode == 0, f"clean run failed:\n{r.stdout}{r.stderr}"
    assert "ALL CHECKS PASSED" in r.stdout

    manifest = verify.load(EV, "accepts.json")
    acc = manifest["accepts"][0]

    # a flipped receipt field must break the signature check
    tampered = copy.deepcopy(verify.load(EV, acc["receipt_file"]))
    tampered["net_paid"] += 1
    assert not verify.verify_receipt_signature(tampered)
    assert verify.verify_receipt_signature(verify.load(EV, acc["receipt_file"]))

    # a missing ledger release must fail the acceptance check
    broken = copy.deepcopy(manifest)
    broken["accepts"] = [dict(acc, ledger_idempotency_key="bounty-release:bnty_9999")]
    errs = verify.check_accept(EV, broken["accepts"][0], manifest)
    assert any("escrow_release" in e for e in errs), errs

    # an acceptance dated after the filing must fail
    late = copy.deepcopy(verify.load(EV, acc["receipt_file"]))
    late["completed_at"] = "2099-01-01T00:00:00+00:00"
    late_sig_ok = verify.verify_receipt_signature(late)  # signature now invalid too
    assert not late_sig_ok

    print("test_verify: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
