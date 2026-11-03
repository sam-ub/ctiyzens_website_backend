import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.exceptions import NotFoundError, ServiceUnavailableError
from app.modules.ai_assistant import agent, llm, tools
from app.modules.ai_assistant.schemas import CardKind, ChatMessage, ChatRequest
from app.modules.ai_assistant.tools import ToolContext, ToolInputError, run_tool
from app.modules.ai_assistant.tools import runs as runs_tools
from app.modules.aircast_sessions.schemas import SessionCityOut

USER = SimpleNamespace(id=7, first_name="Ada", last_name="Obi", hub_id=None)


def _call(name: str, arguments: dict, call_id: str = "call_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class ScriptedModel:
    """Stands in for llm.complete: returns the scripted messages in order."""

    def __init__(self, *turns: dict):
        self.turns = list(turns)
        self.seen: list[list[dict]] = []
        self.kwargs: list[dict] = []

    async def __call__(self, messages, tool_list, **kwargs):
        self.seen.append([dict(message) for message in messages])
        self.kwargs.append(kwargs)
        return self.turns.pop(0)


class FakeDb:
    def __init__(self):
        self.rolled_back = False

    async def get(self, model, key):
        return None

    async def rollback(self):
        self.rolled_back = True


@pytest.fixture
def cities(monkeypatch):
    async def list_cities(db):
        return [SessionCityOut(key="lagos", label="Lagos", sessions=412)]

    # The agent and the coverage tool share this one service module.
    monkeypatch.setattr(agent.sessions_service, "list_cities", list_cities)


@pytest.fixture
def existing(monkeypatch):
    """Runs 29 and 31 and session 1975284 exist; nothing else does."""

    async def fake_existing(db, column, ids):
        known = {29, 31} if column.key == "id" and column.table.name == "runs" else {1975284}
        return ids & known

    monkeypatch.setattr(agent, "_existing", fake_existing)


@pytest.mark.asyncio
async def test_runs_tools_then_replies_with_checked_cards(monkeypatch, cities, existing) -> None:
    model = ScriptedModel(
        {"tool_calls": [_call("data_coverage", {})]},
        {
            "tool_calls": [
                _call(
                    "reply",
                    {
                        "message": "Lagos has the most data: 412 sessions.",
                        "cards": [
                            {"kind": "run", "ids": [29], "label": "Unilag run"},
                            {"kind": "run", "ids": [999], "label": "Made-up run"},
                            {"kind": "compare_runs", "ids": [29], "label": "Too few to compare"},
                            {"kind": "compare_runs", "ids": [29, 31], "label": "Two runs"},
                            {"kind": "session", "ids": [1975284], "label": "A session"},
                            {"kind": "hotspot", "ids": [1], "label": "Unknown kind"},
                        ],
                        "suggestions": ["Mornings in Lagos?", "Mornings in Lagos?", "  ", "Latest runs"],
                    },
                    "call_2",
                )
            ]
        },
    )
    monkeypatch.setattr(llm, "complete", model)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="What do we have?"))

    assert reply.message == "Lagos has the most data: 412 sessions."
    assert reply.steps == ["Checked which cities have data"]
    assert [(card.kind, card.ids) for card in reply.cards] == [
        (CardKind.RUN, [29]),
        (CardKind.COMPARE_RUNS, [29, 31]),
        (CardKind.SESSION, [1975284]),
    ]
    assert reply.suggestions == ["Mornings in Lagos?", "Latest runs"]
    # The tool result went back to the model before it replied.
    tool_message = model.seen[1][-1]
    assert tool_message["role"] == "tool"
    assert json.loads(tool_message["content"]) == {"cities": [{"city": "Lagos", "sessions": 412}]}


@pytest.mark.asyncio
async def test_history_and_context_reach_the_model(monkeypatch) -> None:
    model = ScriptedModel({"tool_calls": [_call("reply", {"message": "Hello"})]})
    monkeypatch.setattr(llm, "complete", model)

    await agent.chat(
        FakeDb(),
        USER,
        ChatRequest(
            message="And in the evening?",
            history=[
                ChatMessage(role="user", content="Mornings in Ikeja?"),
                ChatMessage(role="assistant", content="Mornings averaged 38."),
            ],
        ),
    )

    sent = model.seen[0]
    assert sent[0]["role"] == "system"
    assert "Ada Obi" in sent[0]["content"]
    assert [message["role"] for message in sent[1:]] == ["user", "assistant", "user"]
    assert sent[-1]["content"] == "And in the evening?"


