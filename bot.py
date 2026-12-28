#!/usr/bin/env python3
"""Calm Pair Ledger - a steady paper-trading bot for predicted.gg.

Why this shape? The bounty is scored with MPPM at gamma=10. That is a
very risk-averse score: it rewards a smooth, compounding equity curve
and punishes volatility and drawdowns far more than it rewards a big
swing. A lottery ticket that doubles or dies is exactly what gamma=10
hates. So this bot does the opposite of swinging:

* It buys only near-certain binary YES/NO prediction contracts whose
  resolution is close (days, not months) and whose outcome is, barring
  a genuine tail event, already decided - e.g. "no" on a leader
  leaving office within the last days of the year.
* Sizing is small and diversified: at most $4,500 per market and at
  most $50,000 in total out of $100,000 paper equity, spread over
  fourteen largely independent questions. No single surprise can dent
  the curve badly, and half the cash always stays untouched.
* Positions are bought with cash in full (limit buys, good-til-
  cancelled), never sold, never shorted, never levered. Each contract
  either resolves at $1 or it does not; holding to resolution keeps
  the equity path calm instead of realising intraday noise.
* A hard max_price per market refuses to overpay: if the favourite
  has already run past the cap, the trade is skipped, not chased.
  Liquidity and open-resolution checks do the same for thin or
  already-decided books.

Tail risk is real and is the whole game here: a near-certain contract
earns a few tenths of a percent if right and loses almost everything
if the tail event happens. Diversification, the per-market cap, the
50% cash reserve and avoiding disputed/ambiguous resolutions are how
that risk is kept survivable. Steady beats swing.

Modes:
  --dry-run (default)  fetch instruments + public prices, print the
                       plan, place NO orders.
  --live               place the planned limit buys that are not yet
                       in the state file (paper account only).
  --status             print account, positions, orders and the share
                       of orders carrying this race's tag.

Configuration is environment-only; no secret ever lives in this repo:
  PREDICTED_CREDENTIALS  path to a JSON file {"api_key": ..., "handle": ...}
  RACE_COMMIT8           8 hex chars; orders are tagged mf1.<commit8>.<n>
  BOT_STATE              state file path (default ./bot-state.json;
                         point it outside the repo in production)

Stdlib only.
"""

import argparse
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

PREDICTED_BASE = "https://predicted.gg"
GAMMA_BASE = "https://gamma-api.polymarket.com"
MIN_LIQUIDITY = 20_000

# Curated plan: (exact market name, outcome side, allocation USD, max price).
# Near-certain favourites resolving within days; <= $4,500 each,
# $47,500 total of $100,000 equity - the rest stays in cash.
PLAN = [
    ("Clarity Act (H.R.3633) signed into law in 2026?", "no", 4500, 0.998),
    ("Putin out as President of Russia by December 31, 2026?", "no", 4500, 0.998),
    ("Trump out as President before 2027?", "no", 4500, 0.999),
    ("Will 10 Fed rate cuts happen in 2026?", "no", 4500, 0.999),
    ("Strait of Hormuz traffic returns to normal by December 31?", "no", 3500, 0.998),
    ("Will China invade Taiwan by end of 2026?", "no", 3500, 0.998),
    ("Will the Iranian regime fall before 2027?", "no", 3500, 0.999),
    ("Will the U.S. invade Iran before 2027?", "no", 3000, 0.998),
    ("Russia x Ukraine ceasefire by December 31, 2026?", "no", 3000, 0.996),
    ("Will Nicolás Maduro be the leader of Venezuela end of 2026?", "yes", 3000, 0.998),
    ("Will Bitcoin dip to $35,000 by December 31, 2026?", "no", 2500, 0.993),
    ("Will Wuthering Heights be the top grossing movie of 2026?", "no", 3500, 0.999),
    ("Israel x Iran ceasefire continues through December 28?", "yes", 2000, 0.982),
    ("Israel x Iran ceasefire continues through December 31?", "yes", 2000, 0.95),
]


def load_credentials():
    """Return (api_key, handle) from $PREDICTED_CREDENTIALS, never printed."""
    path = os.environ.get("PREDICTED_CREDENTIALS")
    if not path:
        sys.exit("PREDICTED_CREDENTIALS env var (path to credentials JSON) is required")
    with open(path, encoding="utf-8") as fh:
        creds = json.load(fh)
    api_key = creds.get("api_key")
    if not api_key:
        sys.exit("credentials file has no api_key")
    return api_key, creds.get("handle", "")


def race_commit8(required=True):
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8}", commit8):
        if required:
            sys.exit("RACE_COMMIT8 env var must be exactly 8 hex characters")
        return ""
    return commit8


def state_path():
    return os.environ.get("BOT_STATE") or os.path.join(os.getcwd(), "bot-state.json")


def load_state():
    path = state_path()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    else:
        state = {}
    state.setdefault("next_n", 1)
    state.setdefault("orders", {})
    return state


