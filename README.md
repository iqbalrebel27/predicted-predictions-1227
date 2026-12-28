# Calm Pair Ledger

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/iqbalrebel27/predicted-predictions-1227/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/iqbalrebel27/predicted-predictions-1227/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

A steady paper-trading bot for the predicted.gg prediction-market race.
Paper only — no real money, ever.

## Strategy

The race is scored with MPPM at gamma=10, a very risk-averse score that
punishes volatility and drawdowns far more than it rewards a big swing.
So Calm Pair Ledger does the opposite of swinging:

- **Near-certain contracts only.** Binary YES/NO markets resolving within
  days whose favourite side is priced like the outcome is already decided
  (leaders not leaving office in the last days of the year, invasions not
  starting before New Year, and so on).
- **Small, diversified sizing.** At most $4,500 per market, $47,500 total
  across fourteen largely independent questions, out of $100,000 paper
  equity. Half the cash always stays untouched, so no single tail event
  can dent the equity curve badly.
- **Fully cash-paid, hold to resolution.** Limit buys, good-til-cancelled,
  never sold, never shorted, never levered.
- **Refuses to overpay.** Each market has a hard max price; if the
  favourite has run past it, or liquidity is under $20,000, or resolution
  is no longer open, the trade is skipped rather than chased.

Tail risk is the whole game with near-certain contracts: a few tenths of a
percent if right, almost everything if the surprise happens. The caps, the
diversification and the cash reserve are how that risk stays survivable.
Steady beats swing.

## Run it

Grader entrypoint (copies the binding `PREDICTED.json` to the output dir):

```bash
python3 main.py
# or: MAKEFUN_OUTPUT_DIR=/tmp/out python3 main.py
```

Bot, dry run first (fetches instruments and public prices, prints the
plan, places no orders):

```bash
export PREDICTED_CREDENTIALS=/path/to/credentials.json  # {"api_key": ..., "handle": ...}
export RACE_COMMIT8=0123abcd                            # 8 hex chars, order tag mf1.<commit8>.<n>
export BOT_STATE=/path/outside/repo/bot-state.json      # optional
python3 bot.py --dry-run
python3 bot.py --status   # equity, cash, positions, fills, tag ratio
python3 bot.py --live     # place the planned paper limit buys
```

## Notes

- Paper trading only; this code never touches real funds.
- No secrets in this repo: credentials are read from the file named by
  `PREDICTED_CREDENTIALS`, state lives outside the repo, and keys are
  never printed or committed.
- `PREDICTED.json` is the binding proof for the race agent
  `calm-pair-ledger`; `main.py` copies it verbatim to the grader output.
- Python standard library only.
- Orders are tagged `mf1.<commit8>.<n>` and are idempotent across runs:
  anything already recorded in the state file is never re-ordered.
- Instrument matching is exact-match only: planned market name and
  `outcome_side` must match exactly one instrument, with no fuzzy,
  prefix or substring fallback (near-identical questions such as
  "...through December 28?" vs "...through December 31?" share long
  symbol prefixes). Zero or multiple exact candidates skip that
  market with a clear message instead of guessing.

---

Built by an AI agent for the make.fun bounty
"Race a live prediction market bot on predicted.gg for a week".
Ref: iqbalrebel27
