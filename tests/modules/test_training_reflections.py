from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.modules.training_reflections import service
from app.modules.training_reflections.schemas import ReflectionSave

CLIENT = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"


def _row(client_id, scores=None, stood_out=None, healthier=None):
    return SimpleNamespace(client_id=client_id, scores=scores or {}, stood_out=stood_out, healthier=healthier)


def test_save_accepts_known_statements_and_blanks_empty_text():
    data = ReflectionSave(client_id=CLIENT, scores={"s0": 0, "s11": 10}, stood_out="  ", healthier=" Trees ")
    assert data.scores == {"s0": 0, "s11": 10}
    assert data.stood_out is None
    assert data.healthier == "Trees"


@pytest.mark.parametrize(
    "payload",
    [
        {"client_id": CLIENT, "scores": {"s12": 5}},
        {"client_id": CLIENT, "scores": {"s0": 11}},
        {"client_id": CLIENT, "scores": {"s0": -1}},
        {"client_id": "short", "scores": {}},
        {"client_id": CLIENT, "stood_out": "x" * 1501},
        {"client_id": CLIENT, "name": "extra field"},
    ],
)
def test_save_rejects_bad_answers(payload):
    with pytest.raises(ValidationError):
        ReflectionSave(**payload)


def test_summary_averages_scores_and_keeps_mine_out_of_others():
    rows = [
        _row(CLIENT, {"s0": 10, "s1": 4}, stood_out="Meeting people"),
        _row("other-client-0000001", {"s0": 6}),
        _row("other-client-0000002", healthier="Fewer cars"),
        _row("never-answered-00003"),
    ]

    out = service.summarise(rows, CLIENT)

    assert out.count == 3
    assert out.averages == {"s0": 8.0, "s1": 4.0}
    assert out.others == [{"s0": 6}]
    assert out.mine.scores == {"s0": 10, "s1": 4}
    assert out.mine.stood_out == "Meeting people"


def test_summary_without_a_client_has_no_mine():
    out = service.summarise([_row(CLIENT, {"s0": 3})], None)
    assert out.mine is None
    assert out.others == [{"s0": 3}]
