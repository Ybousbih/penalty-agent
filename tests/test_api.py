import pytest

from agent.api import ApiFootball, PlanError, QuotaExhausted
from agent.notify import split_message
from tests.fake_api import FakeResponse


class Seq:
    def __init__(self, payloads):
        self.payloads, self.headers, self.n = list(payloads), {}, 0

    def get(self, url, params=None, timeout=None):
        self.n += 1
        return FakeResponse(self.payloads.pop(0), {"x-ratelimit-requests-remaining": "50"})


def api(payloads):
    return ApiFootball("k", session=Seq(payloads), sleep=lambda s: None, min_interval=0)


def test_plan_error():
    a = api([{"errors": {"plan": "Free plans do not have access to this season, try from 2022 to 2024."}}])
    with pytest.raises(PlanError):
        a.get("fixtures", league=39, season=2026)


def test_daily_quota():
    a = api([{"errors": {"requests": "You have reached the request limit for the day"}}])
    with pytest.raises(QuotaExhausted):
        a.get("fixtures", league=39, season=2026)
    with pytest.raises(QuotaExhausted):  # plus aucun appel ensuite
        a.get("leagues", id=39)


def test_rate_limit_retry():
    a = api([{"errors": {"rateLimit": "Too many requests"}}, {"errors": [], "response": [1, 2]}])
    assert a.get("leagues", id=1) == [1, 2]


def test_split_message():
    text = "\n\n".join(f"bloc {i} " + "x" * 500 for i in range(30))
    parts = split_message(text)
    assert len(parts) > 1 and all(len(p) <= 3800 for p in parts)
    assert "".join(parts).count("bloc") == 30