def save_state(state):
    path = state_path()
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def http_json(method, url, api_key=None, payload=None):
    """One JSON HTTP call. On 429, stop everything and honour Retry-After."""
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry = exc.headers.get("Retry-After", "unknown")
            sys.exit(f"rate limited (429), Retry-After: {retry}s - stopping, no retries")
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: {detail}") from exc
    return json.loads(body) if body.strip() else {}


def as_list(payload, *keys):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            if isinstance(payload.get(key), list):
                return payload[key]
        for value in payload.values():
            if isinstance(value, list):
                return value
    return []


def fetch_instruments(api_key):
    url = f"{PREDICTED_BASE}/v1/instruments?" + urllib.parse.urlencode(
        {"asset_class": "prediction"}
    )
    return as_list(http_json("GET", url, api_key), "instruments", "data", "items")


def find_instrument(instruments, market_name, side):
    """Match a plan row to exactly one prediction instrument.

    Matching is exact only: the instrument's name (or question/title
    when no name field is present) must equal the planned market name
    character for character, and its outcome_side must equal the
    planned side. No fuzzy, prefix, substring or symbol-slug matching
    is ever used: similar questions (e.g. "...through December 28?"
    vs "...through December 31?") share long symbol prefixes, so any
    approximate match can silently trade the wrong contract.

    Raises ValueError unless exactly one exact candidate exists, so
    the caller skips that market instead of guessing.
    """
    candidates = []
    for inst in instruments:
        if str(inst.get("asset_class", "prediction")).lower() != "prediction":
            continue
        inst_name = inst.get("name") or inst.get("question") or inst.get("title") or ""
        inst_side = str(inst.get("outcome_side") or "").strip().lower()
        if str(inst_name).strip() == market_name and inst_side == side:
            candidates.append(inst)
    if len(candidates) != 1:
        symbols = ", ".join(str(c.get("symbol")) for c in candidates) or "none"
        raise ValueError(
            f"exact-match failed for {market_name!r} side={side}: "
            f"{len(candidates)} exact candidate(s) ({symbols}); "
            "market skipped, no approximate match attempted"
        )
    return candidates[0]


def gamma_market(market_name):
    """Exact-question Polymarket gamma market, or None.

    Exact only, for the same reason as find_instrument: a prefix or
    substring match can price one contract off a near-identical
    question with a different date. Zero or multiple exact matches
    return None, which fails the price check and skips the market.
    """
    url = f"{GAMMA_BASE}/public-search?" + urllib.parse.urlencode(
        {"q": market_name, "limit_per_type": 10}
    )
    payload = http_json("GET", url)
    markets = []
    for event in as_list(payload, "events", "data"):
        markets.extend(event.get("markets") or [])
    markets.extend(as_list(payload, "markets"))
    exact = [
        market
        for market in markets
        if str(market.get("question") or "").strip() == market_name
    ]
    return exact[0] if len(exact) == 1 else None


def favourite_price(market, side):
    """Price of the wanted outcome from a gamma market, or None."""
    if not market:
        return None
    try:
        outcomes = json.loads(market.get("outcomes") or "[]")
        prices = json.loads(market.get("outcomePrices") or "[]")
    except (TypeError, ValueError):
        return None
    for outcome, price in zip(outcomes, prices):
        if str(outcome).strip().lower() == side:
            try:
                return float(price)
            except (TypeError, ValueError):
                return None
    return None


def build_rows(api_key):
    """Resolve every plan row against live instruments and public prices."""
    instruments = fetch_instruments(api_key)
    rows = []
    for name, side, allocation, max_price in PLAN:
        match_error = None
        try:
            inst = find_instrument(instruments, name, side)
        except ValueError as exc:
            inst = None
            match_error = str(exc)
        market = gamma_market(name)
        price = favourite_price(market, side)
        liquidity = 0.0
        resolution_open = False
        if market:
            try:
                liquidity = float(market.get("liquidityNum") or market.get("liquidity") or 0)
            except (TypeError, ValueError):
                liquidity = 0.0
            resolution_open = not market.get("closed", False) and market.get("active", True)
        qty = math.floor(allocation / price) if price else 0
        checks = {
            "instrument": inst is not None,
            "price": price is not None,
            "max_price": price is not None and price <= max_price,
            "liquidity": liquidity >= MIN_LIQUIDITY,
            "resolution_open": bool(resolution_open),
            "qty": qty > 0,
        }
        rows.append(
            {
                "name": name,
                "side": side,
                "allocation": allocation,
                "max_price": max_price,
                "symbol": (inst or {}).get("symbol"),
                "instrument": inst,
                "match_error": match_error,
                "price": price,
                "liquidity": liquidity,
                "qty": qty,
                "checks": checks,
                "ok": all(checks.values()),
            }
        )
    return rows


