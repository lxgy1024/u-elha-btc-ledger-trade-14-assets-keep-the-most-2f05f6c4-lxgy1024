# Strategy

The bot trades ETH, SOL and RAY against BTC on 15-minute candles, starting from 1 BTC of paper money.
Its score is the final BTC times one minus the worst drawdown, so it is built to join real trends in
size while keeping the equity curve shallow: it would rather sit in BTC than churn, because every fill
pays a 0.3% fee and every open position is drawdown exposure.

## Bookkeeping

The bot keeps an exact integer replica of the replay's ledger — BTC balance, per-asset quantities,
pending orders and reserved buy spend — using the same floor arithmetic as the rules. From it the bot
knows its total holdings E, its current exposure, and its equity peak at every line, so position sizes
and the drawdown brake use the same numbers the grader computes. An order decided on an asset's line is
settled against that asset's next candle: it fills at that candle's open when the candle is the very
next step, and is dropped when a step was skipped, exactly as the replay rejects it.

## Signals (per asset)

From the asset's recent closes (15-minute candles quoted in BTC):

- **Momentum**: the 16-candle (4-hour) return of the close.
- **Trend**: the 8-candle (2-hour) average close against the 32-candle (8-hour) average close.

No signal is trusted until 32 closes (8 hours) have been seen.

## Entries

A position in an asset is opened only when both checks agree the asset is rising against BTC:
momentum above +0.6% and the fast average above the slow average. The size grows with momentum
strength, from 25% of total holdings at the threshold to 40% at +2% momentum or more. Total exposure
across all three assets is capped at 70% of holdings, and a buy is skipped when the remaining room or
the free BTC balance cannot fund at least the 20% minimum trade. No new position is opened in the last
4 steps of the window, where a fill would only be force-sold at the end.

## Exits

A held position is closed in full (sell 100%) on the first of:

- momentum falling under −0.2%, or the fast average crossing under the slow average;
- a trailing stop: the close falling 3% under the highest close since the position was opened;
- the portfolio drawdown brake tripping (below).

## Drawdown brake

The bot tracks the peak of its total-holdings curve. While equity sits more than 1.5% under that peak,
no new positions are opened. If equity falls 2.5% or more under the peak, every held position is closed
in full. The brake exists because the score multiplies the final BTC by one minus the worst drawdown:
one deep dip costs more than the trades that caused it could have earned.

## Fee discipline

After any fill on an asset, that asset is not traded again for 4 steps (1 hour). Together with the
+0.6% entry threshold — twice the round-trip fee, plus a margin — this keeps the bot out of sideways
noise where the fee, not the market, decides the result.

## Determinism

The bot is a pure function of the lines it has read: integer prices, float ratios of those integers,
no clock, no randomness, no filesystem or network access. Two runs on the same candles give the same
decision on every line.
