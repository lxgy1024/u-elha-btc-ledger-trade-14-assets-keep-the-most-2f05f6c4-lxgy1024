# BTC Ledger entry: dual-horizon momentum with a drawdown brake, Python 3.13, standard library only.
#
# The protocol (agent-fun/btc-ledger/v1), one JSON object per line each way, nothing else on either stream:
#   - In: one closed 15-minute candle per line, quoted in BTC:
#       {"asset":"ETH","t":<close, ms since the epoch>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#     Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit. Each step sends one line per asset
#     in the order ETH, SOL, RAY; an asset with no candle at a step gets no line.
#   - Out: exactly one decision per input line, for that line's asset, flushed before the next line is read:
#       {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}   (N a whole number 20..100)
#     Any other answer counts as a hold. Read lines until end of input, then exit.
#
# The bot keeps an exact integer replica of the ledger (BTC balance, quantities, pending orders) so its
# total-holdings estimate E and its equity peak are the same numbers the replay computes. Orders decided on
# an asset's line fill at the open of that asset's next candle, and only when that candle is the very next
# step (t + 15 minutes); otherwise the replay rejects them and the replica drops them too. Buys are also
# dropped from the replica when their spend exceeds the free BTC balance, as the replay rejects those.
#
# Strategy (see STRATEGY.md): per asset, a position is opened only when both a 4-hour momentum check and a
# fast/slow average check agree the asset is rising against BTC, sized 25-40% of total holdings by momentum
# strength above a +0.6% entry threshold, with total exposure capped at 70% of holdings. A position is
# closed in full when either check
# turns down, when the close falls 3% under the highest close since entry, or when the portfolio drawdown
# brake trips. The brake also blocks new buys while equity sits more than 1.5% under its peak. A per-asset
# cooldown of 4 steps after any trade keeps the 0.3% fee from churning the account. Everything is
# deterministic: integer prices, float ratios of integers, no clock, no randomness, no I/O besides the
# protocol streams.

import json
import sys

STEP_MS = 15 * 60_000
SCALE = 10 ** 12
START_PBTC = 1_000_000_000_000
FEE_NUM, FEE_DEN = 9970, 10000  # a fill keeps 99.7% of the value moved

HOLD = {"action": "hold"}

# Strategy parameters (in candles; one candle is 15 minutes).
WARMUP = 32          # closes needed before any signal is trusted (8 hours)
MOM_LOOKBACK = 16    # 4-hour momentum lookback
FAST_N = 8           # fast average window (2 hours)
SLOW_N = 32          # slow average window (8 hours)
BUY_MOM = 0.006      # momentum must exceed +0.6% to open (twice the round-trip fee, plus a noise margin)
SELL_MOM = -0.002    # momentum under -0.2% closes a position
BASE_PCT = 25        # smallest opening size, % of total holdings
MAX_PCT = 40         # largest opening size
EXPOSURE_CAP = 0.70  # positions together may not pass 70% of total holdings
TRAIL_STOP = 0.03    # close 3% under the best close since entry closes the position
BRAKE_TRIP = 0.025   # equity 2.5% under its peak liquidates everything
BRAKE_BLOCK = 0.015  # no new buys while equity is more than 1.5% under its peak
COOLDOWN = 4         # steps between trades on the same asset
TOTAL_STEPS = 288    # both windows run 288 steps, per the rules
END_BUY_CUTOFF = 4   # no new buys in the last 4 steps: they would fill only to be force-sold at the end

ASSETS = ("ETH", "SOL", "RAY")


class AssetState:
    __slots__ = ("qty", "closes", "pending", "last_trade_step", "entry_high", "last_t")

    def __init__(self):
        self.qty = 0                # position, in 10^-12 units of the asset
        self.closes = []            # recent closes (ints, pBTC), newest last, capped at SLOW_N + 8
        self.pending = None         # None or (side, amount, decided_t): spend for a buy, quantity for a sell
        self.last_trade_step = -10 ** 9
        self.entry_high = 0         # highest close since the position was opened
        self.last_t = None