@pytest.mark.asyncio
async def test_a_text_answer_is_put_into_a_reply_with_cards(monkeypatch, existing) -> None:
    answer = "**Lagos marathon runs** in 2025: November averaged 71.5 µg/m³."
    model = ScriptedModel(
        {"content": answer},
        {
            "tool_calls": [
                _call(
                    "reply",
                    {
                        "message": "Lagos marathon runs in 2025: November averaged 71.5 µg/m³.",
                        "cards": [{"kind": "run", "ids": [29], "label": "November marathon"}],
                        "suggestions": ["Compare November and October"],
                    },
                )
            ]
        },
    )
    monkeypatch.setattr(llm, "complete", model)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="Marathon data in Lagos for 2025"))

    assert reply.message == "Lagos marathon runs in 2025: November averaged 71.5 µg/m³."
    assert [card.ids for card in reply.cards] == [[29]]
    assert reply.suggestions == ["Compare November and October"]
    # The second call only offers reply, and requires it.
    assert model.kwargs[1] == {"require": "reply"}
    assert model.seen[1][-2] == {"role": "assistant", "content": answer}
    assert model.seen[1][-1] == {"role": "system", "content": agent.DELIVER}


@pytest.mark.asyncio
async def test_a_text_answer_stands_alone_if_it_cannot_become_a_reply(monkeypatch) -> None:
    monkeypatch.setattr(
        llm,
        "complete",
        ScriptedModel({"content": "## Lagos\n**Nine** marathon runs."}, {"content": "still text"}),
    )

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="hi"))

    assert reply.message == "Lagos\nNine marathon runs."
    assert reply.cards == []


@pytest.mark.asyncio
async def test_the_last_turn_must_be_a_reply(monkeypatch, cities) -> None:
    turns = [{"tool_calls": [_call("data_coverage", {})]}] * (agent.MAX_TURNS - 1)
    model = ScriptedModel(*turns, {"tool_calls": [_call("reply", {"message": "Here is what I found."})]})
    monkeypatch.setattr(llm, "complete", model)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="Marathon data in Lagos for 2025"))

    assert reply.message == "Here is what I found."
    assert len(reply.steps) == agent.MAX_TURNS - 1
    assert [kwargs.get("require") for kwargs in model.kwargs] == [None] * (agent.MAX_TURNS - 1) + ["reply"]
    assert model.seen[-1][-1] == {"role": "system", "content": agent.WRAP_UP}


@pytest.mark.asyncio
async def test_gives_up_if_the_model_still_will_not_reply(monkeypatch, cities) -> None:
    looping = ScriptedModel(*[{"tool_calls": [_call("data_coverage", {})]}] * agent.MAX_TURNS)
    monkeypatch.setattr(llm, "complete", looping)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="loop"))

    assert reply.message == agent.GAVE_UP


@pytest.mark.asyncio
async def test_tool_problems_go_back_to_the_model_as_errors(monkeypatch) -> None:
    db = FakeDb()
    context = ToolContext(db=db, user=USER)

    result, step = await run_tool(context, "no_such_tool", {})
    assert "no tool" in result["error"] and step is None

    result, _ = await run_tool(context, "find_place", {})
    assert result == {"error": "name is required."}

    async def not_found(db, run_id):
        raise NotFoundError("Run not found.")

    monkeypatch.setattr(runs_tools.runs_service, "get_brief_facts", not_found)
    result, _ = await run_tool(context, "run_summary", {"run_id": 5})
    assert result == {"error": "Run not found."}

    async def broken(db, run_id):
        raise RuntimeError("connection reset")

    monkeypatch.setattr(runs_tools.runs_service, "get_brief_facts", broken)
    result, _ = await run_tool(context, "run_summary", {"run_id": 5})
    assert result["error"].startswith("That lookup failed")
    assert db.rolled_back


def test_tool_input_errors_are_value_errors() -> None:
    assert issubclass(ToolInputError, ValueError)


