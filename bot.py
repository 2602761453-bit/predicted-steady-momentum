"""Quiet Stork Steady Momentum — predicted.gg US equities paper-trading bot.

Strategy (built for MPPM gamma=10, which punishes volatility/drawdown hard):
  * Universe: liquid broad/sector ETFs + mega-cap names (stock class only).
  * Signal: 20-day momentum from daily history, penalised by 20-day realised
    volatility. Only positive-momentum names are eligible.
  * Portfolio: top 6 names, inverse-volatility weights capped at 20% each,
    total exposure 70% of equity on Dec 28/29 and 50% on Dec 30 (final day).
    The rest stays in cash: under gamma=10 a steady small gain beats a
    leveraged swing, and cash cannot draw down.
  * Entries are staged in two tranches per name (also guarantees >= 10 fills
    across the window: 12 entry fills on day one alone, plus rebalances and
    the final flatten). Every order is capped at 24% of equity, inside the
    venue's 25% single-order size cap.
  * Risk controls, checked every poll during the session:
      - per-position stop: -2.0% from entry -> sell the whole position
      - portfolio day stop: -1.2% from day-start equity -> flatten, halt day
      - take-profit trim: +2.5% on a position -> sell half, lock some in
      - final day (Dec 30) 15:30 ET: flatten everything, end in cash
      - no leverage, no shorting, no overnight gap beyond the two nights
        Dec 28->29 and Dec 29->30 at reduced exposure
  * Every order carries client_order_id "mf1.<commit8>.<n>" where commit8 is
    the first 8 chars of the submitted commit sha (env COMMIT8, set before
    the race) and n is a persisted counter. The bind order (mf1:<nonce>) is
    placed separately by the bind step, see BIND.md.

Quotes: predicted.gg provides no market data, so the bot brings its own.
Primary source is stooq daily CSV history + last-quote CSV; fallback is the
Yahoo Finance chart API. If both fail, the bot does nothing that cycle
(holds positions, keeps stops armed on last known prices) rather than
trading blind. Orders themselves are market orders filled by the venue
against its own live quotes, so a stale signal price only affects sizing.

Safety: dry-run by default. Real (paper) orders require --live AND
CT_API_KEY in the environment. The key is never read from the repo.
"""
import argparse
import csv
import io
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API", "https://api.predicted.gg")
ET = ZoneInfo("America/New_York")
STATE_PATH = os.environ.get("BOT_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json"))

UNIVERSE = ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV",
            "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "JPM"]
TOP_N = 6
MAX_WEIGHT = 0.20
EXPOSURE = {"2026-12-28": 0.70, "2026-12-29": 0.70, "2026-12-30": 0.50}
DEFAULT_EXPOSURE = 0.60
POSITION_STOP = -0.020
DAY_STOP = -0.012
TAKE_PROFIT = 0.025
FINAL_DAY = "2026-12-30"
FLATTEN_AT = dtime(15, 30)
OPEN_T, CLOSE_T = dtime(9, 30), dtime(16, 0)
POLL_SECONDS = 60


# ---------- state ----------
def load_state():
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except Exception:
        return {"counter": 0, "entries": {}, "day_start_equity": {}, "halted_days": []}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_PATH)


