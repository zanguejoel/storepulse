import httpx
import pytest

from storepulse.http import ApiClient, ApiError


def client_for(responses: list, sleeps: list, max_retries: int = 3) -> ApiClient:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return ApiClient(
        "test", "https://api.test", {}, transport=httpx.MockTransport(handler), sleep=sleeps.append, max_retries=max_retries
    )


def test_429_waits_for_retry_after_then_succeeds():
    sleeps = []
    api = client_for([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={"ok": True})], sleeps)

    assert api.get_json("/x") == {"ok": True}
    assert sleeps == [7.0]
    assert api.retries == 1


def test_server_errors_back_off_exponentially():
    sleeps = []
    api = client_for([httpx.Response(503), httpx.Response(502), httpx.Response(200, json=[])], sleeps)

    api.get_json("/x")
    assert sleeps == [1.0, 2.0]


def test_gives_up_after_max_retries_with_the_status():
    sleeps = []
    api = client_for([httpx.Response(503)] * 4, sleeps, max_retries=3)

    with pytest.raises(ApiError) as exc:
        api.get_json("/x")
    assert exc.value.status == 503
    assert len(sleeps) == 3


def test_client_errors_fail_fast_with_a_readable_hint():
    sleeps = []
    api = client_for([httpx.Response(401, text="Invalid API key")], sleeps)

    with pytest.raises(ApiError, match="Check the token in .env"):
        api.get_json("/x")
    assert sleeps == []


def test_network_errors_are_retried():
    sleeps = []
    api = client_for([httpx.ConnectError("boom"), httpx.Response(200, json={"ok": 1})], sleeps)

    assert api.get_json("/x") == {"ok": 1}
    assert sleeps == [1.0]
