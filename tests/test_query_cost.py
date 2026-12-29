"""What one search costs, and that making it cheaper changed no answer.

Three costs, none measured in seconds: how many statements a search sends,
whether the typo arm can be served by an index, and how often the extension
is looked up.
"""
from __future__ import annotations

import pytest

from stapel_search.backends import get_backend, postgres
from stapel_search.registry import register_dictionary, register_source, unregister_source
from stapel_search.testing import CONFORMANCE_SOURCE, DOC_TYPE, _document, _feature

from .marks import requires_postgres

pytestmark = [requires_postgres, pytest.mark.django_db]

SLUGS = ("brand", "color", "size", "shop", "year", "used", "kind", "seat", "gear", "frame")

TITLES = (
    "Велосипед горный",
    "Велосипед городской",
    "Велосипед детский",
    "Велосипед шоссейный",
    "Телефон samsung",
    "Телефон apple",
    "Телефон nokia",
    "Велосипедный насос",
    "Самокат электрический",
    "Ноутбук lenovo",
)


def _corpus():
    documents = []
    for number in range(40):
        documents.append(
            _document(
                doc_key=str(number),
                title=TITLES[number % len(TITLES)],
                body="в хорошем состоянии",
                category_id="c1",
                category_path=("all", "c1"),
                price_base=100 + number,
                features={
                    slug: _feature("string", f"{slug}{number % (position + 2)}")
                    for position, slug in enumerate(SLUGS)
                },
            )
        )
    return documents


@pytest.fixture
def corpus():
    from django.db import connection

    from stapel_search.services import index_documents

    register_source(CONFORMANCE_SOURCE)
    # «велик» is stored nowhere and its equivalent in only two bodies, so the
    # expanded query lands under TYPO_FALLBACK_THRESHOLD and takes the typo arm.
    register_dictionary("ru", {"version": 1, "equivalents": [["велик", "байк"]]})
    documents = _corpus()
    documents += [
        _document(
            doc_key=f"b{number}",
            title="Байк горный",
            category_path=("all", "c1"),
            category_id="c1",
            features={slug: _feature("string", f"{slug}0") for slug in SLUGS},
        )
        for number in range(2)
    ]
    index_documents(DOC_TYPE, documents)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE search_document")
    yield
    unregister_source(DOC_TYPE)


def _search(**params):
    from stapel_search import services

    answer = services.search({"type": DOC_TYPE, "lang": "ru", **params})
    answer.pop("took_ms", None)
    return answer


def _statements(**params) -> list[str]:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as captured:
        _search(**params)
    # Savepoints exist because the test is itself a transaction; a request in
    # autocommit sends BEGIN and COMMIT in their place.
    return [
        query["sql"]
        for query in captured.captured_queries
        if not query["sql"].startswith(("SAVEPOINT", "RELEASE"))
    ]


# --------------------------------------------------------------------------
# statements
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "widened", "bound"),
    [("телефон", False, 12), ("велик", True, 20)],
    ids=["fast-word", "synonym-expanded-word"],
)
def test_statement_count_does_not_grow_with_the_facets(corpus, word, widened, bound):
    _search(q=word)  # warm the per-process probe and the caches
    few = _statements(q=word, facets=",".join(SLUGS[:2]))
    many = _statements(q=word, facets=",".join(SLUGS))

    assert any("word_similarity" in sql for sql in many) is widened
    assert len(many) == len(few), "\n".join(many)
    assert len(many) <= bound, "\n".join(many)
    assert sum("unnest" in sql for sql in many) == 1
    assert not any("pg_extension" in sql for sql in many)


def test_active_filters_add_candidate_sets_not_statements(corpus):
    _search(q="велик")
    plain = _statements(q="велик", facets=",".join(SLUGS))
    drilled = _statements(
        q="велик", facets=",".join(SLUGS), **{"f.color": "color0", "f.size": "size0"}
    )

    assert len(drilled) == len(plain)
    facet_statement = next(sql for sql in drilled if "unnest" in sql)
    # Without color, without size, and with both for the other eight.
    assert facet_statement.count("AS MATERIALIZED") == 3


