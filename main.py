"""ZREV60 — z-score return-reversal scalper for cbBTC (CBBTC/USDC).

Strategy (statistical mean reversion on multi-bar log returns, laddered):

* Every bar the bot computes the 60-bar log return of CBBTC and its z-score
  against the last 120 such returns (rolling mean and population standard
  deviation of the same 60-bar returns). The z-score is the volatility
  normalisation: a move only counts as extreme relative to what the last
  two hours did.
* Entry (fade): when z <= -1.55 the last hour fell far more than usual — an
  overreaction the bot fades by buying. No reference to recent highs or
  lows, no channel, no moving average, no MACD, no RSI anywhere in the
  entry rule. This is structurally different from dip-buying (a % drop
  from a high), Donchian/Keltner breakouts (range expansion) and MACD/RSI
  trend-following: the trigger is a statistical extreme of the return
  distribution, and the exit is a reversion of that same statistic.
* The position is built as a ladder: one $125 tranche per bar while the
  signal persists (at most 8 tranches, $1,000), each tranche only added
  while the price is at or below the average entry (plus 0.1%). Small
  tranches keep the per-fill price impact near 2 bps and turn one
  economic round trip into several filled orders.
* Exit: one tranche per bar when the z-score reverts to >= 0, or the
  position's cumulative log return reaches +1.25% (take profit) or
  -0.30% (stop), or 30 bars have passed since the first fill (hard
  time-based exit). A tranche whose value fell below the $100 minimum
  notional empties the whole position instead. After the position
  empties, the next bar is a cooldown bar with no new entry.
* Long only, at most one open position, one order per reply, every buy
  at least $100. Deterministic: pure functions of the bar history, no
  clock, no environment, no randomness.

Protocol: agent-fun/bars-replay/v1 (Python 3.13, stdlib only).
The SDK shim is vendored byte-for-byte under vendor/.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Strategy parameters (tuned on the kit's dev window; see README).
K_BARS = 60            # horizon of the log return being scored
W_BARS = 120           # rolling window of K-bar returns for mean / sd
Z_ENTRY = -1.55        # buy when the 60-bar return z-score is at or below this
Z_EXIT = 0.0           # sell tranches once the z-score has reverted to this
TP_LOG = 0.0125        # take profit: cumulative log return since average entry
SL_LOG = -0.0030       # stop loss: cumulative log return since average entry
MAX_HOLD = 30          # hard time-based exit, bars since the first fill
TRANCHE_QUOTE = 125_000_000   # $125 per tranche, in quote units (USDC, 6 dp)
MAX_TRANCHES = 8
ADD_BELOW_BPS = 10     # add a tranche only while close <= avg entry + 0.1%
MIN_NOTIONAL = 100_000_000    # $100, the replay's minimum buy / sell value
MAX_SLIPPAGE_BPS = 200


class ZRev60:
    """State for one run. All decisions are pure functions of bar history."""

    def __init__(self):
        # Log closes by batch seq (None where the symbol had no bar).
        self.log_close = []
        # Filled buy tranches, FIFO: [qty (int, qty units), fill price (int)].
        self.tranches = []
        # Seq of the bar the first tranche filled on (-1 while flat).
        self.entry_bar = -1
        # No new entry while seq <= cool_until (one bar after emptying).
        self.cool_until = -1

    def apply_fills(self, state, batch):
        """Fold this batch's fills into the tranche ladder."""
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            qty = int(fill["qty"])
            price = int(fill["price"])
            if fill["side"] == "buy":
                if not self.tranches:
                    self.entry_bar = int(fill["fill_bar"])
                self.tranches.append([qty, price])
            else:
                remaining = qty
                while remaining > 0 and self.tranches:
                    take = min(self.tranches[0][0], remaining)
                    self.tranches[0][0] -= take
                    remaining -= take
                    if self.tranches[0][0] <= 0:
                        self.tranches.pop(0)
                if not self.tranches:
                    self.entry_bar = -1
                    # Emptying observed on this batch: block entries this bar.
                    self.cool_until = state.seq

    def z_score(self, seq):
        """Z-score of the K-bar log return ending at seq, or None."""
        if seq < K_BARS or seq >= len(self.log_close):
            return None
        cur = self.log_close[seq]
        if cur is None or self.log_close[seq - K_BARS] is None:
            return None
        ret_now = cur - self.log_close[seq - K_BARS]
        lo = seq - W_BARS + 1
        if lo < 0:
            return None
        total = 0.0
        total_sq = 0.0
        count = 0
        for i in range(lo, seq + 1):
            a = self.log_close[i]
            b = self.log_close[i - K_BARS] if i - K_BARS >= 0 else None
            if a is None or b is None:
                continue
            r = a - b
            total += r
            total_sq += r * r
            count += 1
        if count < int(W_BARS * 0.9):
            return None
        mean = total / count
        var = total_sq / count - mean * mean
        if var <= 0.0:
            return None
        return (ret_now - mean) / math.sqrt(var)

    def avg_entry_price(self):
        """Quantity-weighted average fill price of the open tranches."""
        total_qty = 0
        total_cost = 0
        for qty, price in self.tranches:
            total_qty += qty
            total_cost += qty * price
        if total_qty <= 0:
            return None
        return total_cost // total_qty

    def on_batch(self, state, batch):
        # Record this batch's close (if the symbol traded this minute).
        while len(self.log_close) <= state.seq:
            self.log_close.append(None)
        close = state.close(SYMBOL)
        if close is not None:
            self.log_close[state.seq] = math.log(close)
        self.apply_fills(state, batch)

        if state.warming_up or close is None:
            return []
        z = self.z_score(state.seq)
        if z is None:
            return []

        sold = False
        if self.tranches:
            avg_px = self.avg_entry_price()
            cum = math.log(close / avg_px)
            exit_sig = (
                z >= Z_EXIT
                or cum >= TP_LOG
                or cum <= SL_LOG
                or (self.entry_bar >= 0 and state.seq - self.entry_bar >= MAX_HOLD)
            )
            if exit_sig:
                total_qty = sum(q for q, _ in self.tranches)
                ntr = len(self.tranches)
                sell_qty = total_qty // ntr if ntr > 1 else total_qty
                if sell_qty <= 0:
                    sell_qty = total_qty
                if ntr > 1 and state.value(SYMBOL, sell_qty) < MIN_NOTIONAL:
                    sell_qty = total_qty
                sold = True
                return [{
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": sell_qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]

        if sold or state.seq <= self.cool_until:
            return []
        if z <= Z_ENTRY:
            if self.tranches:
                if len(self.tranches) >= MAX_TRANCHES:
                    return []
                avg_px = self.avg_entry_price()
                # Add only while the price is at/below the average entry (+0.1%).
                if close * 10000 > avg_px * (10000 + ADD_BELOW_BPS):
                    return []
            spend = min(TRANCHE_QUOTE, state.cash)
            if spend < MIN_NOTIONAL:
                return []
            return [{
                "side": "buy",
                "symbol": SYMBOL,
                "notional_quote_units": spend,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }]
        return []


def main():
    bot = ZRev60()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