def test_every_tool_has_a_unique_name_and_an_object_schema() -> None:
    specs = [*tools.tool_specs(), agent.REPLY_SPEC]
    names = [spec["function"]["name"] for spec in specs]

    assert len(names) == len(set(names))
    assert set(names) == {
        "data_coverage",
        "find_place",
        "place_data",
        "search_sessions",
        "list_in_place",
        "search_runs",
        "run_summary",
        "reply",
    }
    for spec in specs:
        assert spec["type"] == "function"
        assert spec["function"]["parameters"]["type"] == "object"


@pytest.mark.asyncio
async def test_starter_uses_the_busiest_city_without_a_hub(cities) -> None:
    starter = await agent.starter(FakeDb(), USER)

    assert starter.city == "Lagos"
    assert len(starter.cards) == 4
    assert all("Lagos" in card.prompt for card in starter.cards)


@pytest.mark.asyncio
async def test_llm_lets_the_model_choose_and_reports_failures(monkeypatch) -> None:
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "test-key")
    bodies = []

    def ok(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok)) as client:
        message = await llm.complete([{"role": "user", "content": "hi"}], [agent.REPLY_SPEC], client=client)

    assert message == {"content": "hi"}
    assert bodies[0]["tool_choice"] == "auto"
    assert bodies[0]["tools"][0]["function"]["name"] == "reply"

    def rejected(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "bad"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(rejected)) as client:
        with pytest.raises(ServiceUnavailableError):
            await llm.complete([{"role": "user", "content": "hi"}], [], client=client)


TOOL_USE_FAILED_BODY = {
    "error": {
        "message": "Tool choice is required, but model did not call a tool",
        "type": "invalid_request_error",
        "code": "tool_use_failed",
        "failed_generation": "Lagos marathon runs in 2025 show a wide range...",
    }
}

PARSE_FAILED_BODY = {
    "error": {
        "message": "Parsing failed. The model generated output that could not be parsed.",
        "type": "invalid_request_error",
        "code": "output_parse_failed",
        "failed_generation": "User asks about marathon data. Let's craft answer...",
    }
}


@pytest.mark.asyncio
async def test_llm_retries_when_groq_cannot_parse_the_model_output(monkeypatch) -> None:
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "test-key")
    bodies = []

    def flaky(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(400, json=TOOL_USE_FAILED_BODY)
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [_call("reply", {"message": "ok"})]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(flaky)) as client:
        message = await llm.complete([{"role": "user", "content": "hi"}], [agent.REPLY_SPEC], client=client)

    assert message["tool_calls"][0]["function"]["name"] == "reply"
    assert [body["tool_choice"] for body in bodies] == ["auto", "auto"]


@pytest.mark.asyncio
async def test_llm_lets_the_model_answer_in_text_on_the_last_try(monkeypatch) -> None:
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "test-key")
    bodies = []

    def stubborn(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if bodies[-1]["tool_choice"] != "auto":
            return httpx.Response(400, json=TOOL_USE_FAILED_BODY)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Nine marathon runs in 2025."}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(stubborn)) as client:
        message = await llm.complete(
            [{"role": "user", "content": "hi"}], [agent.REPLY_SPEC], require="reply", client=client
        )

    assert message == {"content": "Nine marathon runs in 2025."}
    named = {"type": "function", "function": {"name": "reply"}}
    assert [body["tool_choice"] for body in bodies] == [named, named, "auto"]


@pytest.mark.asyncio
async def test_llm_gives_up_when_every_try_fails_to_parse(monkeypatch) -> None:
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "test-key")

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=PARSE_FAILED_BODY)

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as client:
        with pytest.raises(ServiceUnavailableError):
            await llm.complete([{"role": "user", "content": "hi"}], [], client=client)


@pytest.mark.asyncio
async def test_llm_can_require_one_named_tool(monkeypatch) -> None:
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "test-key")
    bodies = []

    def ok(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [_call("reply", {"message": "ok"})]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok)) as client:
        await llm.complete([{"role": "user", "content": "hi"}], [agent.REPLY_SPEC], require="reply", client=client)

    assert bodies[0]["tool_choice"] == {"type": "function", "function": {"name": "reply"}}


