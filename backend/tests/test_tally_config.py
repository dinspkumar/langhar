"""Tally config API tests (Phase 3)."""

from types import SimpleNamespace


def payload(**overrides):
    data = {"host": "192.168.1.10", "port": 9000, "company": "Acme Traders", "timeout_seconds": 15}
    data.update(overrides)
    return data


def test_tally_unconfigured_by_default(client):
    resp = client.get("/api/config/tally")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False
    assert body["host"] == "localhost"
    assert body["port"] == 9000
    assert body["configured_at"] is None
    assert client.get("/api/health").json()["tally_configured"] is False


def test_save_get_delete_tally_config(client):
    resp = client.post("/api/config/tally", json=payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["host"] == "192.168.1.10"
    assert body["company"] == "Acme Traders"
    assert body["configured_at"] is not None
    assert client.get("/api/health").json()["tally_configured"] is True

    client.post("/api/config/tally", json=payload(company="Other Co", port=9001))
    body = client.get("/api/config/tally").json()
    assert body["company"] == "Other Co" and body["port"] == 9001

    assert client.delete("/api/config/tally").status_code == 204
    assert client.get("/api/config/tally").json()["configured"] is False
    assert client.get("/api/health").json()["tally_configured"] is False


def test_tally_config_validation(client):
    assert client.post("/api/config/tally", json=payload(port=70000)).status_code == 422
    assert client.post("/api/config/tally", json=payload(host="")).status_code == 422
    assert client.post("/api/config/tally", json=payload(timeout_seconds=0)).status_code == 422


def test_tally_test_endpoint_uses_client_seam(client, monkeypatch):
    from app.api import tally_config as tally_api

    class FakeClient:
        def __init__(self, host, port, company, timeout_seconds):
            self.args = (host, port, company, timeout_seconds)

        def check_connection(self):
            return SimpleNamespace(
                ok=True,
                message="Connected to Tally Prime at http://192.168.1.10:9000 (company 'Acme Traders').",
                companies=["Acme Traders"],
                active_company="Acme Traders",
                latency_ms=12,
            )

    monkeypatch.setattr(tally_api, "_build_tally_client", lambda *a: FakeClient(*a))
    resp = client.post("/api/config/tally/test", json=payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["companies"] == ["Acme Traders"]
    assert body["active_company"] == "Acme Traders"
    assert body["latency_ms"] == 12