class Ledger:
    """Exact integer replica of the replay's accounting, used for E, exposure and the drawdown brake."""

    def __init__(self):
        self.btc = START_PBTC
        self.states = {a: AssetState() for a in ASSETS}
        self.latest_close = {}      # asset -> last close seen (ints)
        self.reserved = 0           # spend of buys still waiting to fill
        self.step_index = -1        # counts distinct candle times seen
        self.seen_t = set()
        self.equity_peak = START_PBTC

    def equity(self):
        e = self.btc
        for a, st in self.states.items():
            if st.qty and a in self.latest_close:
                e += st.qty * self.latest_close[a] // SCALE
        return e

    def apply_fill(self, asset, open_price):
        """Fill the asset's pending order at this candle's open, exactly as the replay does. The amount was
        fixed when the order was decided: a buy carries its spend in pBTC, a sell its quantity in 10^-12
        units (the replay reads E and the latest close at decision time, not at the fill)."""
        st = self.states[asset]
        side, amount, _ = st.pending
        st.pending = None
        if side == "buy":
            self.reserved -= amount
            qty = (amount * FEE_NUM // FEE_DEN) * SCALE // open_price if open_price > 0 else 0
            if qty <= 0:
                return  # rejected at the fill: no BTC is taken
            self.btc -= amount
            st.qty += qty
            st.entry_high = self.latest_close.get(asset, open_price)
        else:
            qty = amount if amount < st.qty else st.qty
            if qty <= 0:
                return
            proceeds = (qty * open_price // SCALE) * FEE_NUM // FEE_DEN
            self.btc += proceeds
            st.qty -= qty
            if st.qty == 0:
                st.entry_high = 0

    def drop_pending(self, asset):
        """The asset had no candle at the step after the decision, so the replay rejects the order."""
        st = self.states[asset]
        if st.pending is not None and st.pending[0] == "buy":
            self.reserved -= st.pending[1]
        st.pending = None


LEDGER = Ledger()


def _parse(line):
    """Read one candle line, or return None for anything unreadable (answered hold, to stay in lockstep)."""
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(c, dict):
        return None
    asset, t = c.get("asset"), c.get("t")
    open_, close = c.get("open"), c.get("close")
    if asset not in ASSETS or type(t) is not int:
        return None
    for p in (open_, close):
        if not (isinstance(p, str) and p.isascii() and p.isdigit() and len(p) <= 20):
            return None
    return asset, t, int(open_), int(close)


def decide(line):
    """The decision for one candle line. First the replica settles the asset's pending order against this
    candle (fill at its open when it is the very next step, rejection when a step was skipped), then the
    strategy reads the updated state."""
    parsed = _parse(line)
    if parsed is None:
        return HOLD
    asset, t, open_price, close_price = parsed
    st = LEDGER.states[asset]

    if t not in LEDGER.seen_t:
        LEDGER.seen_t.add(t)
        LEDGER.step_index += 1
    step = LEDGER.step_index

    if st.pending is not None:
        if st.last_t is not None and t == st.last_t + STEP_MS:
            LEDGER.apply_fill(asset, open_price)
            st.last_trade_step = step
        else:
            LEDGER.drop_pending(asset)
    st.last_t = t
    LEDGER.latest_close[asset] = close_price
    st.closes.append(close_price)
    if len(st.closes) > SLOW_N + 8:
        del st.closes[: len(st.closes) - (SLOW_N + 8)]
    if st.qty > 0 and close_price > st.entry_high:
        st.entry_high = close_price

    equity = LEDGER.equity()
    if equity > LEDGER.equity_peak:
        LEDGER.equity_peak = equity
    peak = LEDGER.equity_peak
    drawdown = (peak - equity) / peak if peak > 0 else 0.0

    if len(st.closes) <= WARMUP or close_price <= 0:
        return HOLD
    mom = st.closes[-1] / st.closes[-1 - MOM_LOOKBACK] - 1.0
    fast = sum(st.closes[-FAST_N:]) / FAST_N
    slow = sum(st.closes[-SLOW_N:]) / SLOW_N
    trend_up = fast > slow
    in_cooldown = step - st.last_trade_step < COOLDOWN

    # --- exits first: a held position is closed in full on any exit signal ---
    if st.qty > 0:
        brake = drawdown >= BRAKE_TRIP
        trailing = st.entry_high > 0 and close_price <= st.entry_high * (1.0 - TRAIL_STOP)
        if not in_cooldown and (brake or trailing or mom < SELL_MOM or not trend_up):
            qty = (equity * 100 // 100) * SCALE // close_price  # pct 100 always covers the whole position
            if qty > st.qty:
                qty = st.qty
            if qty > 0:
                st.pending = ("sell", qty, t)
                return {"action": "sell", "pct": 100}
        return HOLD

    # --- entries: both checks must agree, the brake must be off, exposure must leave room ---
    if in_cooldown or drawdown > BRAKE_BLOCK:
        return HOLD
    if step >= TOTAL_STEPS - END_BUY_CUTOFF:
        return HOLD
    if not (mom > BUY_MOM and trend_up):
        return HOLD
    # Size by momentum strength: +0.6% opens at BASE_PCT, +2% or more at MAX_PCT.
    frac = (mom - BUY_MOM) / 0.014
    if frac > 1.0:
        frac = 1.0
    pct = int(BASE_PCT + frac * (MAX_PCT - BASE_PCT) + 0.5)
    spend = equity * pct // 100
    # Exposure cap and free-balance check, mirroring the replay's rejection rule.
    exposure = 0
    for a, s in LEDGER.states.items():
        if s.qty and a in LEDGER.latest_close:
            exposure += s.qty * LEDGER.latest_close[a] // SCALE
    if exposure + spend > int(equity * EXPOSURE_CAP):
        spend = int(equity * EXPOSURE_CAP) - exposure
        pct = spend * 100 // equity if equity > 0 else 0
        if pct < 20:
            return HOLD
        spend = equity * pct // 100
    if spend <= 0 or spend > LEDGER.btc - LEDGER.reserved:
        return HOLD
    st.pending = ("buy", spend, t)
    LEDGER.reserved += spend
    return {"action": "buy", "pct": pct}


def main():
    """Answer every line on stdin with one decision line on stdout, flushed at once, until end of input."""
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
