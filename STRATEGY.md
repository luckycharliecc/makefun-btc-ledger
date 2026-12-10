# BTC Ledger — strategy

## The idea

The practice window (1–4 Dec 2026) shows why the naive momentum bot loses:
every 15-minute candle whipsaws (15-minute return stdev 0.3–0.5% per asset),
and each round trip pays 0.6% in fees plus a fill at the next open, not the
close you saw. The house momentum baseline scores 0.621 BTC on practice:
440 trades, −21% final, −21% worst drawdown. Fees and chop eat it alive.

So this bot trades rarely, only on a slow confirmed trend, and lets the
trend run:

- **Enter** when an asset's close is above its 96-candle (24-hour) average
  AND its 36-candle (9-hour) momentum is above +0.5%. Buy 25% of total
  holdings (so up to three assets can be held without over-committing the
  1 BTC balance).
- **Exit everything** when the close falls back under the 96-candle average,
  or 36-candle momentum drops under −0.2%, or the position sits 3% below
  its entry price (stop-loss).
- **Cool down** 12 steps (3 hours) after a sell before re-entering the same
  asset, so a single wobble cannot trigger a buy-sell-buy loop.

## Why it should hold up on the unseen final window

The parameters were chosen from a coarse grid, not a spike: neighbouring
settings (SMA 48–96, momentum 24–48, threshold 0.3–0.8%) all score
0.96–1.03 on practice, and the whole grid beats the 0.62 baseline by a
wide margin. The edge is structural — fewer trades, no chop — not a fitted
number. The bot also never chases: it needs 24 hours of closes before its
first signal, so in a flat market it mostly sits in BTC and keeps its
score near 1.0 instead of churning it away.

## What the bot tracks

The bot mirrors its own ledger in exact integers (the replay's arithmetic):
BTC balance, positions, pending orders, entry prices and latest closes.
A buy is only sent when its spend fits the balance minus pending buys, so
the replay never rejects it for insufficient funds. Every sell is 100%,
so a shrunken position can always be closed. Decisions are deterministic:
no randomness, no clock, no network, standard library only.

## Practice result (local replay, exact simulator; confirmed by grade-local)

- Score 1.020 BTC (final 1.038 BTC, worst drawdown 1.69%, 18 trades)
- House momentum baseline on the same window: 0.621 BTC (440 trades)