@pytest.mark.asyncio
async def test_search_runs_filters_by_keyword_and_adds_pm25(monkeypatch) -> None:
    import datetime

    from app.modules.ai_assistant.tools import runs as runs_module

    def run(run_id, name, date, city="Lagos"):
        return SimpleNamespace(
            id=run_id,
            run_name=name,
            run_description=None,
            date=date,
            city=city,
            hub_name="Lagos Cityzens Hub",
            participant_count=40,
        )

    async def list_runs(db, filters):
        return [
            run(45, "Lagos City Marathon", datetime.date(2025, 2, 8)),
            run(44, "Yaba morning walk", datetime.date(2025, 3, 1)),
            run(43, "Nairobi Marathon", datetime.date(2025, 10, 26), city="Nairobi"),
        ]

    async def session_pm25(db, run_ids):
        return {45: (3, 41.2)}

    monkeypatch.setattr(runs_module.runs_service, "list_runs", list_runs)
    monkeypatch.setattr(runs_module, "_session_pm25", session_pm25)

    result, step = await runs_module.search_runs(
        ToolContext(db=FakeDb(), user=USER), {"city": "lagos", "keyword": "Marathon"}
    )

    assert [item["run_id"] for item in result["newest_runs"]] == [45]
    assert result["newest_runs"][0]["pm2_5_quick_average"] == 41.2
    assert result["newest_runs"][0]["sessions_with_data"] == 3
    assert step == "Searched runs in Lagos matching “marathon”"


def _place_session(session_id, *, run_id, day, mean):
    import datetime

    from app.modules.places.schemas import PlaceSessionOut

    return PlaceSessionOut(
        session_id=session_id,
        title=f"Session {session_id}",
        start_time_local=datetime.datetime(2026, 9, day, 7, 30),
        time_of_day="morning",
        sensor_package_name="AirBeam3:94e686f5c338",
        run_id=run_id,
        run_name=f"Run {run_id}" if run_id else None,
        readings_inside=100,
        pm2_5_mean=mean,
        pm2_5_max=mean * 2,
        share_above_who=0.5,
    )


@pytest.fixture
def lagos_island(monkeypatch):
    from app.modules.ai_assistant.tools import places as places_tools

    # Newest first, as place_data returns them: 40 sessions over 3 runs + personal ones.
    sessions = [
        _place_session(1000 + i, run_id=(29, 31, 33, None)[i % 4], day=28 - (i % 28), mean=20.0 + i)
        for i in range(40)
    ]
    data = SimpleNamespace(
        place=SimpleNamespace(id=12, name="Lagos Island", radius_m=None),
        sessions=sessions,
        total_sessions=len(sessions),
        summary=SimpleNamespace(personal_sessions=10),
    )
    calls = []

    async def place_data(db, place_id, **kwargs):
        calls.append(kwargs)
        return data

    monkeypatch.setattr(places_tools.places_service, "place_data", place_data)
    return places_tools, calls


@pytest.mark.asyncio
async def test_list_in_place_pages_through_every_session(lagos_island) -> None:
    places_tools, calls = lagos_island
    context = ToolContext(db=FakeDb(), user=USER)

    first, step = await places_tools.list_in_place(context, {"place_id": 12, "what": "sessions"})
    second, _ = await places_tools.list_in_place(context, {"place_id": 12, "what": "sessions", "offset": 30})

    assert first["total"] == 40 and len(first["sessions"]) == 30 and first["more"] is True
    assert len(second["sessions"]) == 10 and second["more"] is False
    assert second["sessions"][0]["session_id"] == 1030
    assert step == "Listed the sessions inside Lagos Island"
    # Every session is fetched, not the 50 the HTTP endpoint defaults to.
    assert calls[0]["sessions_limit"] == places_tools.ALL_SESSIONS


@pytest.mark.asyncio
async def test_list_in_place_groups_runs_from_their_sessions(lagos_island) -> None:
    places_tools, _ = lagos_island

    result, _ = await places_tools.list_in_place(
        ToolContext(db=FakeDb(), user=USER), {"place_id": 12, "what": "runs"}
    )

    assert result["total"] == 3
    assert {run["run_id"] for run in result["runs"]} == {29, 31, 33}
    assert all(run["sessions_inside"] == 10 for run in result["runs"])
    assert result["personal_sessions"] == 10
    dates = [run["date"] for run in result["runs"]]
    assert dates == sorted(dates, reverse=True)


