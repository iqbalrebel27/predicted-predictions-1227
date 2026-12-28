#!/usr/bin/env python3
"""Calm Pair Ledger - grader entrypoint.

Copies the binding PREDICTED.json that sits next to this file to the
grader output directory ($MAKEFUN_OUTPUT_DIR, else /output) as
PREDICTED.json, then prints a short strategy summary.

Stdlib only. No network, no secrets, no trading happens here: the live
paper-trading logic lives in bot.py and is run separately by the
operator. This file only proves the binding travels with the repo.
"""

import os
import shutil
import sys


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "PREDICTED.json")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, "PREDICTED.json")
    shutil.copyfile(source, dest)

    print("Calm Pair Ledger - predicted-predictions-week-01")
    print(f"binding copied: {source} -> {dest}")
    print(
        "strategy: steady near-certain binary YES/NO contracts, small "
        "diversified sizing (<= $4,500/market, <= $50,000 of $100k "
        "equity), fully cash-paid positions, no selling or shorting. "
        "Scored by MPPM with gamma=10, which punishes volatility and "
        "drawdowns hard, so a calm ledger of high-probability holds "
        "beats a swing for a big payout. See bot.py for the full plan."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
