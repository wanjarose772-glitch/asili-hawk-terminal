import asyncio

from app.discovery import aggregator
from app.intelligence import auto_journal
from app.services import hawk
from app.services.live_status import get_live_status, record_source
from fastapi.testclient import TestClient
from app.main import app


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


def test_pump_error_dex_and_gecko_tokens_survive_scoring_and_focus_radar(monkeypatch):
    tokens = [
        {"address": chr(65 + i) * 40, "ticker": f"ALT{i}", "name": f"Alt {i}",
         "market_cap": 25_000 + i * 2_000, "liquidity": None, "volume": None,
         "source": source, "stage": "graduated", "reply_count": 0}
        for i, source in enumerate(("dexscreener", "geckoterminal", "dexscreener"))
    ]

    async def pump(*, limit):
        record_source("pump", ok=False, code=530, detail="http_530")
        return []

    async def dex(*, limit):
        record_source("dex", ok=True, code=200, detail="http_ok")
        return [tokens[0], tokens[2]]

    async def gecko(*, limit):
        record_source("gecko", ok=True, code=200, detail="http_ok")
        return [tokens[1]]

    async def no_enrichment(*args, **kwargs):
        return {}

    monkeypatch.setattr(aggregator, "fetch_pumpfun_launches", pump)
    monkeypatch.setattr(aggregator, "discover_new_solana_pairs", dex)
    monkeypatch.setattr(aggregator, "fetch_gecko_new_pools", gecko)
    monkeypatch.setattr(aggregator, "enrich_token", no_enrichment)
    monkeypatch.setattr(aggregator, "enrich_holders", no_enrichment)
    monkeypatch.setattr(aggregator, "enrich_tx_intel", no_enrichment)
    monkeypatch.setattr(auto_journal, "auto_journal_tick", no_enrichment)
    monkeypatch.setattr(hawk, "scan_and_alert", no_enrichment)
    hawk._cache.clear()
    try:
        client = TestClient(app)
        feed = client.get("/api/hawk?limit=5")
        stats = client.get("/api/stats")
        radar = client.get("/api/radar/focus")
    finally:
        hawk._cache.clear()

    assert feed.status_code == 200
    assert feed.json()["count"] == 3
    assert stats.status_code == 200 and stats.json()["total"] == 3
    assert radar.status_code == 200
    assert radar.json()["count"] > 0
    assert {row["source"] for row in radar.json()["results"]} <= {"dexscreener", "geckoterminal"}
    health = client.get("/api/health").json()
    assert health["last_discover_n"] == 3
    assert health["scored_n"] == 3
