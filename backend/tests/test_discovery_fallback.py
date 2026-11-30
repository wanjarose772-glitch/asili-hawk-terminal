import asyncio

from app.discovery import aggregator
from app.services.live_status import get_live_status, record_source


def test_pump_failure_keeps_dex_feed_and_reports_observed_http_status(monkeypatch):
    token = {"address": "D" * 40, "ticker": "DEX", "source": "dexscreener"}

    async def pump(*, limit):
        record_source("pump", ok=False, code=403, detail="http_403")
        return []

    async def dex(*, limit):
        record_source("dex", ok=True, code=200, detail="http_ok")
        return [token]

    async def gecko(*, limit):
        record_source("gecko", ok=True, code=200, detail="http_ok")
        return []

    monkeypatch.setattr(aggregator, "fetch_pumpfun_launches", pump)
    monkeypatch.setattr(aggregator, "discover_new_solana_pairs", dex)
    monkeypatch.setattr(aggregator, "fetch_gecko_new_pools", gecko)

    results = asyncio.run(aggregator.discover_opportunities(limit=10, enrich=False))

    assert [item["address"] for item in results] == [token["address"]]
    status = get_live_status()
    assert status["pump"]["code"] == 403
    assert status["dex"]["code"] == 200
    assert status["dex"]["tokens"] == 1