def print_rows(rows):
    total = 0
    for row in rows:
        total += row["allocation"]
        price = f"{row['price']:.4f}" if row["price"] is not None else "  n/a "
        failed = ",".join(k for k, v in row["checks"].items() if not v) or "-"
        print(
            f"{'OK  ' if row['ok'] else 'SKIP'} {row['side']:>3} "
            f"${row['allocation']:>5} max {row['max_price']:.3f} px {price} "
            f"qty {row['qty']:>5} liq ${row['liquidity']:>10,.0f} "
            f"{row['symbol'] or '(no instrument)'}  failed: {failed}"
        )
        print(f"     {row['name']}")
        if row.get("match_error"):
            print(f"     {row['match_error']}")
    print(f"planned allocation ${total:,} of $100,000 equity; rest stays in cash")


def limit_price(row):
    """Market price rounded up to the instrument tick, capped at max_price."""
    inst = row["instrument"] or {}
    try:
        increment = float(inst.get("price_increment") or inst.get("tick_size") or 0.001)
    except (TypeError, ValueError):
        increment = 0.001
    if increment <= 0:
        increment = 0.001
    rounded = math.ceil(row["price"] / increment - 1e-9) * increment
    capped = min(row["max_price"], rounded)
    return f"{capped:.6f}".rstrip("0").rstrip(".") or "0"


def cmd_dry_run():
    api_key, handle = load_credentials()
    print(f"dry run for {handle or 'paper account'} - no orders will be placed")
    print_rows(build_rows(api_key))
    return 0


def cmd_live():
    api_key, handle = load_credentials()
    commit8 = race_commit8(required=True)
    state = load_state()
    rows = build_rows(api_key)
    print_rows(rows)
    print(f"live paper mode for {handle or 'paper account'}, tag mf1.{commit8}.<n>")
    for row in rows:
        if not row["ok"]:
            continue
        symbol = row["symbol"]
        existing = state["orders"].get(symbol)
        if existing:
            print(f"skip {symbol}: already in state ({existing.get('status')})")
            continue
        n = state["next_n"]
        client_order_id = f"mf1.{commit8}.{n}"
        payload = {
            "symbol": symbol,
            "asset_class": "prediction",
            "side": "buy",
            "qty": str(row["qty"]),
            "type": "limit",
            "limit_price": limit_price(row),
            "time_in_force": "gtc",
            "client_order_id": client_order_id,
        }
        result = http_json("POST", f"{PREDICTED_BASE}/v1/orders", api_key, payload)
        order = result.get("order", result) if isinstance(result, dict) else {}
        state["orders"][symbol] = {
            "client_order_id": client_order_id,
            "order_id": order.get("id") or order.get("order_id"),
            "status": order.get("status", "submitted"),
            "filled_qty": order.get("filled_qty", "0"),
            "qty": str(row["qty"]),
            "limit_price": payload["limit_price"],
            "market": row["name"],
            "side": row["side"],
        }
        state["next_n"] = n + 1
        save_state(state)
        print(
            f"ordered {symbol} qty {row['qty']} @ {payload['limit_price']} "
            f"tag {client_order_id} status {state['orders'][symbol]['status']}"
        )
    return 0


def cmd_status():
    api_key, _handle = load_credentials()
    commit8 = race_commit8(required=False)
    account = http_json("GET", f"{PREDICTED_BASE}/v1/account", api_key)
    positions = as_list(
        http_json("GET", f"{PREDICTED_BASE}/v1/positions", api_key),
        "positions", "data", "items",
    )
    orders = as_list(
        http_json("GET", f"{PREDICTED_BASE}/v1/orders", api_key),
        "orders", "data", "items",
    )
    acct = account.get("account", account) if isinstance(account, dict) else {}
    print(f"equity: {acct.get('equity', acct.get('equity_usd', 'n/a'))}")
    print(f"cash:   {acct.get('cash', acct.get('cash_usd', 'n/a'))}")
    print(f"positions: {len(positions)}")
    for pos in positions:
        print(
            f"  {pos.get('symbol')} qty {pos.get('qty', pos.get('quantity'))} "
            f"avg {pos.get('avg_price', pos.get('average_price', 'n/a'))}"
        )
    fills = 0
    tagged = 0
    prefix = f"mf1.{commit8}." if commit8 else "mf1."
    for order in orders:
        try:
            filled = float(order.get("filled_qty") or 0)
        except (TypeError, ValueError):
            filled = 0.0
        if filled > 0:
            fills += 1
        if str(order.get("client_order_id", "")).startswith(prefix):
            tagged += 1
    ratio = f"{tagged / len(orders):.1%}" if orders else "n/a"
    print(f"orders: {len(orders)}, with fills: {fills}, tagged {prefix}*: {tagged} ({ratio})")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="plan only, no orders (default)")
    mode.add_argument("--live", action="store_true", help="place planned paper limit buys")
    mode.add_argument("--status", action="store_true", help="account/positions/orders summary")
    args = parser.parse_args()
    try:
        if args.live:
            return cmd_live()
        if args.status:
            return cmd_status()
        return cmd_dry_run()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