# --------------------------------------------------------------------------
# the answer did not change
# --------------------------------------------------------------------------

QUERIES = (
    {"q": "телефон"},
    {"q": "тилефон"},
    {"q": "велик"},
    {"q": "велик горный"},
    {"q": "велосепед"},
    {"q": "велосепед насос"},
    {"q": "самсунг телефон"},
    {"q": "lenvo"},
    {"q": "несуществующее"},
    {"q": "велик", "f.color": "color0"},
    {"q": "велосепед", "f.color": "color1", "f.size": "size1", "sort": "price_asc"},
    {"q": "тилефон", "category": "c1", "r.price": "100..130"},
)


def _function_form(monkeypatch):
    """The typo arm as 0.18.6 wrote it: ``word_similarity() >= t`` alone."""
    monkeypatch.setattr(postgres, "_operator_floor", lambda: None)


@pytest.mark.parametrize("threshold", [0.3, 0.6, 1.0])
def test_answers_equal_the_unindexed_predicate(corpus, settings, monkeypatch, threshold):
    settings.STAPEL_SEARCH = {
        **settings.STAPEL_SEARCH,
        "TRIGRAM_SIMILARITY": threshold,
    }
    params = [{**query, "facets": ",".join(SLUGS)} for query in QUERIES]
    indexed = [_search(**p) for p in params]
    _function_form(monkeypatch)
    assert indexed == [_search(**p) for p in params]


def test_a_row_exactly_on_the_threshold_stays(corpus, settings):
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT word_similarity('велосепед', 'велосипед горный')::float8")
        # float8 so the threshold IS the server's float4, not its short repr.
        exact = cursor.fetchone()[0]
    settings.STAPEL_SEARCH = {**settings.STAPEL_SEARCH, "TRIGRAM_SIMILARITY": exact}

    answer = _search(q="велосепед", limit="100")
    keys = {item["key"] for item in answer["items"]}

    assert "0" in keys


def _counts_one_statement_per_slug(q, slugs):
    """The counting 0.18.6 did: each slug's own candidate set, asked alone."""
    from django.db import connection

    backend = get_backend()
    trigram = backend._widened_arm(q)
    out = {}
    with backend._similarity_floor(trigram), connection.cursor() as cursor:
        for slug in slugs:
            where, params = backend._where(
                q.without_facet(slug), trigram=trigram, skip_facet=slug
            )
            cursor.execute(
                "SELECT t.term, count(*) AS n FROM search_document d, "
                f"unnest(d.facet_terms_arr) AS t(term) WHERE {where} AND t.term LIKE %s "
                "GROUP BY t.term ORDER BY n DESC, t.term ASC LIMIT 200",
                params + [f"{slug}=%"],
            )
            out[slug] = [(term[len(slug) + 1 :], n) for term, n in cursor.fetchall()]
    return out


@pytest.mark.parametrize(
    "facets", [{}, {"color": ("color0",)}, {"color": ("color1",), "shop": ("shop1",)}]
)
@pytest.mark.parametrize("word", ["телефон", "велик", "несуществующее"])
def test_grouped_counts_equal_one_statement_per_slug(corpus, word, facets):
    from stapel_search.dto import FacetPlan, SearchQuery
    from stapel_search.text import normalize_query

    q = SearchQuery(
        doc_type=DOC_TYPE, language="ru", text=normalize_query(word, "ru"), facets=facets
    )
    expected = _counts_one_statement_per_slug(q, SLUGS)

    answer = get_backend().facets(q, FacetPlan(slugs=SLUGS))

    # Order included: it is the order the panel draws.
    assert {slug: list(found.items()) for slug, found in answer.counts.items()} == expected
    assert list(answer.counts) == list(SLUGS)


def test_over_the_cap_the_statement_count_still_ignores_the_facets(corpus, settings):
    settings.STAPEL_SEARCH = {**settings.STAPEL_SEARCH, "FACET_CANDIDATE_CAP": 3}
    _search(q="телефон")

    few = _statements(q="телефон", facets=",".join(SLUGS[:2]))
    many = _statements(q="телефон", facets=",".join(SLUGS))

    assert len(many) == len(few)
    assert sum("TABLESAMPLE" in sql for sql in many) == 1
    assert _search(q="телефон", facets="brand")["facet_meta"]["approximate"] is True


