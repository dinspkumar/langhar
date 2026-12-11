from pathlib import Path


def test_logs_when_file_missing(client, tmp_path, monkeypatch):
    data_dir = tmp_path / "empty-data"
    monkeypatch.setenv("LANGHAR_DATA_DIR", str(data_dir))
    # Point to a non-existent file by ensuring the log file is removed after lifespan startup.
    log_path = data_dir / "logs" / "langhar.log"
    if log_path.exists():
        log_path.unlink()

    resp = client.get("/api/logs")
    assert resp.status_code == 200
    body = resp.json()
    assert body["exists"] is False
    assert body["entries"] == []
    assert body["total_lines"] == 0

    dl = client.get("/api/logs/download")
    assert dl.status_code == 404


def test_logs_parsing_filtering_download_and_clear(client, tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LANGHAR_DATA_DIR", str(data_dir))
    log_path: Path = data_dir / "logs" / "langhar.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        "\n".join(
            [
                "2026-12-11 22:00:00,100 [INFO] langhar.sync: Sync started",
                "2026-12-11 22:00:01,200 [WARNING] langhar.tally.client: Tally slow response",
                "2026-12-11 22:00:02,300 [ERROR] langhar.sync: Failed to upsert voucher",
                "Traceback (most recent call last):",
                '  File "sync_engine.py", line 10, in run',
                "ValueError: bad payload",
                "2026-12-11 22:00:03,400 [INFO] langhar.sync: Sync finished",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    resp = client.get("/api/logs")
    assert resp.status_code == 200
    body = resp.json()
    assert body["exists"] is True
    assert body["total_lines"] == 7
    assert len(body["entries"]) == 4
    assert body["entries"][2]["level"] == "ERROR"
    assert "Traceback (most recent call last):" in body["entries"][2]["message"]
    assert "ValueError: bad payload" in body["entries"][2]["message"]

    err_only = client.get("/api/logs", params={"level": "ERROR"})
    assert err_only.status_code == 200
    assert len(err_only.json()["entries"]) == 1
    assert err_only.json()["entries"][0]["logger"] == "langhar.sync"

    warn_plus = client.get("/api/logs", params={"level": "WARNING"})
    assert warn_plus.status_code == 200
    assert [e["level"] for e in warn_plus.json()["entries"]] == ["WARNING", "ERROR"]

    searched = client.get("/api/logs", params={"q": "tally"})
    assert searched.status_code == 200
    assert len(searched.json()["entries"]) == 1
    assert searched.json()["entries"][0]["level"] == "WARNING"

    limited = client.get("/api/logs", params={"lines": 2})
    assert limited.status_code == 200
    assert len(limited.json()["entries"]) == 2

    dl = client.get("/api/logs/download")
    assert dl.status_code == 200
    assert "Failed to upsert voucher" in dl.text

    cleared = client.delete("/api/logs")
    assert cleared.status_code == 200
    assert cleared.json() == {"cleared": True}

    after = client.get("/api/logs")
    assert after.status_code == 200
    assert after.json()["entries"] == []
