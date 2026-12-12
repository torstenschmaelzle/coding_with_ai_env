import json

import httpx
import pytest

from env.llm.transport import BudgetExhausted, LLMError, OpenRouterTransport


def transport(handler, retries=3):
    return OpenRouterTransport("https://openrouter.test/api/v1", "sk-or-secret",
                               client=httpx.Client(transport=httpx.MockTransport(handler)),
                               retries=retries, sleep=lambda s: None)


def ok(text="{}"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}],
                                     "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


def sequence(*responses):
    """Handler that answers with the given responses (or raises given exceptions) in order."""
    queue = list(responses)

    def handler(request):
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return handler


def test_sends_openai_compatible_request_and_parses_usage():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})

    c = transport(handler).complete("deepseek/x", [{"role": "user", "content": "hi"}], 0, True)
    assert (c.text, c.prompt_tokens, c.completion_tokens) == ("{}", 7, 3)
    assert seen["auth"] == "Bearer sk-or-secret"
    assert seen["url"] == "https://openrouter.test/api/v1/chat/completions"
    assert seen["body"]["model"] == "deepseek/x" and seen["body"]["temperature"] == 0
    assert seen["body"]["response_format"] == {"type": "json_object"}


@pytest.mark.req("NFR-03")
def test_payment_required_means_budget_exhausted():
    t = transport(lambda r: httpx.Response(402, json={"error": {"message": "daily limit reached"}}))
    with pytest.raises(BudgetExhausted, match="daily limit"):
        t.complete("m", [], 0, False)


@pytest.mark.req("NFR-03")
def test_a_workspace_budget_403_is_a_budget_exhausted_too():
    """Live run 2026-12-02 (7th): OpenRouter answered 403 "Workspace daily budget of $10.00 exceeded"; it was treated
    as a passing error, every later call failed the same way and the round reported "no progress"."""
    msg = "Workspace daily budget of $10.00 exceeded. Contact your org admin."
    t = transport(lambda r: httpx.Response(403, json={"error": {"message": msg}}))
    with pytest.raises(BudgetExhausted, match="daily budget"):
        t.complete("m", [], 0, False)
    t = transport(lambda r: httpx.Response(403, json={"error": {"message": "model not allowed"}}), retries=0)
    with pytest.raises(LLMError) as e:
        t.complete("m", [], 0, False)
    assert not isinstance(e.value, BudgetExhausted), "another 403 stays an ordinary provider error"


@pytest.mark.req("ENV-05")
def test_other_errors_are_reported_without_the_key():
    t = transport(lambda r: httpx.Response(500, text="boom"), retries=0)
    with pytest.raises(LLMError) as e:
        t.complete("m", [], 0, False)
    assert "500" in str(e.value) and "sk-or-secret" not in str(e.value)


@pytest.mark.req("ENV-05", "NFR-03")
@pytest.mark.parametrize("hiccup", [httpx.Response(429, headers={"retry-after": "2"}, json={"error": {"message": "rate"}}),
                                    httpx.Response(503, text="busy"),
                                    httpx.ConnectTimeout("slow"),
                                    httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})])
def test_transient_failures_are_retried(hiccup):
    t = transport(sequence(hiccup, ok('{"a": 1}')))
    assert t.complete("m", [], 0, True).text == '{"a": 1}'
    assert t.retried == 1


@pytest.mark.req("ENV-05")
def test_retries_are_bounded_and_the_last_error_is_reported():
    t = transport(sequence(*[httpx.Response(503, text="busy")] * 4), retries=3)
    with pytest.raises(LLMError, match="503"):
        t.complete("m", [], 0, False)
    assert t.retried == 3


@pytest.mark.req("NFR-03")
def test_budget_exhausted_is_never_retried():
    t = transport(sequence(httpx.Response(402, json={"error": {"message": "credits"}}), ok()))
    with pytest.raises(BudgetExhausted):
        t.complete("m", [], 0, False)
    assert t.retried == 0


@pytest.mark.req("NFR-04")
@pytest.mark.parametrize("level,expected", [("off", {"enabled": False}), ("low", {"effort": "low"}), (None, None)])
def test_reasoning_level_is_sent_to_openrouter(level, expected):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok()
    transport(handler).complete("m", [], 0, True, level)
    assert seen.get("reasoning") == expected


@pytest.mark.req("ENV-05", "NFR-03")
def test_an_attempt_that_never_finishes_is_cut_off_at_its_deadline_and_retried():
    """Live run 2026-12-02: one call ran 24 minutes. httpx's timeout bounds only the gap between two bytes, and
    OpenRouter keeps a slow request alive with blank lines — so every attempt now has a total deadline."""
    now = [0.0]

    def clock():
        return now[0]

    def keep_alive():  # a blank line every 30 s, forever (well, for 20 minutes)
        for _ in range(40):
            now[0] += 30
            yield b"\n"

    answers = [httpx.Response(200, content=keep_alive()), ok('{"a": 1}')]
    t = OpenRouterTransport("https://openrouter.test/api/v1", "k", retries=3, sleep=lambda s: None, deadline=180,
                            clock=clock, client=httpx.Client(transport=httpx.MockTransport(lambda r: answers.pop(0))))
    c = t.complete("m", [], 0, True)
    assert c.text == '{"a": 1}' and t.retried == 1, "the stuck attempt was given up and the retry answered"
    assert now[0] <= 210, "given up after about 180 s, not after 20 minutes"


