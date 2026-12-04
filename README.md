# u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4 — BTC Ledger bot

[![make.fun bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/lxgy1024/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-lxgy1024/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/lxgy1024/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-lxgy1024/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A paper-trading bot for the make.fun "BTC Ledger" bounty: it starts with 1 BTC and trades ETH, SOL
and RAY quoted in BTC on 15-minute candles, answering each candle line with one decision on the
agent-fun/btc-ledger/v1 protocol. The score is the final BTC times one minus the worst drawdown, with
a 0.3% fee on every fill and a 20%-of-holdings minimum trade size.

## Strategy

Dual-horizon momentum with a drawdown brake; the full write-up is in [STRATEGY.md](STRATEGY.md).
In short: a position opens only when an asset's 4-hour momentum exceeds +0.6% and its 2-hour average
close sits above its 8-hour average, sized 25–40% of total holdings by momentum strength with total
exposure capped at 70%. Positions close in full when either check turns down, on a 3% trailing stop,
or when equity falls 2.5% under its peak; new buys are blocked while equity is more than 1.5% under
its peak, and a 4-step per-asset cooldown after each fill keeps fees from churning the account. The
bot keeps an exact integer replica of the ledger, so its sizes and brake read the same numbers the
grader computes. It is deterministic: no clock, no randomness, no I/O beyond the protocol streams.

## Run

The bot is a single standard-library Python file, run by the grader as:

```
python3 -P -s /bot/main.py
```

It reads one JSON candle per line on stdin and writes one JSON decision per line on stdout, then
exits at end of input.