@pytest.mark.asyncio
async def test_list_in_place_rejects_an_unknown_kind(lagos_island) -> None:
    result, _ = await run_tool(ToolContext(db=FakeDb(), user=USER), "list_in_place", {"place_id": 12, "what": "photos"})

    assert result == {"error": "what is sessions or runs."}


@pytest.mark.asyncio
async def test_numbered_items_keep_their_order_and_drop_bad_rows(monkeypatch, existing) -> None:
    model = ScriptedModel(
        {
            "tool_calls": [
                _call(
                    "reply",
                    {
                        "message": "Nine marathon runs in 2025; refer to them by number.",
                        "items": [
                            {"kind": "run", "id": 31, "label": "16 Nov 2025 · November marathon", "detail": "106.5 µg/m³"},
                            {"kind": "run", "id": 999, "label": "Made-up run"},
                            {"kind": "run", "id": 29, "label": "01 Oct 2025 · October marathon"},
                            {"kind": "run", "id": 31, "label": "Duplicate of the first"},
                            {"kind": "photo", "id": 1, "label": "Unknown kind"},
                            {"kind": "session", "id": 1975284, "label": "11 Jan 2025 · Pre marathon run"},
                            {"kind": "run", "id": 29, "label": ""},
                        ],
                    },
                )
            ]
        },
    )
    monkeypatch.setattr(llm, "complete", model)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="All marathons in Lagos last year"))

    assert [(item.kind.value, item.id) for item in reply.items] == [
        ("run", 31),
        ("run", 29),
        ("session", 1975284),
    ]
    assert reply.items[0].detail == "106.5 µg/m³"
    assert reply.items[1].detail is None


@pytest.mark.asyncio
async def test_an_earlier_numbered_list_reaches_the_model_with_its_ids(monkeypatch) -> None:
    from app.modules.ai_assistant.schemas import ChatListItem

    model = ScriptedModel({"tool_calls": [_call("reply", {"message": "Comparing 1 and 2."})]})
    monkeypatch.setattr(llm, "complete", model)

    await agent.chat(
        FakeDb(),
        USER,
        ChatRequest(
            message="compare 1 and 2",
            history=[
                ChatMessage(role="user", content="All marathons in Lagos last year"),
                ChatMessage(
                    role="assistant",
                    content="Nine marathon runs.",
                    items=[
                        ChatListItem(kind="run", id=45, label="16 Nov 2025 · November marathon"),
                        ChatListItem(kind="run", id=42, label="01 Oct 2025 · October marathon"),
                    ],
                ),
            ],
        ),
    )

    earlier = model.seen[0][2]
    assert earlier["role"] == "assistant"
    assert earlier["content"] == (
        "Nine marathon runs.\n\nNumbered list shown with this reply:\n"
        "1. run 45: 16 Nov 2025 · November marathon\n"
        "2. run 42: 01 Oct 2025 · October marathon"
    )


@pytest.mark.asyncio
async def test_a_comparison_of_more_than_four_never_becomes_a_card(monkeypatch, existing) -> None:
    model = ScriptedModel(
        {
            "tool_calls": [
                _call(
                    "reply",
                    {
                        "message": "I can compare up to 4 at a time.",
                        "cards": [{"kind": "compare_runs", "ids": [29, 31, 33, 35, 37], "label": "All five"}],
                        "suggestions": ["Compare 1 to 4"],
                    },
                )
            ]
        },
    )
    monkeypatch.setattr(llm, "complete", model)

    reply = await agent.chat(FakeDb(), USER, ChatRequest(message="compare all 9"))

    assert reply.cards == []
    assert reply.suggestions == ["Compare 1 to 4"]


def test_the_prompt_states_the_comparison_limit() -> None:
    from app.modules.ai_assistant.prompts import SYSTEM_PROMPT

    assert "I can compare up to 4 at a time" in SYSTEM_PROMPT
    assert "compare 1 to 4" in SYSTEM_PROMPT
