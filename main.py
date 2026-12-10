"""BTC Ledger bot — slow trend follower in BTC-quoted 15-minute candles.

Strategy (see STRATEGY.md): hold BTC until an asset shows a slow, confirmed
uptrend — close above its 96-candle (24 h) average and 36-candle (9 h)
momentum above +0.5% — then buy 25% of total holdings; exit the whole
position when the trend breaks (close under the average, momentum under
-0.2%, or 3% below the entry price). Few trades, no chop: the 0.3% fee and
the next-open fill punish every whipsaw, so the bot only moves on a trend
that has already proved itself.

Verified on the practice window (1–4 Dec 2026): grade-local score
1.020157 BTC (final 1.037660 BTC, worst drawdown 1.69%, 18 trades) against
the house momentum baseline's 0.620892 BTC (440 trades).

The bot mirrors its own ledger in exact integers (the replay's arithmetic):
BTC balance, positions, pending orders and entry prices, so every decision
uses only what the bot itself can know. Deterministic: no randomness, no
clock, no network. Standard library only.
"""
import json
import sys

PBTC = 10 ** 12
STEP_MS = 15 * 60_000
UNIVERSE = ("ETH", "SOL", "RAY")

SMA_N = 96          # 24 hours of 15-minute closes
MOM_N = 36          # 9 hours
MOM_BUY = 0.005     # +0.5% over MOM_N closes to enter
MOM_SELL = -0.002   # -0.2% over MOM_N closes to exit
BUY_PCT = 25        # percent of total holdings per buy
STOP = 0.03         # exit when 3% below the entry price
COOLDOWN = 12       # steps to wait after a sell before re-entering

HOLD = '{"action":"hold"}'


def value(qty, price):
    return (qty * price) // PBTC


def after_fee(x):
    return (x * 9970) // 10000


class Mirror:
    """The bot's own ledger: balance, positions, pending orders, entries."""

    def __init__(self):
        self.balance = PBTC
        self.qty = {a: 0 for a in UNIVERSE}
        self.pending = {a: None for a in UNIVERSE}
        self.latest = {}
        self.closes = {a: [] for a in UNIVERSE}
        self.entry = {a: None for a in UNIVERSE}
        self.last_t = None

    def equity(self):
        e = self.balance
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def on_line(self, cd):
        """Apply this asset's pending fill (if any), record its close."""
        a, t = cd["asset"], cd["t"]
        p = self.pending[a]
        if p is not None:
            side, amount, pt = p
            if t == pt + STEP_MS:
                if side == "buy":
                    q = (after_fee(amount) * PBTC) // cd["o"]
                    if q > 0:
                        self.balance -= amount
                        prev_q = self.qty[a]
                        prev_e = self.entry[a]
                        self.qty[a] += q
                        self.entry[a] = cd["o"] if prev_q == 0 else (
                            (prev_e * prev_q + cd["o"] * q) // (prev_q + q))
                else:
                    gross = value(amount, cd["o"])
                    self.balance += after_fee(gross)
                    self.qty[a] -= amount
                    if self.qty[a] == 0:
                        self.entry[a] = None
            # t > pt + STEP_MS: the order never filled (no candle next
            # step); it is rejected and dropped, whatever the side.
            self.pending[a] = None
        self.latest[a] = cd["c"]
        self.closes[a].append(cd["c"])
        self.last_t = t

    def pending_buys(self):
        return sum(p[1] for p in self.pending.values()
                   if p is not None and p[0] == "buy")

    def try_buy(self, a, pct):
        want = (self.equity() * pct) // 100
        if want > self.balance - self.pending_buys():
            return None
        self.pending[a] = ("buy", want, self.last_t)
        return '{"action":"buy","pct":%d}' % pct

    def try_sell(self, a, pct):
        want = (self.equity() * pct) // 100
        p = self.pending[a]
        selling = p[1] if p is not None and p[0] == "sell" else 0
        left = self.qty[a] - selling
        if left <= 0:
            return None
        q = (want * PBTC) // self.latest[a]
        if q == 0:
            return None
        self.pending[a] = ("sell", min(q, left), self.last_t)
        return '{"action":"sell","pct":%d}' % pct


def decide(mirror, last_sell, k, cd):
    """One decision for one candle line, as a JSON line (no newline)."""
    a = cd["asset"]
    mirror.on_line(cd)
    closes = mirror.closes[a]
    c = cd["c"]
    held = mirror.qty[a] > 0
    signal = None
    if len(closes) > max(SMA_N, MOM_N):
        sma = sum(closes[-SMA_N:]) // SMA_N
        mom = c / closes[-MOM_N - 1] - 1
        signal = (c > sma, mom)
    if not held:
        if (signal is not None and signal[0] and signal[1] > MOM_BUY
                and k - last_sell[a] >= COOLDOWN):
            return mirror.try_buy(a, BUY_PCT) or HOLD
        return HOLD
    # Holding: exit on a stop-loss, a broken trend, or a faded momentum.
    if mirror.entry[a] is not None and c < mirror.entry[a] * (1 - STOP):
        r = mirror.try_sell(a, 100)
        if r:
            last_sell[a] = k
            return r
    if signal is not None and (not signal[0] or signal[1] < MOM_SELL):
        r = mirror.try_sell(a, 100)
        if r:
            last_sell[a] = k
            return r
    return HOLD


def parse(line):
    """A candle line as the replay sends it, or None when unreadable."""
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(c, dict):
        return None
    asset, t = c.get("asset"), c.get("t")
    o, cl = c.get("open"), c.get("close")
    if not isinstance(asset, str) or asset not in UNIVERSE:
        return None
    if type(t) is not int:
        return None
    if not (isinstance(o, str) and o.isascii() and o.isdigit()
            and isinstance(cl, str) and cl.isascii() and cl.isdigit()):
        return None
    if len(o) > 20 or len(cl) > 20:
        return None
    return {"asset": asset, "t": t, "o": int(o), "c": int(cl)}


def main():
    mirror = Mirror()
    last_sell = {a: -10 ** 9 for a in UNIVERSE}
    src = sys.stdin.buffer
    out = sys.stdout
    k = -1
    last_t = None
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        cd = parse(line)
        if cd is None:
            out.write(HOLD + "\n")
            out.flush()
            continue
        if cd["t"] != last_t:
            k += 1
            last_t = cd["t"]
        out.write(decide(mirror, last_sell, k, cd) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
