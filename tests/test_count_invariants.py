"""One query has one answer, whatever the page size and however it is walked.

``count``, ``exact_total`` and the set of rows belong to the query. ``limit``
and the cursor choose which part of that set a response carries.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

from stapel_search.backends import get_backend
from stapel_search.dto import Cursor
from stapel_search.query import encode_cursor, parse_query
from stapel_search.registry import (
    Scorer,
    register_scorer,
    register_source,
    unregister_source,
)
from stapel_search.services import index_documents, remove_documents, search, suggest
from stapel_search.testing import CONFORMANCE_SOURCE, DOC_TYPE, _document, _feature

from . import test_bands
from .marks import requires_postgres
from .test_bands import CENTER, _at, _settings

# Fixtures borrowed by assignment, so a test's argument does not redefine an import.
brand_schema = test_bands.brand_schema
mislabelled = test_bands.mislabelled

pytestmark = [requires_postgres, pytest.mark.django_db]

LIMITS = (1, 2, 3, 20, 100)
OLD = datetime(2026, 1, 1, tzinfo=timezone.utc)

#: Rows the stemmed arm matches for «bicycle», three of them red.
STRICT = {f"s{n}" for n in range(7)}
STRICT_RED = {"s0", "s1", "s2"}
#: Rows only word similarity reaches, six of them red.
WEAK = {f"w{n}" for n in range(12)}
WEAK_RED = {f"w{n}" for n in range(6)}


def _row(key, title, *, color="blue", status="published", owner="u1", published_at=OLD, **extra):
    return _document(
        doc_key=key,
        title=title,
        status=status,
        owner_key=owner,
        features={"color": _feature("string", color)},
        published_at=published_at,
        price_base=100,
        **extra,
    )


def _index(*rows):
    index_documents(DOC_TYPE, list(rows))


@pytest.fixture
def source():
    register_source(CONFORMANCE_SOURCE)
    yield
    unregister_source(DOC_TYPE)


@pytest.fixture
def corpus(source):
    _index(
        *[_row(k, "bicycle", color="red" if k in STRICT_RED else "blue") for k in sorted(STRICT)],
        *[
            _row(k, "bicyclette", color="red" if k in WEAK_RED else "blue")
            for k in sorted(WEAK)
        ],
        # Two words, both strict in two rows only; three more match weakly.
        _row("m0", "trailer wagon"),
        _row("m1", "trailer wagon"),
        _row("m2", "traler wagonette"),
        _row("m3", "traler wagon"),
        _row("m4", "trailers wagonette"),
    )


def _query(**params):
    return search({"type": DOC_TYPE, "lang": "", **params})


def _walk(*, limit, start=None, ceiling=60, between=None, **params):
    """Every page by ``next_anchor``, bounded by the size of the corpus."""
    pages = []
    anchor = start
    while True:
        extra = {"anchor": anchor} if anchor else {}
        page = _query(limit=str(limit), **params, **extra)
        pages.append(page)
        anchor = page["next_anchor"]
        assert bool(anchor) == page["has_next"]
        if not anchor:
            return pages
        assert len(pages) <= ceiling, (
            f"paging does not end: {[i['key'] for p in pages[-6:] for i in p['items']]}"
        )
        if between:
            between()


def _keys(pages):
    return [item["key"] for page in pages for item in page["items"]]


def _assert_one_answer(expected, *, limits=LIMITS, **params):
    full = _query(limit="100", **params)
    order = [item["key"] for item in full["items"]]
    assert set(order) == set(expected), params
    for limit in limits:
        pages = _walk(limit=limit, **params)
        assert _keys(pages) == order, (limit, params)
        for number, page in enumerate(pages):
            assert (page["count"], page["exact_total"], page["count_is_lower_bound"]) == (
                len(order),
                True,
                False,
            ), (limit, number, params)


# -- the reported shape -------------------------------------------------------


@pytest.mark.parametrize("limit", LIMITS)
def test_the_reported_shape(corpus, limit):
    """Nine at ``limit=1`` and three at ``limit=3`` was one query."""
    answer = _query(q="bicycle", limit=str(limit), **{"f.color": "red"})
    assert (answer["count"], answer["exact_total"]) == (3, True)


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"q": "bicycle"}, STRICT),
        ({"q": "bicycle", "f.color": "red"}, STRICT_RED),
        ({"q": "bicycle", "facets": "off"}, STRICT),
        ({"q": "bicycle", "sort": "newest"}, STRICT),
        ({"q": "bicycle", "sort": "price_asc"}, STRICT),
        ({"q": "bicycle", "r.price": "1..500"}, STRICT),
        ({"f.color": "red", "sort": "newest"}, STRICT_RED | WEAK_RED),
        ({}, STRICT | WEAK | {f"m{n}" for n in range(5)}),
    ],
    ids=["word", "facet", "facets-off", "newest", "price", "range", "no-words", "empty"],
)
def test_one_answer_at_every_page_size(corpus, params, expected):
    _assert_one_answer(expected, **params)


def test_one_answer_for_several_words(corpus):
    """Strict matches short of the threshold: widened at every page size."""
    full = _query(q="trailer wagon", limit="100")
    assert full["count"] > 3
    _assert_one_answer({item["key"] for item in full["items"]}, q="trailer wagon")


def test_one_answer_for_a_typo(corpus):
    full = _query(q="bicycel", limit="100")
    assert full["count"] >= 7
    _assert_one_answer({item["key"] for item in full["items"]}, q="bicycel")


def test_facet_counts_agree_with_the_count(corpus):
    for limit in LIMITS:
        answer = _query(q="bicycle", limit=str(limit), facets="color")
        assert answer["facets"]["color"] == {"red": 3, "blue": 4}
        assert answer["facet_meta"]["candidates"] == answer["count"] == 7


def test_bands_agree_with_the_count(source, settings):
    settings.STAPEL_SEARCH = {"GEO_BANDS": True}
    near = {"lat": 49.6116, "lon": 6.1319, "geohash": "u0u7"}
    _index(
        *[_row(f"n{n}", "bicycle", lat=49.6116, lon=6.1319) for n in range(2)],
        *[_row(f"f{n}", "bicycle", lat=50.9375, lon=6.9603) for n in range(3)],
        *[_row(f"w{n}", "bicyclette", lat=49.6116, lon=6.1319) for n in range(5)],
    )
    centre = {"q": "bicycle", "lat": str(near["lat"]), "lon": str(near["lon"])}
    _assert_one_answer({"n0", "n1", "f0", "f1", "f2"}, **centre)


# -- the end of the list ------------------------------------------------------


def test_past_the_end_reports_the_same_count(corpus):
    """An anchor behind the last row, carrying an offset larger than the set."""
    anchor = encode_cursor(Cursor(sort_value=-1.0, doc_key="zzz", offset=500))
    answer = _query(q="bicycle", anchor=anchor)
    assert answer["items"] == []
    assert answer["has_next"] is False
    assert (answer["count"], answer["exact_total"]) == (7, True)


@pytest.mark.parametrize("limit", (1, 2, 3, 20))
def test_an_anchor_issued_over_the_widened_arm_still_ends(corpus, limit):
    """0.18.8 issued anchors from the similarity arm for a query that is
    now answered strictly. Such an anchor resumes by position."""
    backend = get_backend()
    q = parse_query({"type": DOC_TYPE, "q": "bicycle", "limit": "100"})
    hits, _ = backend._run(q, trigram=True)
    order = [item["key"] for item in _query(q="bicycle", limit="100")["items"]]
    for position, hit in enumerate(hits):
        anchor = encode_cursor(
            Cursor(sort_value=round(hit.sort_value, 6), doc_key=hit.key, offset=position + 1)
        )
        pages = _walk(limit=limit, start=anchor, q="bicycle")
        seen = {h.key for h in hits[: position + 1]}
        assert _keys(pages) == [key for key in order if key not in seen]
        for page in pages:
            assert (page["count"], page["exact_total"]) == (len(order), True), position


# -- equal and moving scores --------------------------------------------------


@pytest.mark.parametrize("sort", ["relevance", "newest", "price_asc", "price_desc"])
def test_equal_keys_at_every_page_border(source, sort):
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    keys = {f"t{n}" for n in range(9)}
    _index(*[_row(k, "bicycle", published_at=recent) for k in sorted(keys)])
    _assert_one_answer(keys, limits=(1, 2, 3, 4), q="bicycle", sort=sort)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("params", [{"q": "bicycle"}, {"sort": "relevance"}], ids=["words", "none"])
@pytest.mark.parametrize("limit", (1, 2, 3))
def test_time_passing_between_pages_repeats_nothing(source, limit, params):
    """``freshness_decay`` reads the clock, so a score moves between two
    requests. A half-life of a minute makes the move visible however little
    time passed; each request runs in its own transaction, as in production."""
    register_scorer(
        Scorer("freshness_decay", 0.3, "search.scorer.freshness", {"half_life_days": 1 / 1440})
    )
    recent = datetime.now(timezone.utc) - timedelta(minutes=1)
    keys = {f"t{n}" for n in range(9)}
    _index(*[_row(k, "bicycle", published_at=recent) for k in sorted(keys)])

    pages = _walk(limit=limit, **params)
    assert _keys(pages) == sorted(keys)


@pytest.mark.parametrize("audience", ["anonymous", "staff"])
def test_distances_at_every_page_border(source, audience):
    keys = {f"d{n}" for n in range(9)}
    _index(
        *[
            _row(k, "bicycle", lat=49.6116 + 0.0137 * (int(k[1]) // 3), lon=6.1319)
            for k in sorted(keys)
        ]
    )
    params = {"type": DOC_TYPE, "q": "bicycle", "sort": "distance", "lat": "49.6", "lon": "6.1"}
    for limit in (1, 2, 3, 4):
        seen, anchor = [], None
        for _ in range(len(keys) + 1):
            extra = {"anchor": anchor} if anchor else {}
            page = search({**params, "limit": str(limit), **extra}, audience=audience)
            seen += [item["key"] for item in page["items"]]
            anchor = page["next_anchor"]
            if not anchor:
                break
        assert sorted(seen) == sorted(keys) and not anchor, (limit, seen)


@pytest.mark.parametrize("limit", (1, 2, 3))
def test_a_rounded_anchor_among_equal_scores_still_ends(source, limit):
    """The anchor 0.18.8 issued for the row it then returned again for ever."""
    keys = [f"t{n}" for n in range(9)]
    _index(*[_row(k, "bicycle") for k in keys])
    backend = get_backend()
    hits, _ = backend._run(
        parse_query({"type": DOC_TYPE, "q": "bicycle", "limit": "100"}), trigram=False
    )
    for position, hit in enumerate(hits):
        anchor = encode_cursor(
            Cursor(sort_value=round(hit.sort_value, 6), doc_key=hit.key, offset=position + 1)
        )
        assert _keys(_walk(limit=limit, start=anchor, q="bicycle")) == keys[position + 1 :]


@pytest.mark.parametrize("limit", (1, 2, 3, 100))
def test_a_withdrawn_extraction_is_withdrawn_on_every_page(
    mislabelled, brand_schema, limit
):
    """The filtered set is empty, so the answer is the plain text search on
    the first page and on each page after it."""
    mislabelled.reindex(
        documents=[
            _at(f"m{n}", CENTER, day=1, title="apple pie recipe book",
                features={"brand": _feature("string", "nokia")})
            for n in range(5)
        ]
    )
    params = {"category": "electronics/phones", "q": "apple", "lang": "ru"}
    with _settings(QUERY_UNDERSTANDING=True):
        pages = _walk(limit=limit, **params)
    assert sorted(_keys(pages)) == [f"m{n}" for n in range(5)]
    assert {page["count"] for page in pages} == {5}


# -- who may be counted -------------------------------------------------------

#: Everything a document can be and still have a row in the index.
HIDDEN = ("draft", "pending", "blocked", "archived")


def _add_hidden():
    """Matching rows nobody may see, exact and weak: unpublished in every way,
    removed, and of another document type."""
    rows = []
    for number, status in enumerate(HIDDEN):
        for title in ("bicycle", "bicyclette", "bicycle trailer wagon"):
            owner = "u1" if number % 2 else "u2"
            rows.append(
                _row(f"x-{status}-{title}", title, color="red", status=status, owner=owner)
            )
    _index(*rows)
    gone = [_row("x-gone", "bicycle", color="red"), _row("x-gone-weak", "bicyclette", color="red")]
    _index(*gone)
    remove_documents(DOC_TYPE, [row.doc_key for row in gone])
    index_documents(
        "other",
        [
            dataclasses.replace(_row(f"x-other-{t}", t, color="red"), doc_type="other")
            for t in ("bicycle", "bicyclette", "trailer wagon")
        ],
    )


@pytest.fixture
def other_type(source):
    register_source(
        dataclasses.replace(
            CONFORMANCE_SOURCE,
            doc_type="other",
            content_function="other.documents",
            export_function="other.export",
            signals=("other.changed",),
        )
    )
    yield
    unregister_source("other")


def _seen_by_an_anonymous_reader(params, limit):
    answer = _query(limit=str(limit), facets="color", **params)
    second = []
    if answer["next_anchor"]:
        following = _query(limit=str(limit), anchor=answer["next_anchor"], **params)
        second = [item["key"] for item in following["items"]]
    return (
        answer["count"],
        [item["key"] for item in answer["items"]],
        second,
        answer["facets"],
        answer["facet_meta"]["candidates"],
        answer["facet_meta"]["categories"],
    )


@pytest.mark.parametrize(
    "params",
    [
        {"q": "bicycle"},
        {"q": "bicycle", "f.color": "red"},
        {"q": "bicycel"},
        {"q": "trailer wagon"},
        {"q": "bicycle", "owner": "u1"},
        {"f.color": "red", "sort": "newest"},
        {},
    ],
)
def test_nothing_hidden_is_counted_or_returned(corpus, other_type, params):
    """Every number and every row is the same with the hidden rows indexed."""
    sorted_params = {"sort": "price_asc", **params}
    before = {
        limit: _seen_by_an_anonymous_reader(sorted_params, limit) for limit in (1, 2, 3, 100)
    }
    _add_hidden()
    for limit, expected in before.items():
        assert _seen_by_an_anonymous_reader(sorted_params, limit) == expected, limit


def test_nothing_hidden_is_suggested(corpus, other_type):
    params = {"type": DOC_TYPE, "q": "bicy", "limit": "10"}
    before = suggest(params)
    _add_hidden()
    assert suggest(params) == before


def test_a_document_hidden_mid_walk_is_not_returned(corpus):
    first = _query(q="bicycel", limit="2")
    remaining = (STRICT | WEAK) - {item["key"] for item in first["items"]}
    remove_documents(DOC_TYPE, sorted(remaining))
    after = _query(q="bicycel", limit="100", anchor=first["next_anchor"])
    assert not {item["key"] for item in after["items"]} & remaining


# -- anchors against the SQL --------------------------------------------------


@pytest.mark.parametrize("limit", (1, 2, 3))
def test_scores_closer_than_a_double_holds_page_cleanly(source, settings, limit):
    """With only ``freshness_decay`` scoring and no words the sum is
    ``numeric``; any other built-in term makes it a double. A long half-life puts rows published microseconds apart
    closer than the anchor's float can tell, so the page must be ordered by
    what the anchor is compared as."""
    settings.STAPEL_SEARCH = {
        "SCORERS": {"promotion_boost": None, "popularity": None, "geo_decay": None}
    }
    register_scorer(
        Scorer("freshness_decay", 0.3, "search.scorer.freshness", {"half_life_days": 1000000})
    )
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    keys = [f"t{n}" for n in range(9)]
    _index(
        *[_row(k, "bicycle", published_at=recent + timedelta(microseconds=int(k[1])))
          for k in keys]
    )
    assert sorted(_keys(_walk(limit=limit, sort="relevance"))) == keys


@pytest.mark.parametrize("limit", (1, 2, 3))
def test_a_rounded_banded_anchor_keeps_its_match_rank(source, limit):
    """Signals lead the order, so a resumed anchor must keep their count."""
    _index(*[_row(f"t{n}", "bicycle", color="red" if n % 2 else "blue") for n in range(9)])
    q = dataclasses.replace(
        parse_query({"type": DOC_TYPE, "q": "bicycle", "limit": "100"}),
        signals=(("color", "red"),),
    )
    backend = get_backend()
    hits = backend.query(q).hits
    assert [h.match_count for h in hits] == [1] * 4 + [0] * 5
    for position, hit in enumerate(hits):
        rank, matches, base = hit.sort_value[1], hit.sort_value[2], hit.sort_value[3]
        anchor = Cursor(
            sort_value=["b", rank, matches, round(base, 6)], doc_key=hit.key,
            offset=position + 1,
        )
        page = backend.query(dataclasses.replace(q, cursor=anchor, limit=limit))
        assert [h.key for h in page.hits] == [h.key for h in hits[position + 1 :][:limit]]


def test_an_anchor_naming_a_hidden_row_does_not_read_it(source):
    """The row's current score must not place the page: it would tell the
    caller where a document nobody may see ranks."""
    from stapel_search.models import SearchDocument

    keys = [f"t{n}" for n in range(6)]
    _index(*[_row(k, "bicycle") for k in keys], _row("secret", "bicycle"))
    first = _query(q="bicycle", limit="100")
    score = next(i["score"] for i in first["items"] if i["key"] == "secret")
    remove_documents(DOC_TYPE, ["secret"])
    anchor = encode_cursor(Cursor(sort_value=score, doc_key="secret", offset=4))
    expected = _keys([_query(q="bicycle", limit="100", anchor=anchor)])
    SearchDocument.objects.filter(doc_key="secret").update(boost=5.0)
    assert _keys([_query(q="bicycle", limit="100", anchor=anchor)]) == expected
    SearchDocument.objects.filter(doc_key="secret").update(boost=-1.0)
    assert _keys([_query(q="bicycle", limit="100", anchor=anchor)]) == expected


def test_a_withdrawn_extraction_past_the_end_is_still_withdrawn(mislabelled, brand_schema):
    mislabelled.reindex(
        documents=[
            _at(f"m{n}", CENTER, day=1, title="apple pie recipe book",
                features={"brand": _feature("string", "nokia")})
            for n in range(5)
        ]
    )
    params = {"category": "electronics/phones", "q": "apple", "lang": "ru"}
    anchor = encode_cursor(Cursor(sort_value=-1.0, doc_key="zzz", offset=50))
    with _settings(QUERY_UNDERSTANDING=True):
        answer = _query(anchor=anchor, **params)
    assert answer["items"] == []
    assert answer["count"] == 5
    assert "understanding_withdrawn" in answer["degraded"]
