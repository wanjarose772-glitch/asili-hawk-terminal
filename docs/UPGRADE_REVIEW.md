# Hawk implementation review and operator requirements

## Current implementation review

- Discovery already calls Pump.fun, DexScreener, and GeckoTerminal concurrently and falls back to Dex/Gecko when Pump returns no normalized tokens.
- Helius holder and transaction enrichment is optional and returns insufficient-data results when unavailable. `HELIUS_API_KEY` is already documented in `.env.example`.
- The paper journal, automatic candidate capture, outcome rules, learning summary, and JSON export already exist. Auto capture runs during feed scans; manual write routes require `HAWK_CONTROL_TOKEN`.
- Social and narrative fields remain null when there is no collector. Focus has explicit eligibility filters and can legitimately be empty when no candidate qualifies.
- Two operational signals needed correction: health inferred HTTP 200 from a nonempty normalized list, and SQLite availability did not identify ephemeral storage. The journal write health flag was also hard-coded false despite automatic writes.

## Product and engineering requirements

1. Keep all three discovery providers independent. A Pump failure must not block Dex/Gecko results. Provider health reports actual upstream HTTP status (or null if no response), response time, detail, and normalized token count separately.
2. Distinguish feed availability from Focus eligibility. A nonempty raw/ranked feed is healthy discovery; a zero-item Focus list is valid when no candidate passes the declared filter.
3. Preserve Helius unknowns as null/`INSUFFICIENT_DATA`. Configure `HELIUS_API_KEY` only in the service environment. Do not convert missing enrichment into a clean-deployer or concentration claim.
4. Automatic paper entries must use the journal database. A mounted Render disk should be configured with `DB_PATH=/var/data/hawk_snapshots.db`; health must warn when durability cannot be confirmed. Back up with `GET /api/journal/export` before changing storage or redeploying without a disk.
5. Learning output is descriptive for the recorded sample. Include sample size and retain null rates when there are no closed entries. Do not present it as predictive performance.
6. Keep social/narrative scores null until real collectors exist. Ranker and Focus reasons must point to available evidence; alerts stay explicitly unconfigured until both Telegram variables exist.

## Verification checklist

With the API running locally or deployed:

```powershell
curl.exe -sS https://asili-hawk-terminal.onrender.com/api/health
curl.exe -sS https://asili-hawk-terminal.onrender.com/api/stats
curl.exe -sS https://asili-hawk-terminal.onrender.com/api/focus
curl.exe -sS https://asili-hawk-terminal.onrender.com/api/journal/learning
curl.exe -sS https://asili-hawk-terminal.onrender.com/api/journal/export
curl.exe -sS -X POST -H "X-Hawk-Control-Token: <configured token>" https://asili-hawk-terminal.onrender.com/api/journal/auto-tick
```

For the fallback regression, force the Pump provider fixture to return HTTP 403, let DexScreener return one valid Solana pair, and confirm the ranked feed remains nonempty. Inspect `providers.pump.code`, `providers.dex.code`, and each provider's `tokens` value separately. The automated equivalent is `backend/tests/test_discovery_fallback.py`.

## Deployment settings

- `DB_PATH=/var/data/hawk_snapshots.db` with a Render persistent disk mounted at `/var/data`.
- `HELIUS_API_KEY` optional, configured only in Render environment settings.
- `HAWK_CONTROL_TOKEN` required for manual journal mutation and forced auto-tick.
- `CORS_ORIGINS` set to the exact terminal origin when frontend and API are cross-origin.
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` only when Telegram alerts are intentionally enabled.
