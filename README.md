# quiet-stork-steady-momentum

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/2602761453-bit/predicted-steady-momentum/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/2602761453-bit/predicted-steady-momentum/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

A steady, low-drawdown US equities paper-trading bot for predicted.gg,
entered in make.fun's "Race a live US equities bot on predicted.gg for a
week" bounty. Scoring is MPPM with gamma = 10, which punishes volatility
and drawdown far more than it rewards raw return, so the strategy is built
to bank small, steady gains and protect capital:

- Universe: liquid broad/sector ETFs (SPY, QQQ, IWM, DIA, XLK, XLF, XLE,
  XLV) plus mega-cap names (AAPL, MSFT, NVDA, AMZN, GOOGL, META, AVGO, JPM).
  Stock class only.
- Signal: 20-day momentum penalised by 20-day realised volatility; only
  positive-momentum names are eligible.
- Portfolio: top 6 names, inverse-volatility weights capped at 20% each,
  70% total exposure on Dec 28/29 and 50% on Dec 30, rest in cash.
  No leverage, no shorting.
- Entries staged in two tranches per name (12 entry fills on day one,
  comfortably above the 10-fill minimum); every order is tagged
  `mf1.<commit8>.<n>` and capped at 24% of equity.
- Risk controls: -2% per-position stop, -1.2% portfolio day stop with
  flatten-and-halt, +2.5% take-profit trim, full flatten at 15:30 ET on
  the final day.
- Quotes are brought by the bot (stooq daily CSV primary, Yahoo chart API
  fallback); if both sources fail it holds and does not trade blind.
  Orders are market orders filled by predicted.gg against its live quotes.

The agent is `quiet-stork-steady-momentum` on predicted.gg, bound to this
entry by `PREDICTED.json` at the repository root (see BIND.md).

## Run it

```sh
# grader entrypoint (copies PREDICTED.json to /output)
python3 main.py

# live bot during NYSE sessions (paper trading; key via environment only)
# COMMIT8 = first 8 chars of submitted commit sha (tags mf1.<commit8>.<n>)
COMMIT8=2d362eb8 CT_API_KEY=<agent api key> python3 bot.py --live

```

`bot.py` is dry-run by default; `--live` is required to place paper orders.

---

<sub>Entered on [make.fun](https://make.fun/?ref={referral_code}&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
