"""The anchor is untrusted input, and what a walk carries in it."""
from __future__ import annotations

import base64
import dataclasses
import json
import pickle
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from stapel_search import query as query_module
from stapel_search.backends import _shared as shared
from stapel_search.backends import reset_backend_cache
from stapel_search.dto import Cursor, SearchQuery
from stapel_search.errors import SearchValidationError
from stapel_search.query import decode_cursor, encode_cursor, parse_query
from stapel_search.registry import register_source, unregister_source
from stapel_search.services import index_documents, search
from stapel_search.testing import CONFORMANCE_SOURCE, DOC_TYPE, _document

from .marks import requires_postgres

pytestmark = pytest.mark.django_db

GOOD = {"v": 0.5, "k": "a", "o": 1, "t": 1000.0}


@pytest.fixture
def source():
    register_source(CONFORMANCE_SOURCE)
    yield
    unregister_source(DOC_TYPE)


def _raw(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _anchor(**changes) -> str:
    return _raw(json.dumps({**GOOD, **changes}))


NOT_AN_ANCHOR = {
    **{f"payload {text}": _raw(text) for text in ("[1]", "5", '"x"', "null", "true", "1.5")},
    "very deep": _raw("[" * 100000 + "]" * 100000),
    "deep value": _raw('{"k":"a","v":' + "[" * 100000 + "]" * 100000 + "}"),
    **{
        f"t={text[:12]}": _raw('{"v":0.5,"k":"a","o":1,"t":%s}' % text)
        for text in ("9" * 400, "-" + "9" * 400, "NaN", "Infinity", "-Infinity", "1e400",
                     "-5", "true", '"1"', "[1]", "{}")
    },
    **{
        f"o={text}": _raw('{"v":0.5,"k":"a","o":%s}' % text)
        for text in ("1e400", "Infinity", "NaN", "-1", '"x"', "[1]", "true")
    },
    **{
        f"v={text[:16]}": _raw('{"v":%s,"k":"a","o":1}' % text)
        for text in ("{}", "[1]", "true", "NaN", "Infinity", "1e400", "9" * 400,
                     '"a\\u0000"', '"\\ud800"', '["b",1,"x",0.5]', '["b",1,%s,0.5]' % ("9" * 40),
                     '["b",1,0,{}]')
    },
    **{
        f"k={text}": _raw('{"v":0.5,"k":%s,"o":1}' % text)
        for text in ("{}", "null", '"a\\u0000"', '"\\ud800"')
    },
}


@pytest.mark.parametrize("raw", NOT_AN_ANCHOR.values(), ids=NOT_AN_ANCHOR.keys())
def test_what_is_not_an_anchor_is_a_bad_request(source, raw):
    with pytest.raises(SearchValidationError):
        parse_query({"type": DOC_TYPE, "anchor": raw})


@pytest.mark.parametrize(
    "sort,value",
    [
        ("relevance", "soon"),
        ("relevance", "2026-01-01T00:00:00+00:00"),
        ("newest", 0.5),
        ("newest", "soon"),
        ("newest", "2026-13-01T00:00:00+00:00"),
        ("price_asc", "cheap"),
        ("price_asc", "Infinity"),
        ("price_desc", "1e999999"),
        ("relevance", ["b", 1, 0, "soon"]),
    ],
)
def test_a_value_the_sort_cannot_read_is_a_bad_request(source, sort, value):
    with pytest.raises(SearchValidationError):
        parse_query({"type": DOC_TYPE, "sort": sort, "anchor": _anchor(v=value)})


@pytest.mark.parametrize(
    "sort,value",
    [
        ("relevance", None),
        ("relevance", "0.5"),
        ("relevance", ["b", 0, 2, 0.5]),
        ("newest", "2026-01-01T00:00:00.000001+00:00"),
        ("price_asc", "100.00"),
    ],
)
def test_a_value_the_sort_reads_is_accepted(source, sort, value):
    q = parse_query({"type": DOC_TYPE, "sort": sort, "anchor": _anchor(v=value)})
    assert q.cursor.sort_value == value


# -- the walk's clock ---------------------------------------------------------


def test_the_clock_survives_the_round_trip():
    cursor = Cursor(sort_value=0.5, doc_key="a", offset=1, as_of=1234.000001)
    assert decode_cursor(encode_cursor(cursor)) == cursor


@pytest.mark.parametrize("ahead", (0.5, 5, 60))
def test_a_slightly_faster_clock_is_honoured(ahead):
    """The next page may be served by a host whose clock is behind."""
    at = time.time() + ahead
    assert decode_cursor(_anchor(t=at)).as_of == at


@pytest.mark.parametrize("at", (10**10, 10**15, 1e300))
def test_a_far_future_clock_is_replaced(at):
    assert decode_cursor(_anchor(t=at)).as_of <= time.time()


def _walk(params, *, limit=3):
    keys, anchor, pages = [], None, []
    for _ in range(40):
        extra = {"anchor": anchor} if anchor else {}
        page = search({**params, "limit": str(limit), **extra})
        pages.append(page)
        keys += [item["key"] for item in page["items"]]
        anchor = page["next_anchor"]
        if not anchor:
            return keys, pages
    raise AssertionError(f"paging does not end: {keys}")


@pytest.mark.parametrize("behind", (0.5, 5, 60))
def test_two_clocks_collect_every_row(source, monkeypatch, behind):
    """The first page from one host, the rest from one that is *behind*."""
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    keys = [f"t{n:02}" for n in range(20)]
    index_documents(
        DOC_TYPE, [_document(doc_key=k, title="bicycle", published_at=recent) for k in keys]
    )
    params = {"type": DOC_TYPE, "q": "bicycle"}
    first = search({**params, "limit": "3"})
    real = time.time
    monkeypatch.setattr(
        query_module, "time", SimpleNamespace(time=lambda: real() - behind)
    )
    seen = [item["key"] for item in first["items"]]
    anchor = first["next_anchor"]
    clock = decode_cursor(anchor).as_of
    while anchor and len(seen) <= 20:
        page = search({**params, "limit": "3", "anchor": anchor})
        seen += [item["key"] for item in page["items"]]
        anchor = page["next_anchor"]
        if anchor:
            assert decode_cursor(anchor).as_of == clock
    assert seen == keys


def test_every_anchor_of_a_walk_carries_the_first_pages_clock(source, settings):
    settings.STAPEL_SEARCH = {"BACKEND": "stapel_search.backends.naive.NaiveSearchBackend"}
    reset_backend_cache()
    index_documents(DOC_TYPE, [_document(doc_key=f"t{n}", title="bicycle") for n in range(6)])
    _, pages = _walk({"type": DOC_TYPE, "q": "bicycle"}, limit=2)
    clocks = [
        decode_cursor(page[name]).as_of
        for page in pages
        for name in ("next_anchor", "prev_anchor")
        if page[name]
    ]
    assert len(clocks) == 4
    assert clocks[0] is not None and set(clocks) == {clocks[0]}


def test_meilisearch_scores_at_the_walks_clock(source):
    from stapel_search.backends.meili import MeilisearchBackend

    q = parse_query({"type": DOC_TYPE, "q": "bicycle"})
    hit = {"doc_key": "a", "published_ts": 1_700_000_000}
    values = {
        at: MeilisearchBackend._rank(
            MeilisearchBackend.__new__(MeilisearchBackend),
            dataclasses.replace(q, as_of=at),
            {"hits": [hit]},
        )[0][1]
        for at in (1_700_000_000.0, 1_700_000_000.0 + 14 * 86400)
    }
    early, late = values.values()
    assert early - late == pytest.approx(0.15)


@pytest.mark.parametrize("sort,attribute", [("relevance", "score"), ("distance", "distance")])
def test_the_anchor_value_is_not_rounded(sort, attribute):
    number = 0.12345678912345
    row = SimpleNamespace(published_at=None, price_base=None)
    args = {"score": number, "distance_km": number}
    assert shared.sort_value_of(row, sort, **args) == number


# -- what a host may hold -----------------------------------------------------


def test_the_clock_is_not_part_of_the_query(source):
    first = parse_query({"type": DOC_TYPE, "q": "bicycle"})
    second = dataclasses.replace(first, as_of=first.as_of + 60)
    assert first == second
    assert repr(first) == repr(second)


def test_positional_construction_did_not_shift():
    names = [field.name for field in dataclasses.fields(SearchQuery)]
    assert names[-2:] == ["audience", "as_of"]
    values = ("t", "en", "", None, (), "", {}, (), None, None, (), "newest", 24, None,
              "next", ("relevance",), "staff")
    q = SearchQuery(*values)
    assert (q.scorers, q.audience, q.as_of) == (("relevance",), "staff", None)


def test_a_query_pickled_without_a_clock_loads(source):
    """What 0.18.8 pickled has no ``as_of`` in its state."""
    q = parse_query({"type": DOC_TYPE, "q": "bicycle"})
    del q.__dict__["as_of"]
    loaded = pickle.loads(pickle.dumps(q))
    assert loaded.as_of is None and loaded == q


# -- over HTTP ----------------------------------------------------------------


@requires_postgres
@pytest.mark.parametrize("raw", NOT_AN_ANCHOR.values(), ids=NOT_AN_ANCHOR.keys())
def test_the_endpoint_answers_400(source, api_client, raw):
    response = api_client.get("/api/v1/query", {"type": DOC_TYPE, "anchor": raw})
    assert response.status_code == 400
