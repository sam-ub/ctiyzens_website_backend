import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from app.core.deps import get_db
from app.core.exceptions import NotFoundError, ServiceUnavailableError
from app.modules.ai_assistant import llm
from app.modules.detty_december import areas, chat, insight, observations, report
from app.modules.detty_december.dataset import (
    YEARS,
    Grid,
    Site,
    area_stats,
    cells_inside,
    get_dataset,
)
from app.modules.detty_december.ratelimit import Limiter, TooManyRequestsError
from app.modules.detty_december.schemas import AreaQuery, ChatRequest
from app.modules.scoping.schemas import ScopingObservationOut, ScopingObservationsOut

DATA = get_dataset()


def _call(name, arguments, call_id="c1"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


class ScriptedModel:
    def __init__(self, *turns):
        self.turns = list(turns)
        self.seen = []

    async def __call__(self, messages, tools, **kwargs):
        self.seen.append([dict(m) for m in messages])
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn


# ------------------------------------------------------------------ dataset


def test_lagos_means_match_the_source_files_statistics():
    # .aux.xml means written by the data team's GIS for LST 2000 and 2025.
    assert DATA.lst.lagos[0]["mean"] == pytest.approx(34.132228989669, abs=0.005)
    assert DATA.lst.lagos[-1]["mean"] == pytest.approx(32.609589524697, abs=0.005)
    assert DATA.air.lagos[-1]["mean"] == pytest.approx(26.915891314348, abs=0.001)


def test_lst_is_kept_on_its_original_30_m_grid():
    assert DATA.lst.crs == "EPSG:26331"
    assert DATA.lst.cell_size == 30.0
    assert DATA.lst.shape == (1204, 6078)
    assert DATA.lst.years == YEARS


def test_dataset_has_the_20_lagos_lgas_and_flags_three_unusual_sites():
    assert len(DATA.lgas) == 20
    assert {"ikeja", "eti-osa", "epe", "ifako-ijaiye"} <= set(DATA.lgas)
    assert sorted(s.name for s in DATA.sites.values() if s.unusual) == [
        "Iju Redline Train station",
        "MMIA Ewu Bus Terminal",
        "Ojota Bus Terminal",
    ]


def _toy_grid(values):
    data = np.array(values, dtype=np.int16)[None, ...]
    return Grid(
        key="toy",
        years=(2025,),
        data=data,
        transform=(1.0, 0.0, 0.0, 0.0, -1.0, 3.0),
        crs="EPSG:4326",
        scale=100,
        nodata=-32768,
    )


def test_area_stats_reads_only_cells_whose_centres_are_inside():
    grid = _toy_grid([[3000, 3100, 3200], [3300, -32768, 3500], [3600, 3700, 3800]])
    cells = cells_inside(grid, box(0.0, 1.0, 2.0, 3.0))  # top-left 2x2 block
    stats = area_stats(grid, cells)[0]
    assert stats["cells"] == 3  # one of the four is nodata
    assert stats["mean"] == pytest.approx((30 + 31 + 33) / 3)
    assert stats["coverage"] == pytest.approx(0.75)
    assert stats["max"] == pytest.approx(33.0)


def test_a_shape_smaller_than_a_cell_uses_the_cell_under_it():
    grid = _toy_grid([[3000, 3100, 3200], [3300, 3400, 3500], [3600, 3700, 3800]])
    cells = cells_inside(grid, box(1.6, 1.6, 1.7, 1.7))
    assert cells.fallback
    assert area_stats(grid, cells)[0]["mean"] == pytest.approx(34.0)


# ------------------------------------------------------------------ areas


def test_resolve_lga_place_and_site():
    assert areas.resolve(DATA, AreaQuery(lga="ikeja")).name == "Ikeja"
    place = next(iter(DATA.places.values()))
    circle = areas.resolve(DATA, AreaQuery(place=place.id, radius_m=1000))
    assert DATA.area_km2(circle.geometry) == pytest.approx(3.14, abs=0.05)
    assert areas.resolve(DATA, AreaQuery(site="omole-estate")).name == "Omole Estate"


def test_resolve_rejects_unknown_outside_and_huge_areas():
    with pytest.raises(NotFoundError):
        areas.resolve(DATA, AreaQuery(lga="nowhere"))
    with pytest.raises(areas.AreaError, match="outside Lagos"):
        areas.resolve(DATA, AreaQuery(geometry=mapping(box(7.0, 9.0, 7.1, 9.1))))
    with pytest.raises(areas.AreaError, match="km²"):
        areas.resolve(DATA, AreaQuery(geometry=mapping(box(2.0, 6.0, 4.5, 7.5))))
    with pytest.raises(areas.AreaError, match="Polygon"):
        areas.resolve(DATA, AreaQuery(geometry={"type": "Point", "coordinates": [3.3, 6.5]}))


def test_area_query_needs_exactly_one_choice():
    with pytest.raises(ValueError):
        AreaQuery()
    with pytest.raises(ValueError):
        AreaQuery(lga="ikeja", site="omole-estate")


@pytest.mark.asyncio
async def test_search_finds_lgas_and_sites_locally(monkeypatch):
    asked = []

    async def no_osm(query, **kwargs):
        asked.append(query)
        return []

    monkeypatch.setattr(areas.nominatim, "search", no_osm)
    areas._osm_cache.clear()
    results = await areas.search(DATA, "oshodi")
    kinds = {(r.kind, r.name) for r in results}
    assert ("lga", "Oshodi-Isolo") in kinds
    assert ("site", "Oshodi Bus Terminal 3") in kinds
    assert asked == ["oshodi, Lagos"]  # under three local hits: OpenStreetMap is asked too
    assert (await areas.search(DATA, "ikej"))[0].name == "Ikeja"


@pytest.mark.asyncio
async def test_search_falls_back_to_local_results_when_osm_is_down(monkeypatch):
    async def down(*args, **kwargs):
        raise ServiceUnavailableError()

    monkeypatch.setattr(areas.nominatim, "search", down)
    areas._osm_cache.clear()
    assert await areas.search(DATA, "zzzz nowhere") == []


# ------------------------------------------------------------------ report


def test_ikeja_report_ranks_it_and_finds_sites_by_distance_when_none_inside():
    out = report.build(DATA, areas.resolve(DATA, AreaQuery(lga="ikeja")), None)
    latest = out.lst.years[-1]
    assert out.area.kind == "lga"
    assert latest.mean > latest.lagos_mean
    assert latest.vs_lagos == pytest.approx(latest.mean - latest.lagos_mean, abs=0.02)
    assert out.lst.rank_latest.of == 20
    assert 1 <= out.lst.rank_latest.rank <= 20
    assert out.air.rank_latest is not None
    assert out.sites_scope in ("inside", "nearby")


def test_site_summary_uses_the_delivered_values():
    site = Site(
        id="s",
        name="S",
        lat=6.5,
        lon=3.4,
        daily=(
            ("2025-11-30", 1.0, 10.0, 20.0),
            ("2025-12-01", 1.0, 30.0, 50.0),
            ("2025-12-02", 1.0, 20.0, None),
        ),
        monthly=(("2025-11", 1.0, 10.0, 20.0), ("2025-12", 1.0, 25.0, 50.0)),
    )
    s = report.site_summary(site, inside=True, distance_km=None)
    assert s.december_pm25 == 25.0
    assert s.rest_pm25 == 10.0
    assert s.days_over_who_pm25 == 2
    assert s.days_over_who_pm10 == 1
    assert s.worst_month.month == "2025-12"


def test_observations_are_counted_inside_the_area_only():
    lagos = ScopingObservationsOut(
        city="lagos",
        since="2024-01-01",
        positive_features=[],
        negative_features=[],
        observations=[
            ScopingObservationOut(id=1, lat=6.60, lon=3.35, spotted_at=None, description=None, image_url=None, positive=["street trees"], negative=["traffic"]),
            ScopingObservationOut(id=2, lat=6.45, lon=3.60, spotted_at=None, description=None, image_url=None, positive=[], negative=["traffic"]),
        ],
    )
    out = observations.in_area(lagos, box(3.3, 6.55, 3.4, 6.65))
    assert out.total == 1 and out.ids == [1]
    assert [(f.key, f.count) for f in out.negative] == [("traffic", 1)]


# ------------------------------------------------------------------ insight


def _ikeja():
    return report.build(DATA, areas.resolve(DATA, AreaQuery(lga="ikeja")), None)


def test_number_check_accepts_figures_and_rejects_invented_ones():
    figures = {"a": 36.99, "b": {"2025": 94.0}}
    assert insight.unsupported_numbers("About 37 °C in 2025, hotter than 94% of Lagos.", figures) == []
    assert insight.unsupported_numbers("Ground hit 51.3 °C.", figures) == ["51.3"]


@pytest.mark.asyncio
async def test_explain_uses_the_model_and_caches_it(monkeypatch):
    out = _ikeja()
    latest = out.lst.years[-1]
    answer = {
        "headline": f"Ikeja runs hot: {latest.mean:.1f} °C",
        "sections": [{"title": "Heat", "body": f"Ground averaged {latest.mean:.1f} °C in 2025."}],
        "caveats": [],
    }
    model = ScriptedModel({"tool_calls": [_call("write_explanation", answer)]})
    monkeypatch.setattr(llm, "complete", model)
    insight._cache.clear()
    first = await insight.explain(out, "en")
    second = await insight.explain(out, "en")
    assert first.source == "ai" and first is second
    assert len(model.seen) == 1


@pytest.mark.asyncio
async def test_explain_falls_back_to_the_template_on_invented_numbers(monkeypatch):
    bad = {"headline": "Ikeja hits 61.7 °C", "sections": [{"title": "Heat", "body": "It reached 61.7 °C."}]}
    model = ScriptedModel(
        {"tool_calls": [_call("write_explanation", bad)]},
        {"tool_calls": [_call("write_explanation", bad)]},
    )
    monkeypatch.setattr(llm, "complete", model)
    insight._cache.clear()
    out = await insight.explain(_ikeja(), "en")
    assert out.source == "template"
    assert "Ikeja" in out.headline
    assert "not in FACTS" in model.seen[1][-1]["content"]


@pytest.mark.asyncio
async def test_explain_falls_back_when_the_model_is_down(monkeypatch):
    monkeypatch.setattr(llm, "complete", ScriptedModel(ServiceUnavailableError()))
    insight._cache.clear()
    assert (await insight.explain(_ikeja(), "fr")).source == "template"


# ------------------------------------------------------------------ chat


@pytest.mark.asyncio
async def test_chat_looks_up_an_area_and_keeps_only_real_actions(monkeypatch):
    model = ScriptedModel(
        {"tool_calls": [_call("area_facts", {"name": "Ikeja"})]},
        {
            "tool_calls": [
                _call(
                    "reply",
                    {
                        "message": "**Ikeja** is one of the hottest LGAs.",
                        "actions": [
                            {"kind": "open_lga", "id": "ikeja", "label": "Open Ikeja"},
                            {"kind": "open_lga", "id": "atlantis", "label": "Nope"},
                        ],
                        "suggestions": ["Compare with Epe"],
                    },
                    "c2",
                )
            ]
        },
    )
    monkeypatch.setattr(llm, "complete", model)
    out = await chat.chat(DATA, ChatRequest(message="How hot is Ikeja?"))
    assert out.message == "Ikeja is one of the hottest LGAs."
    assert [a.id for a in out.actions] == ["ikeja"]
    tool_result = json.loads(model.seen[1][-1]["content"])
    assert tool_result["open_action"] == {"kind": "open_lga", "id": "ikeja"}
    assert "land_surface_temperature" in tool_result


@pytest.mark.asyncio
async def test_chat_tool_errors_go_back_to_the_model(monkeypatch):
    model = ScriptedModel(
        {"tool_calls": [_call("area_facts", {"name": "Narnia"})]},
        {"tool_calls": [_call("reply", {"message": "I only have data for Lagos."}, "c2")]},
    )
    monkeypatch.setattr(llm, "complete", model)
    out = await chat.chat(DATA, ChatRequest(message="And Narnia?"))
    assert "error" in json.loads(model.seen[1][-1]["content"])
    assert out.message == "I only have data for Lagos."


def test_rank_tool_orders_lgas():
    hot = chat.run_tool(DATA, "rank_lgas", {"layer": "lst", "year": 2025, "limit": 20}, None)["lgas"]
    means = [row["mean"] for row in hot]
    assert means == sorted(means, reverse=True) and len(means) == 20


# ------------------------------------------------------------------ limits


def test_limiter_caps_each_visitor_and_the_whole_site():
    now = [0.0]
    limiter = Limiter(per_visitor=2, overall=3, clock=lambda: now[0])
    limiter.hit("a")
    limiter.hit("a")
    with pytest.raises(TooManyRequestsError):
        limiter.hit("a")
    limiter.hit("b")
    with pytest.raises(TooManyRequestsError):
        limiter.hit("c")  # site-wide ceiling
    now[0] = 3601.0
    limiter.hit("a")


# ------------------------------------------------------------------ http


class FailingDb:
    async def execute(self, *args, **kwargs):
        raise RuntimeError("no database in tests")

    async def rollback(self):
        pass


@pytest.fixture
def client():
    from main import app

    async def fake_db():
        yield FailingDb()

    app.dependency_overrides[get_db] = fake_db
    observations._cache = None
    # No `with`: the app's start-up (create_all, warm-ups) needs a database.
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_http_overview_report_and_errors(client):
    overview = client.get("/detty-december/overview").json()
    assert overview["years"] == list(YEARS)
    assert len(overview["lgas"]) == 20 and len(overview["sites"]) == 32

    report_out = client.post("/detty-december/report", json={"lga": "eti-osa"})
    assert report_out.status_code == 200
    body = report_out.json()
    assert body["area"]["name"] == "Eti-Osa"
    assert body["observations"] is None  # database unavailable: report still works
    assert len(body["lst"]["years"]) == 6

    assert client.post("/detty-december/report", json={"lga": "nowhere"}).status_code == 404
    outside = client.post("/detty-december/report", json={"point": [9.0, 7.0]})
    assert outside.status_code == 400
    assert client.get("/detty-december/sites/omole-estate").json()["daily"]
    assert client.get("/detty-december/lgas").json()["features"]


def test_point_reads_the_one_cell_under_it_every_year(client):
    data = get_dataset()
    lon, lat = 3.3488, 6.6018  # Ikeja
    x, y = data.lst.to_grid.transform(lon, lat)
    row, col = data.lst.cell_of(x, y)
    expected = [round(float(v) / data.lst.scale, 2) for v in data.lst.data[:, row, col]]

    body = client.get("/detty-december/point", params={"lat": lat, "lon": lon}).json()
    assert body["lga_id"] == "ikeja" and body["years"] == list(YEARS)
    assert body["lst"] == expected
    assert all(v is not None and 24 < v < 30 for v in body["air"])

    outside = client.get("/detty-december/point", params={"lat": 9.0, "lon": 7.0}).json()
    assert outside["lga_id"] is None
    assert outside["lst"] == [None] * 6 and outside["air"] == [None] * 6
    assert client.get("/detty-december/point", params={"lat": 200, "lon": 3}).status_code == 422
