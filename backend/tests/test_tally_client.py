"""TallyClient tests (Phase 3): URL, discovery, error mapping. No live Tally."""

import socket

import pytest

from app.tally.client import (
    TallyClient,
    TallyResponseError,
    decode_tally_response,
)


def envelope(inner: str) -> str:
    return f"<ENVELOPE><BODY><DATA><COLLECTION>{inner}</COLLECTION></DATA></BODY></ENVELOPE>"


def company_xml(*names: str) -> bytes:
    inner = "".join(f"<COMPANY><NAME>{n}</NAME></COMPANY>" for n in names)
    return envelope(inner).encode("utf-8")


def free_closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_url_normalization():
    assert TallyClient(host="localhost", port=9000).url == "http://localhost:9000"
    assert TallyClient(host="http://localhost", port=9000).url == "http://localhost:9000"
    assert TallyClient(host="http://192.168.1.5:9001", port=9000).url == "http://192.168.1.5:9001"
    assert TallyClient(host="", port=9000).url == "http://localhost:9000"


def test_unavailable_server_reports_friendly_message():
    client = TallyClient(host="127.0.0.1", port=free_closed_port(), timeout=2)
    assert client.is_available() is False
    outcome = client.check_connection()
    assert outcome.ok is False
    assert "Server mode" in outcome.message
    assert client.get_loaded_companies() == []


def _stub_client(payload: bytes, **kwargs):
    client = TallyClient(transport=lambda url, data, timeout: payload, **kwargs)
    client.is_available = lambda timeout=0.6: True  # skip the TCP probe in unit tests
    return client


def test_loaded_companies_and_single_active():
    client = _stub_client(company_xml("Acme Traders"))
    assert client.get_loaded_companies() == ["Acme Traders"]
    assert client.get_active_company() == "Acme Traders"
    outcome = client.check_connection()
    assert outcome.ok is True
    assert outcome.active_company == "Acme Traders"
    assert outcome.latency_ms is not None


def test_multiple_companies_without_config_is_not_ok():
    client = _stub_client(company_xml("Acme Traders", "Other Co"))
    assert client.get_active_company() is None
    outcome = client.check_connection()
    assert outcome.ok is False
    assert "multiple companies" in outcome.message.lower()
    assert outcome.companies == ["Acme Traders", "Other Co"]


def test_configured_company_mismatch_and_match():
    bad = _stub_client(company_xml("Acme Traders"), company="Other Co")
    outcome = bad.check_connection()
    assert outcome.ok is False
    assert "mismatch" in outcome.message.lower()

    good = _stub_client(company_xml("Acme Traders (2024-2025)"), company="Acme Traders")
    outcome = good.check_connection()
    assert outcome.ok is True
    assert outcome.active_company == "Acme Traders (2024-2025)"


def test_status_zero_raises_response_error_with_lineerror():
    payload = (
        b"<ENVELOPE><HEADER><STATUS>0</STATUS></HEADER><BODY>"
        b"<DESC><LINEERROR>Invalid collection name</LINEERROR></DESC></BODY></ENVELOPE>"
    )
    client = _stub_client(payload)
    with pytest.raises(TallyResponseError, match="Invalid collection name"):
        client.send_xml_request("<ENVELOPE/>")


def test_decode_utf16_response():
    xml = envelope("<COMPANY><NAME>Acme</NAME></COMPANY>")
    assert "Acme" in decode_tally_response(xml.encode("utf-16"))
    assert "Acme" in decode_tally_response(xml.encode("utf-8"))


def test_fetch_ledgers_uses_transport_and_parser():
    payload = envelope(
        "<LEDGER><NAME>Sales</NAME><GUID>g1</GUID><PARENT>Primary</PARENT>"
        "<OPENINGBALANCE>100</OPENINGBALANCE><OPENINGBALANCETYPE>Cr</OPENINGBALANCETYPE></LEDGER>"
    ).encode("utf-8")
    seen = {}

    def transport(url, data, timeout):
        seen["url"] = url
        seen["data"] = data.decode("utf-8")
        return payload

    client = TallyClient(host="localhost", port=9000, transport=transport)
    ledgers = client.fetch_ledgers()
    assert seen["url"] == "http://localhost:9000"
    assert "<ID>LangharLedgerCollection</ID>" in seen["data"]
    assert "<TYPE>Ledger</TYPE>" in seen["data"]
    assert ledgers[0]["name"] == "Sales"


def test_fetch_ledger_groups_queries_group_type():
    payload = envelope(
        "<GROUP><NAME>Sundry Debtors</NAME><GUID>g1</GUID><PARENT>Current Assets</PARENT></GROUP>"
    ).encode("utf-8")
    seen = {}

    def transport(url, data, timeout):
        seen["data"] = data.decode("utf-8")
        return payload

    client = TallyClient(host="localhost", port=9000, transport=transport)
    groups = client.fetch_ledger_groups()
    assert "<ID>LangharGroupCollection</ID>" in seen["data"]
    assert "<TYPE>Group</TYPE>" in seen["data"]
    assert groups[0]["name"] == "Sundry Debtors"
    assert groups[0]["parent_name"] == "Current Assets"


def test_check_connection_surfaces_timeout():
    def timeout_transport(url, data, timeout):
        raise TimeoutError("timed out")

    client = TallyClient(host="localhost", port=9000, timeout=5, transport=timeout_transport)
    client.is_available = lambda timeout=0.6: True
    outcome = client.check_connection()
    assert outcome.ok is False
    assert "timed out after 5 seconds" in outcome.message