# ---------- predicted.gg API ----------
class Venue:
    def __init__(self, key, live):
        self.key, self.live = key, live

    def call(self, method, path, body=None):
        # Retries are safe: GETs are idempotent and orders carry a unique
        # client_order_id, so resending the same order returns the original.
        for attempt in range(3):
            req = urllib.request.Request(
                API + path, method=method,
                data=json.dumps(body).encode() if body is not None else None,
                headers={"Authorization": f"Bearer {self.key}",
                         "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                print(f"API {method} {path} -> {e.code} {detail}", flush=True)
                if e.code in (429, 503):
                    time.sleep(int(e.headers.get("Retry-After", "30")))
                    continue
                return None
            except Exception as e:  # connection reset etc.: retry, then skip
                print(f"API {method} {path} attempt {attempt + 1} failed: {e}",
                      flush=True)
                time.sleep(2 * (attempt + 1))
        return None

    def account(self):
        return self.call("GET", "/v1/account")

    def positions(self):
        data = self.call("GET", "/v1/positions")
        if isinstance(data, dict):
            return data.get("items", data.get("positions", []))
        return data or []

    def order(self, state, symbol, side, qty):
        state["counter"] += 1
        commit8 = os.environ.get("COMMIT8", "PLACEHLD")[:8]
        coid = f"mf1.{commit8}.{state['counter']}"
        body = {"client_order_id": coid, "symbol": symbol,
                "asset_class": "stock", "side": side,
                "qty": str(qty), "type": "market", "time_in_force": "gtc"}
        if not self.live:
            print(f"[dry-run] would order {side} {qty} {symbol} id={coid}", flush=True)
            save_state(state)
            return {"dry_run": True}
        print(f"order {side} {qty} {symbol} id={coid}", flush=True)
        result = self.call("POST", "/v1/orders", body)
        save_state(state)
        return result


# ---------- quotes (bring your own) ----------
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "quiet-stork-bot/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(errors="replace")


def stooq_history(symbol):
    """Daily closes from stooq, oldest first."""
    text = fetch(f"https://stooq.com/q/d/l/?s={symbol.lower()}.us&i=d")
    rows = list(csv.DictReader(io.StringIO(text)))
    return [float(r["Close"]) for r in rows if r.get("Close") not in (None, "", "N/D")]


def yahoo_history(symbol):
    text = fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
                 f"?range=3mo&interval=1d")
    data = json.loads(text)
    closes = data["chart"]["result"][0]["indicators"]["quote"][0]["close"]
    return [c for c in closes if c]


def history(symbol):
    for fn in (stooq_history, yahoo_history):
        try:
            closes = fn(symbol)
            if len(closes) >= 25:
                return closes
        except Exception as e:
            print(f"quotes {symbol} via {fn.__name__} failed: {e}", flush=True)
    return None


_RANK_CACHE = {"at": 0.0, "ranked": []}


def rank_universe():
    """Return [(symbol, score, last_price, daily_vol)] best first.

    Daily history changes slowly and stooq is slow, so cache for 30 minutes;
    intraday stops use these prices only as approximations (the venue fills
    at its own live quotes).
    """
    if time.time() - _RANK_CACHE["at"] < 1800 and _RANK_CACHE["ranked"]:
        return _RANK_CACHE["ranked"]
    ranked = []
    for sym in UNIVERSE:
        closes = history(sym)
        if not closes:
            continue
        mom20 = closes[-1] / closes[-21] - 1.0
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 20, len(closes))]
        mean = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets)) or 0.01
        if mom20 > 0:
            ranked.append((sym, mom20 / vol, closes[-1], vol))
    ranked.sort(key=lambda x: x[1], reverse=True)
    if ranked:
        _RANK_CACHE.update(at=time.time(), ranked=ranked)
    return ranked


def target_weights(ranked, exposure):
    picks = ranked[:TOP_N]
    if not picks:
        return {}
    inv = {sym: 1.0 / vol for sym, _, _, vol in picks}
    total = sum(inv.values())
    weights = {sym: min(MAX_WEIGHT, exposure * w / total) for sym, w in inv.items()}
    return weights


# ---------- trading logic ----------
def equity_of(account):
    if not account:
        return None
    for k in ("equity", "net_liquidation", "portfolio_value", "cash"):
        if account.get(k) is not None:
            return float(account[k])
    return None


def position_map(positions):
    out = {}
    for p in positions:
        sym = p.get("symbol")
        qty = float(p.get("qty", 0))
        if sym and qty:
            out[sym] = {"qty": qty,
                        "avg": float(p.get("avg_entry_price") or p.get("average_price") or 0),
                        "value": float(p.get("market_value") or 0)}
    return out


def flatten(venue, state, held, reason):
    print(f"flatten ({reason}): {list(held)}", flush=True)
    for sym, p in held.items():
        side = "sell" if p["qty"] > 0 else "buy"
        venue.order(state, sym, side, abs(p["qty"]))


