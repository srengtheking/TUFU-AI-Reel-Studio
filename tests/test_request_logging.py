import logging


def test_request_diagnostics_record_route_without_query_values(client, caplog):
    with caplog.at_level(logging.DEBUG, logger="tufu"):
        first = client.get("/api/health?diagnostic=private-query-value")
        second = client.get("/api/health")

    assert first.status_code == second.status_code == 200
    request_id = first.headers["X-Request-ID"]
    assert len(request_id) == 32 and request_id != second.headers["X-Request-ID"]
    records = [record.getMessage() for record in caplog.records if record.name == "tufu"]
    message = next(record for record in records if f"request id={request_id}" in record)
    assert "route=/api/health status=200 duration_ms=" in message
    assert "private-query-value" not in message
