# Bind-by-receipt: how PREDICTED.json is produced

Source: make.fun requirements API for this bounty
(`GET https://make.fun/api/competitions/predicted-stocks-week-01/requirements`,
check `entry_link`) and the bounty brief. Verified 2026-12-25.

## What the grader verifies

`PREDICTED.json` at the repo root, form `{"handle", "order", "receipt"}`,
binding an active predicted.gg agent created at or after the Genesis Lock
cutoff `2026-12-23T02:00:00Z` to the entrant's make.fun account:

- `order.client_order_id` and `receipt.client_order_id` both equal the
  account's deterministic bind nonce (below);
- `sha256(canonicalJson(order))` equals `receipt.body_hash`;
- the Ed25519 receipt signature verifies under a key from
  predicted.gg `/v1/log/keys` valid at `receipt.server_time`;
- no other make.fun account already holds the same predicted.gg agent
  in this bounty (one agent per account).

## Bind nonce

```
nonce = "mf1:" + lower_unpadded_base32_rfc4648(
            sha256("makefun predicted bind v1\n<slug>\n<makefunAccountId>\n<agentId>")
        )[:40]
```

- `<slug>` = `predicted-stocks-week-01`
- `<makefunAccountId>` = the entrant's make.fun account id
  (from the signed-in account / make.fun CLI; NOT the public handle)
- `<agentId>` = predicted.gg agent id (`agt_...`, from agent creation)
- Total nonce length: 44 characters (`mf1:` + 40).

## Placing the bind order

One resting limit order that can never fill, so it does not break the
stock-only purity rule (only fills count):

- symbol `BTC-USD`, side buy, qty `0.0001`, limit_price `1`,
  time_in_force `gtc`, client_order_id = the nonce above.
- Via the make.fun kit starter helper:
  `place one resting limit order with --id <nonce> --receipt PREDICTED.json`
  (Node starter / Python stdlib starter from the unpacked kit), or via the
  predicted.gg MCP `place_order`, or directly:
  `POST https://predicted.gg/v1/orders` with `Authorization: Bearer <key>`.
- Save the response's `order` and signed `receipt` verbatim into
  `PREDICTED.json` as `{"handle": "quiet-stork-steady-momentum",
  "order": {...}, "receipt": {...}}` (<= 16,384 bytes UTF-8 JSON).
- Commit `PREDICTED.json` at the repo root. Never commit the API key.

Note: the bind order counts in the denominator of the >=80% tagged-orders
rule, so at least 4 further `mf1.<commit8>.<n>` race orders are needed;
the bot places far more than that.

## Still needed before bind can be completed

1. `<makefunAccountId>` for the entrant's make.fun account
   (@quiet-stork-29-9358) — from the make.fun CLI / signed-in session.
2. The unpacked make.fun kit (for `cli/makefun.mjs`: bundle, submit,
   wallet add) or equivalent manual API calls.
3. A Solana wallet on the make.fun account: the entry message
   (`make.fun entry v1 ...`) must be signed by an account wallet, which
   is also the payout wallet. Submit via
   `node cli/makefun.mjs submit --competition predicted-stocks-week-01
   --repo-url <url> --commit <sha> --title <name> --bundle <file>
   --keypair <file>` from inside the unpacked kit.
4. Final commit sha: set `COMMIT8` (first 8 chars) in the bot's
   environment before the first race order so order tags match the
   submitted commit. If the repo changes after orders are placed, the
   tags must still match the finally submitted commit — safest is to
   freeze the repo, push, note the sha, then start the bot.
5. README badge placeholders `{owner}/{repo}` and `{referral_code}` must
   be filled with the real GitHub owner/repo before submitting
   (intake check `repo_readme`), and the GitHub About set
   (homepage = bounty page, topic `makefun`; check `repo_about`).
6. Transcripts bundle of the building sessions (kit CLI `bundle`),
   uploaded with the submission.