def run_cycle(venue, state, now_et):
    today = now_et.date().isoformat()
    account = venue.account()
    equity = equity_of(account)
    if equity is None:
        print("no account data; skipping cycle", flush=True)
        return
    held = position_map(venue.positions())
    state["day_start_equity"].setdefault(today, equity)
    day_start = state["day_start_equity"][today]

    if today in state["halted_days"]:
        return
    if equity / day_start - 1.0 <= DAY_STOP and held:
        flatten(venue, state, held, "portfolio day stop")
        state["halted_days"].append(today)
        save_state(state)
        return
    if today == FINAL_DAY and now_et.time() >= FLATTEN_AT:
        if held:
            flatten(venue, state, held, "final day flatten")
        return

    ranked = rank_universe()
    if not ranked:
        print("no quotes from any source; holding, no trades this cycle", flush=True)
        return
    prices = {sym: px for sym, _, px, _ in ranked}
    weights = target_weights(ranked, EXPOSURE.get(today, DEFAULT_EXPOSURE))

    # risk exits first
    for sym, p in list(held.items()):
        px = prices.get(sym)
        if not px or not p["avg"]:
            continue
        pnl = px / p["avg"] - 1.0
        if pnl <= POSITION_STOP:
            print(f"stop-loss {sym} pnl={pnl:.2%}", flush=True)
            venue.order(state, sym, "sell", abs(p["qty"]))
            held.pop(sym)
        elif pnl >= TAKE_PROFIT and not state["entries"].get(sym, {}).get("trimmed"):
            print(f"take-profit trim {sym} pnl={pnl:.2%}", flush=True)
            venue.order(state, sym, "sell", max(1, int(abs(p["qty"]) // 2)))
            state["entries"].setdefault(sym, {})["trimmed"] = True
            save_state(state)

    # entries / top-ups toward target weights, staged in two tranches:
    # tranche 1 fills up to half the target, tranche 2 (next cycle at the
    # earliest, >=10 min later) completes it. Each order <= 24% of equity.
    for sym, w in weights.items():
        px = prices[sym]
        target_value = w * equity
        current_value = held.get(sym, {}).get("value", 0.0) or \
            held.get(sym, {}).get("qty", 0) * px
        entry = state["entries"].setdefault(sym, {"tranches": 0, "last": 0})
        if entry["tranches"] >= 2 and current_value >= 0.9 * target_value:
            continue
        if time.time() - entry.get("last", 0) < 600 and entry["tranches"] == 1:
            continue  # wait between tranches
        want = target_value - current_value
        if entry["tranches"] == 0:
            want = min(want, target_value / 2)
        want = min(want, 0.24 * equity)
        qty = int(want // px)
        if qty >= 1:
            venue.order(state, sym, "buy", qty)
            entry["tranches"] += 1
            entry["last"] = time.time()
            save_state(state)

    # exit names that fell out of the target set (rebalance days)
    for sym, p in list(held.items()):
        if sym not in weights and state["entries"].get(sym, {}).get("tranches"):
            print(f"rebalance exit {sym}", flush=True)
            venue.order(state, sym, "sell", abs(p["qty"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true",
                    help="actually place paper orders (default: dry-run)")
    ap.add_argument("--once", action="store_true", help="run one cycle and exit")
    args = ap.parse_args()

    key = os.environ.get("CT_API_KEY", "")
    if args.live and not key:
        print("CT_API_KEY not set; refusing live mode", file=sys.stderr)
        return 2
    if os.environ.get("COMMIT8", "PLACEHLD") == "PLACEHLD":
        print("WARNING: COMMIT8 not set; order tags will not match the "
              "submitted commit. Set COMMIT8 before the race.", flush=True)
    venue = Venue(key, args.live)
    state = load_state()
    print(f"bot start live={args.live} counter={state['counter']}", flush=True)

    while True:
        now_et = datetime.now(ET)
        in_session = now_et.weekday() < 5 and OPEN_T <= now_et.time() < CLOSE_T
        if in_session or args.once:
            try:
                run_cycle(venue, state, now_et)
            except Exception as e:
                print(f"cycle error: {e}", flush=True)
        else:
            print(f"outside NYSE session ({now_et:%Y-%m-%d %H:%M %Z}); idle", flush=True)
        if args.once:
            return 0
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