# --------------------------------------------------------------------------
# the session setting and the probe
# --------------------------------------------------------------------------


@pytest.mark.parametrize("own", [None, "0.77"])
def test_the_hosts_similarity_setting_is_left_as_it_was(corpus, own):
    from django.db import connection

    def current():
        with connection.cursor() as cursor:
            cursor.execute("SHOW pg_trgm.word_similarity_threshold")
            return cursor.fetchone()[0]

    with connection.cursor() as cursor:
        cursor.execute("SELECT word_similarity('a', 'a')")  # load the library
        if own:
            cursor.execute(f"SET LOCAL pg_trgm.word_similarity_threshold = {own}")
    before = current()

    assert _search(q="велосепед")["items"]
    assert current() == before


def test_the_extension_is_looked_up_once_and_absence_is_not_remembered(db):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def lookups(times: int) -> int:
        with CaptureQueriesContext(connection) as captured:
            for _ in range(times):
                get_backend().has_trigram()
        return len(captured.captured_queries)

    def absent(execute, sql, params, many, context):
        return execute(sql.replace("'pg_trgm'", "'stapel_no_such'"), params, many, context)

    postgres.reset_trigram_cache()
    with connection.execute_wrapper(absent):
        assert lookups(3) == 3
    assert lookups(3) == 1
    assert lookups(3) == 0


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------


def _bulk_corpus(rows: int) -> None:
    """Enough rows that reading them all is the expensive choice. Written
    past the indexer: the plan is the subject, not ingestion. A small table is
    still read whole, and rightly.
    """
    from django.db import connection

    from stapel_search.models import SearchDocument

    words = ("велосипед", "телефон", "самокат", "ноутбук", "диван", "шкаф", "куртка")
    SearchDocument.objects.bulk_create(
        [
            SearchDocument(
                doc_type=DOC_TYPE,
                doc_key=f"p{number}",
                visible=True,
                language="ru",
                title=f"{words[number % len(words)]} {number}",
                text_plain=" ".join(
                    words[(number + shift) % len(words)] for shift in (0, 2)
                )
                + " "
                + " ".join(f"ref{number * 31 + shift}" for shift in range(10)),
            )
            for number in range(rows)
        ],
        batch_size=1000,
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE search_document SET "
            "text_vec = to_tsvector('russian', title), "
            "facet_terms_arr = ARRAY['color=red', 'size=m'], "
            "category_path_arr = ARRAY['all'] "
            "WHERE doc_type = %s",
            [DOC_TYPE],
        )
        # What autovacuum would have done outside a test transaction.
        cursor.execute("SELECT gin_clean_pending_list('search_doc_tsv_idx')")
        cursor.execute("SELECT gin_clean_pending_list('search_doc_trgm_idx')")
        cursor.execute("ANALYZE search_document")


def test_the_facet_statement_reads_the_typo_arm_from_the_index(db):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from stapel_search.dto import FacetPlan, SearchQuery
    from stapel_search.text import normalize_query

    register_dictionary("ru", {"version": 1, "equivalents": [["велик", "байк"]]})
    _bulk_corpus(20000)
    q = SearchQuery(doc_type=DOC_TYPE, language="ru", text=normalize_query("велик", "ru"))
    backend = get_backend()

    with CaptureQueriesContext(connection) as captured:
        backend.facets(q, FacetPlan(slugs=("color", "size")))
    statement = next(
        query["sql"] for query in captured.captured_queries if "unnest" in query["sql"]
    )
    assert "word_similarity" in statement
    with backend._similarity_floor(True), connection.cursor() as cursor:
        cursor.execute("EXPLAIN " + statement)
        plan = "\n".join(row[0] for row in cursor.fetchall())

    assert "search_doc_trgm_idx" in plan, plan
    assert "Seq Scan on search_document" not in plan, plan
