"""The backend's two routes to the agent, with stand-ins for both."""

import io
import json

import httpx
import pytest
from botocore import exceptions as aws

from backend import agent_service
from backend.agent_service import NoAnswer, NotTaken
from backend.tests.sign_in import API_KEY

ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/agent"
ENDPOINT = {"endpoint_url": "https://runtime.test"}
FAILED = aws.ClientError(
    {"Error": {"Code": "RuntimeClientError", "Message": "it broke"}},
    "InvokeAgentRuntime",
)


class Laptop:
    """The agent at its address."""

    def __init__(self, monkeypatch):
        monkeypatch.setenv("UNDERCOVER_API_KEY", API_KEY)
        monkeypatch.delenv("UNDERCOVER_AGENT", raising=False)
        monkeypatch.delenv("UNDERCOVER_AGENT_RUNTIME", raising=False)
        monkeypatch.setattr(agent_service.httpx, "post", self.post)
        self.sent, self.answer = [], {"accepted": True}

    def post(self, url, json, headers, timeout):
        self.sent.append({"url": url, "payload": json, **headers, "timeout": timeout})
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, httpx.Response):
            return self.answer
        return httpx.Response(200, json=self.answer)


class Runtime:
    """The agent on AgentCore Runtime."""

    def __init__(self, monkeypatch):
        monkeypatch.setenv("UNDERCOVER_AGENT_RUNTIME", ARN)
        monkeypatch.setattr(agent_service, "runtime", lambda: self)
        self.sent, self.answer = [], {"accepted": True}

    def invoke_agent_runtime(self, **asked):
        self.sent.append({**asked, "payload": json.loads(asked["payload"])})
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, dict):
            return {"response": io.BytesIO(json.dumps(self.answer).encode())}
        return {"response": self.answer}


class CutOff:
    def read(self):
        raise aws.IncompleteReadError(actual_bytes=3, expected_bytes=20)


@pytest.fixture
def laptop(monkeypatch):
    return Laptop(monkeypatch)


@pytest.fixture
def runtime(monkeypatch):
    return Runtime(monkeypatch)


@pytest.fixture(params=["laptop", "runtime"])
def either(request):
    return request.getfixturevalue(request.param)


def test_the_laptop_route_carries_the_key(laptop):
    agent_service.ask("resume_claim", claim_id="CLM-1001")
    assert laptop.sent == [
        {
            "url": "http://127.0.0.1:8080/invocations",
            "payload": {"operation": "resume_claim", "claim_id": "CLM-1001"},
            "Authorization": f"Bearer {API_KEY}",
            "timeout": 10,
        }
    ]


def test_each_request_to_runtime_has_a_session_of_its_own(runtime):
    for _ in range(2):
        agent_service.ask("resume_claim", claim_id="CLM-1001")
    assert {sent["agentRuntimeArn"] for sent in runtime.sent} == {ARN}
    payload = {"operation": "resume_claim", "claim_id": "CLM-1001"}
    assert [sent["payload"] for sent in runtime.sent] == [payload] * 2
    sessions = {sent["runtimeSessionId"] for sent in runtime.sent}
    assert len(sessions) == 2
    assert all(len(session) >= 33 for session in sessions)


def test_a_call_to_runtime_is_tried_once(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    agent_service.runtime.cache_clear()
    config = agent_service.runtime().meta.config
    agent_service.runtime.cache_clear()
    assert config.retries["total_max_attempts"] == 1
    assert (config.connect_timeout, config.read_timeout) == (5, 20)


def test_a_refusal_is_passed_on(either):
    either.answer = {"refused": "A dispatch is running"}
    with pytest.raises(NotTaken) as refused:
        agent_service.ask("health")
    assert (refused.value.status_code, refused.value.detail) == (
        409,
        "A dispatch is running",
    )


@pytest.mark.parametrize(
    ("route", "answer", "status"),
    [
        ("laptop", httpx.ConnectError("refused"), 503),
        ("laptop", httpx.ConnectTimeout("slow"), 503),
        ("laptop", httpx.Response(500, json={"error": "it broke"}), 502),
        ("runtime", aws.EndpointConnectionError(**ENDPOINT), 503),
        ("runtime", aws.ConnectTimeoutError(**ENDPOINT), 503),
        ("runtime", aws.NoCredentialsError(), 503),
        ("runtime", FAILED, 502),
    ],
)
def test_work_the_agent_cannot_have_taken(request, route, answer, status):
    request.getfixturevalue(route).answer = answer
    with pytest.raises(NotTaken) as failed:
        agent_service.ask("health")
    assert failed.value.status_code == status


@pytest.mark.parametrize(
    ("route", "answer"),
    [
        ("laptop", httpx.ReadTimeout("slow")),
        ("laptop", httpx.RemoteProtocolError("cut off")),
        ("laptop", httpx.Response(200, text='{"accep')),
        ("runtime", aws.ReadTimeoutError(**ENDPOINT)),
        ("runtime", aws.ConnectionClosedError(**ENDPOINT)),
        ("runtime", CutOff()),
        ("runtime", io.BytesIO(b'{"accep')),
    ],
)
def test_work_the_agent_may_have_taken(request, route, answer):
    request.getfixturevalue(route).answer = answer
    with pytest.raises(NoAnswer, match="Reload the page"):
        agent_service.ask("health")


def test_telling_the_agent_never_fails(either, caplog):
    either.answer = {"refused": "It isn't paused"}
    agent_service.tell("resume_claim", claim_id="CLM-1001")
    assert "The agent did not hear resume_claim: It isn't paused" in caplog.text
