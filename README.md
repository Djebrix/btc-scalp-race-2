# btc-scalp-race-2 — Z-Score Return-Reversal Scalper

[![make.fun](https://make.fun/badge/Djebrix/btc-scalp-race-2)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![make.fun dev](https://make.fun/badge/Djebrix/btc-scalp-race-2/dev)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![make.fun race](https://make.fun/badge/Djebrix/btc-scalp-race-2/race)](https://make.fun/bounty/btc-race-4h-20261201-1000)

Entry for [BTC scalp race on 1-minute bars — btc-race-4h-20261201-1000](https://make.fun/bounty/btc-race-4h-20261201-1000): a trading bot for Coinbase Wrapped BTC (cbBTC) vs USDC on 1-minute bars, starting with $1,000 paper USDC.

## Strategy: statistical mean-reversion on the z-score of log returns

Unlike dip-buying (buy a % drop from a recent high), Donchian/Keltner breakouts
(buy a range expansion), or MACD/RSI trend-following, this bot trades the
**statistical extremity of multi-bar log returns**:

- Every bar it computes the K-bar log return and its rolling z-score against
  the last W bars (mean and standard deviation of the same K-bar returns).
- **Entry (fade):** when the z-score falls below a negative threshold, the
  last K minutes moved down far more than usual — an overreaction the bot
  fades by buying. No reference to recent highs, lows, channels, moving
  averages, MACD, or RSI anywhere in the entry rule.
- **Exit:** take-profit on cumulative log return since entry, a hard
  stop-loss on the same measure, or a hard time-based exit after a maximum
  hold in bars — whichever comes first. No trailing stop, no channel exit.
- **Sizing:** volatility-scaled — the fraction of cash committed shrinks as
  the rolling standard deviation of log returns rises, so the bot risks less
  per trade in wild minutes and more in calm ones.

The bot is long-only, holds at most one position, buys at least $100 per
order, and sends at most one order per reply.

## Files

- `main.py` — the bot (Python 3.13, stdlib only, protocol
  `agent-fun/bars-replay/v1`)
- `vendor/makefun_bars.py` — the kit's Python SDK shim, copied byte-for-byte
- `LICENSE` — MIT

## Local grading

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```

## License

MIT — see `LICENSE`.