@pytest.mark.req("ENV-05", "NFR-03")
def test_every_attempt_failing_its_deadline_is_an_llm_error():
    now = [0.0]

    def endless():
        while True:
            now[0] += 60
            yield b" "

    t = OpenRouterTransport("https://openrouter.test/api/v1", "k", retries=1, sleep=lambda s: None, deadline=180,
                            clock=lambda: now[0],
                            client=httpx.Client(transport=httpx.MockTransport(
                                lambda r: httpx.Response(200, content=endless()))))
    with pytest.raises(LLMError, match="after 2 attempt"):
        t.complete("m", [], 0, True)


@pytest.mark.req("NFR-03")
def test_openrouter_is_asked_for_the_fastest_host_of_the_model():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok()

    transport(handler).complete("other/x", [], 0, True)
    assert seen["provider"] == {"sort": "throughput"}


@pytest.mark.req("NFR-03", "NFR-06")
def test_deepseek_goes_to_the_fastest_host_under_a_price_cap(monkeypatch):
    """"throughput" alone picked a host at $2.42 per M output tokens for a model listed at $0.20 (2026-12-05)."""
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok()

    transport(handler).complete("deepseek/x", [], 0, True)
    assert seen["provider"]["sort"] == "throughput"
    assert seen["provider"]["max_price"]["completion"] == 0.30
    assert seen["provider"]["preferred_min_throughput"] == {"p90": 50}, "hosts slow right now are skipped"
    assert seen["max_tokens"] == 64000, "an answer that reasons in a loop is cut off (a whole app still fits)"
    monkeypatch.setenv("ENV_OR_MAX_OUT", "0")  # no cap: the fastest host, whatever it costs
    transport(handler).complete("deepseek/x", [], 0, True)
    assert seen["provider"] == {"sort": "throughput"}


@pytest.mark.req("ENV-05")
def test_a_compressed_answer_is_read_once_and_decoded_once():
    """Live run 9 (2026-12-03): OpenRouter answers gzip; the deadline reader decoded it and then handed the decoded
    body on with `content-encoding: gzip`, so it was decoded twice — every call failed with DecodingError."""
    import gzip
    body = json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}],
                       "usage": {"prompt_tokens": 2, "completion_tokens": 3}}).encode()
    c = transport(lambda r: httpx.Response(200, headers={"content-encoding": "gzip"},
                                           content=gzip.compress(body))).complete("m", [], 0, True)
    assert (c.text, c.prompt_tokens, c.completion_tokens) == ('{"ok": true}', 2, 3)


@pytest.mark.req("ENV-05", "NFR-03")
def test_a_long_healthy_answer_arrives_on_the_first_attempt():
    """Live run 2026-12-11 (tic-tac-toe): a repair answer needed ~200 s; every attempt was cut at 180 s and started
    over, so it could never finish. Doubling the time per retry still wasted the first attempt of every long call;
    the default deadline now lies far above any healthy answer."""
    now = [0.0]

    def slow_answer():  # a healthy answer that takes 250 s to arrive
        for _ in range(25):
            now[0] += 10
            yield b" "
        yield b'{"choices": [{"message": {"content": "{\\"a\\": 1}"}}]}'

    def answer(request):
        return httpx.Response(200, content=slow_answer())

    t = OpenRouterTransport("https://openrouter.test/api/v1", "k", retries=3, sleep=lambda s: None,
                            clock=lambda: now[0], client=httpx.Client(transport=httpx.MockTransport(answer)))
    c = t.complete("m", [], 0, True)
    assert c.text == '{"a": 1}' and t.retried == 0


@pytest.mark.req("ENV-05", "NFR-03")
def test_a_healthy_long_answer_is_never_cut_off():
    """Tic-tac-toe 2026-12-11: answers of the critic and the DesignAgent ran past 180 s, were cut off and asked
    again — the round-2 critique took 17 minutes, the design change's code 11. The deadline only catches a call
    that hangs: 30 minutes for every attempt."""
    t = OpenRouterTransport("https://openrouter.test/api/v1", "k")
    assert [t._deadline_for(a) for a in range(4)] == [1800] * 4


def cut(text='{"summary": "No input JSON was provided"'):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "length"}],
                                     "usage": {"prompt_tokens": 1, "completion_tokens": 64000}})


@pytest.mark.req("ENV-05")
def test_an_answer_cut_off_at_the_output_cap_is_asked_once_more():
    """Departure board 2026-12-12: two repair answers ran to 64 000 tokens and were applied as "changed nothing"."""
    t = transport(sequence(cut(), ok('{"a": 1}')))
    done = t.complete("m", [], 0, True)
    assert done.text == '{"a": 1}'
    assert done.completion_tokens == 64001, "the cut-off answer was paid for: it counts toward the budget"
    t = transport(sequence(cut(), cut('{"b"'), ok()))
    assert t.complete("m", [], 0, True).text == '{"b"', "only once: a second cut-off answer takes the normal path"
