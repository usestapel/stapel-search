"""The naive backend walks a list once, on any database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from stapel_search.backends import get_backend, reset_backend_cache
from stapel_search.dto import Cursor
from stapel_search.query import encode_cursor
from stapel_search.registry import (
    Scorer,
    register_scorer,
    register_source,
    unregister_source,
)
from stapel_search.services import index_documents, search
from stapel_search.testing import CONFORMANCE_SOURCE, DOC_TYPE, _document

pytestmark = pytest.mark.django_db

KEYS = [f"t{n}" for n in range(7)]


@pytest.fixture
def corpus(settings):
    settings.STAPEL_SEARCH = {"BACKEND": "stapel_search.backends.naive.NaiveSearchBackend"}
    reset_backend_cache()
    register_source(CONFORMANCE_SOURCE)
    register_scorer(
        Scorer("freshness_decay", 0.3, "search.scorer.freshness", {"half_life_days": 1 / 1440})
    )
    recent = datetime.now(timezone.utc) - timedelta(minutes=1)
    index_documents(
        DOC_TYPE, [_document(doc_key=k, title="bicycle", published_at=recent) for k in KEYS]
    )
    yield
    unregister_source(DOC_TYPE)


def _walk(limit, anchor=None):
    seen = []
    for _ in range(len(KEYS) + 1):
        extra = {"anchor": anchor} if anchor else {}
        page = search({"type": DOC_TYPE, "q": "bicycle", "limit": str(limit), **extra})
        seen += [item["key"] for item in page["items"]]
        assert (page["count"], page["exact_total"]) == (len(KEYS), True)
        anchor = page["next_anchor"]
        if not anchor:
            return seen
    raise AssertionError(f"paging does not end: {seen}")


@pytest.mark.parametrize("limit", (1, 2, 3, 100))
def test_time_passing_between_pages_repeats_nothing(corpus, limit):
    assert _walk(limit) == KEYS


@pytest.mark.parametrize("limit", (1, 2, 3))
def test_a_rounded_anchor_still_ends(corpus, limit):
    assert get_backend().name == "naive"
    hits = search({"type": DOC_TYPE, "q": "bicycle", "limit": "100"})["items"]
    for position, hit in enumerate(hits):
        anchor = encode_cursor(
            Cursor(sort_value=round(hit["score"], 6), doc_key=hit["key"], offset=position + 1)
        )
        assert _walk(limit, anchor) == KEYS[position + 1 :]
