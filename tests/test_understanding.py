"""Query understanding: the words of a query become filters.

The case the module exists for is «красные штаны». The colour is an inline
``select`` whose option value IS the transliterated slug of its label
(``{"label": "Красный", "value": "krasnyy"}``), so the singular folds onto
it deterministically — and the PLURAL does not, because nothing in
``text.py`` stems anything by design. That gap is the whole reason a vector
rung exists, and the reason the rung is capped, floored and refusable: a
suggestion a human reads and ignores may be wrong, a filter that silently
narrows the answer may not.

Every seam is INJECTED here — no embedder, no comm bus, no database. What
is under test is the ladder, the spans, the cap and the degradation, none
of which needs a network to be true.
"""
from __future__ import annotations

import pytest
from django.test import override_settings

from stapel_search.dto import FacetPlan
from stapel_search.understanding import OPTION_CORPUS_KIND, extract

on = override_settings(STAPEL_SEARCH={"QUERY_UNDERSTANDING": True})

#: The live stand's shape: an inline `select` whose values are the
#: transliterated slugs of their own captions, plus a `ref_select` pointing
#: at a vocabulary level nobody may enumerate.
PLAN = FacetPlan(
    slugs=("color", "condition", "model"),
    kinds={"color": "term", "condition": "term", "model": "term"},
    closed_options={"color": ("krasnyy", "sinyy"), "condition": ("novyy", "b-u")},
    option_labels={
        "color": {"krasnyy": "Красный", "sinyy": "Синий"},
        "condition": {"novyy": "Новый", "b-u": "Б/у"},
    },
    vocabulary_refs={"model": ("phone-models", "model")},
)


def no_vector(kind, q, **kwargs):
    """A vector seam that is up and honestly has nothing."""
    return [], None


def no_match(name, payload):
    return {}


def scoring_vector(space):
    """A fake ``similar``: ``{token: hit}``, everything else empty."""
    calls = []

    def _similar(kind, q, **kwargs):
        calls.append((kind, q, kwargs))
        hit = space.get(q.strip().casefold())
        return ([hit] if hit else []), None

    _similar.calls = calls
    return _similar


# ─── the deterministic rungs ────────────────────────────────────────────


@on
def test_exact_rung_folds_the_caption():
    out = extract("красный", language="ru", plan=PLAN, vector=no_vector, match=no_match)

    (chip,) = out.filters
    assert (chip.slug, chip.value) == ("color", "krasnyy")
    assert chip.method == "exact"
    assert chip.confidence == 1.0
    assert chip.applied is True
    assert chip.param == "f.color=krasnyy"
    assert chip.value_label == "Красный"
    assert chip.span == (0, 7)
    assert out.residual == ""
    assert out.degraded == ()


@on
def test_exact_rung_never_pays_the_vector_seam():
    """A claimed token is not probed: an embedding is a round trip."""
    vector = scoring_vector({})
    extract("красный", language="ru", plan=PLAN, vector=vector, match=no_match)
    assert vector.calls == []


@on
def test_translit_rung_both_directions():
    """The captions are missing, so only the codes can answer."""
    latin = FacetPlan(slugs=("color",), closed_options={"color": ("krasnyy",)})
    cyrillic = FacetPlan(slugs=("color",), closed_options={"color": ("красный",)})

    typed_cyrillic = extract(
        "красный", language="ru", plan=latin, vector=no_vector, match=no_match
    )
    typed_latin = extract(
        "krasnyy", language="ru", plan=cyrillic, vector=no_vector, match=no_match
    )

    for out, value in ((typed_cyrillic, "krasnyy"), (typed_latin, "красный")):
        (chip,) = out.filters
        assert (chip.slug, chip.value, chip.method) == ("color", value, "translit")
        assert chip.confidence == pytest.approx(0.95)
        assert chip.applied is True


@on
def test_one_slug_is_claimed_at_most_once():
    out = extract(
        "красный синий", language="ru", plan=PLAN, vector=no_vector, match=no_match
    )
    assert [chip.value for chip in out.filters] == ["krasnyy"]
    assert out.residual == "синий"


# ─── the vector rung: morphology ────────────────────────────────────────


@on
def test_vector_rung_carries_the_plural():
    """«красные» stems to nothing here by design — the net catches it."""
    vector = scoring_vector(
        {
            "красные": {
                "key": "color=krasnyy",
                "text": "Красный",
                "payload": {"slug": "color", "value": "krasnyy"},
                "similarity": 0.91,
            }
        }
    )
    out = extract(
        "красные штаны", language="ru", plan=PLAN, vector=vector, match=no_match
    )

    (chip,) = out.filters
    assert (chip.slug, chip.value, chip.method) == ("color", "krasnyy", "vector")
    assert chip.confidence == pytest.approx(0.91)
    assert chip.applied is True
    assert chip.span == (0, 7)
    assert out.residual == "штаны"
    assert [call[0] for call in vector.calls] == [OPTION_CORPUS_KIND] * 2


@on
def test_vector_hit_below_the_floor_is_a_signal_not_a_filter():
    vector = scoring_vector(
        {
            "красноватые": {
                "key": "color=krasnyy",
                "text": "Красный",
                "payload": {"slug": "color", "value": "krasnyy"},
                "similarity": 0.70,
            }
        }
    )
    out = extract(
        "красноватые штаны", language="ru", plan=PLAN, vector=vector, match=no_match
    )

    (chip,) = out.filters
    assert chip.applied is False
    assert chip.confidence == pytest.approx(0.70)
    assert chip.method == "vector"


@on
def test_vector_hit_without_a_stated_score_is_refused():
    """An invented number is worse than no filter — this lib refuses both."""
    vector = scoring_vector(
        {
            "красные": {
                "key": "color=krasnyy",
                "text": "Красный",
                "payload": {"slug": "color", "value": "krasnyy"},
            }
        }
    )
    out = extract(
        "красные штаны", language="ru", plan=PLAN, vector=vector, match=no_match
    )

    assert out.filters == ()
    assert "understanding_vector" in out.degraded
    assert out.residual == "красные штаны"


@on
def test_vector_hit_outside_the_resolved_plan_is_ignored():
    """The corpus is global; the option space is the category's."""
    vector = scoring_vector(
        {
            "красные": {
                "key": "paint=krasnyy",
                "text": "Красный",
                "payload": {"slug": "paint", "value": "krasnyy"},
                "similarity": 0.99,
            }
        }
    )
    out = extract(
        "красные штаны", language="ru", plan=PLAN, vector=vector, match=no_match
    )
    assert out.filters == ()
    assert out.degraded == ()


# ─── the vocabulary rung: 815k terms nobody may enumerate ───────────────


@on
def test_ref_select_goes_through_the_match_function():
    payloads = []

    def match(name, payload):
        payloads.append((name, payload))
        if payload["text"].casefold() != "айфон 17":
            return {"match": None}
        return {
            "match": {
                "value": "iphone-17",
                "label": "iPhone 17",
                "score": 0.93,
                "method": "exact",
            }
        }

    out = extract("айфон 17", language="ru", plan=PLAN, vector=no_vector, match=match)

    (chip,) = out.filters
    assert (chip.slug, chip.value) == ("model", "iphone-17")
    assert chip.value_label == "iPhone 17"
    assert chip.method == "exact"
    assert chip.confidence == pytest.approx(0.93)
    assert chip.param == "f.model=iphone-17"
    assert chip.span == (0, 8)
    assert out.residual == ""

    name, sent = payloads[0]
    assert name == "vocabularies.match"
    assert sent["vocabulary"] == "phone-models"
    assert sent["level"] == "model"
    assert "language" not in sent
    assert "min_score" in sent


@on
def test_match_hit_without_a_stated_score_is_refused():
    def match(name, payload):
        return {"match": {"value": "iphone-17", "label": "iPhone 17"}}

    out = extract("айфон 17", language="ru", plan=PLAN, vector=no_vector, match=match)
    assert out.filters == ()
    assert "understanding_match" in out.degraded


# ─── degradation: nothing on the query path may raise ───────────────────


@on
def test_a_raising_vector_seam_degrades_and_keeps_the_deterministic_work():
    def vector(kind, q, **kwargs):
        raise RuntimeError("embedder down")

    out = extract(
        "красный ботинки", language="ru", plan=PLAN, vector=vector, match=no_match
    )

    (chip,) = out.filters
    assert (chip.slug, chip.method) == ("color", "exact")
    assert "understanding_vector" in out.degraded
    assert out.residual == "ботинки"


@on
def test_a_raising_match_seam_degrades():
    def match(name, payload):
        raise RuntimeError("comm down")

    out = extract("красный айфон", language="ru", plan=PLAN, vector=no_vector, match=match)

    assert [chip.slug for chip in out.filters] == ["color"]
    assert "understanding_match" in out.degraded


@on
def test_a_vector_shortfall_is_reported_not_swallowed():
    def vector(kind, q, **kwargs):
        return [], "vector_suggestions"

    out = extract("ботинки", language="ru", plan=PLAN, vector=vector, match=no_match)
    assert out.filters == ()
    assert "understanding_vector" in out.degraded


@on
def test_default_seams_are_safe_without_a_bus_or_an_embedder():
    """No injection, no vector layer, no responder: an answer all the same."""
    out = extract("красный айфон", language="ru", plan=PLAN)

    assert [chip.slug for chip in out.filters] == ["color"]
    assert "understanding_match" in out.degraded
    assert "understanding_vector" in out.degraded


# ─── spans, residual, the cap, the flag ─────────────────────────────────


@on
def test_spans_index_the_raw_query():
    q = "  КРАСНЫЙ   Штаны "
    out = extract(q, language="ru", plan=PLAN, vector=no_vector, match=no_match)

    (chip,) = out.filters
    assert chip.span == (2, 9)
    assert q[chip.span[0] : chip.span[1]] == "КРАСНЫЙ"
    assert out.residual == "Штаны"


@override_settings(
    STAPEL_SEARCH={"QUERY_UNDERSTANDING": True, "UNDERSTANDING_MAX_FILTERS": 1}
)
def test_the_cap_demotes_rather_than_drops():
    out = extract(
        "красный новый", language="ru", plan=PLAN, vector=no_vector, match=no_match
    )

    assert [chip.slug for chip in out.filters] == ["color", "condition"]
    assert [chip.applied for chip in out.filters] == [True, False]


def test_the_flag_off_extracts_nothing():
    out = extract(
        "красные штаны", language="ru", plan=PLAN, vector=no_vector, match=no_match
    )
    assert out.filters == ()
    assert out.residual == ""
    assert out.degraded == ()


@on
def test_an_empty_query_is_an_empty_extraction():
    out = extract("   ", language="ru", plan=PLAN, vector=no_vector, match=no_match)
    assert out.filters == ()
    assert out.residual == ""


@on
def test_a_plan_with_no_option_space_keeps_the_whole_query_as_text():
    """An unresolved category is not an error — it is a query with no axes."""
    out = extract(
        "красные  штаны", language="ru", plan=FacetPlan(), vector=no_vector, match=no_match
    )
    assert out.filters == ()
    assert out.residual == "красные штаны"
    assert out.degraded == ()


@on
def test_the_scope_rides_on_the_answer():
    out = extract(
        "красный",
        language="ru",
        plan=PLAN,
        category_path=("46", "48"),
        vector=no_vector,
        match=no_match,
    )
    assert out.category_path == ("46", "48")


# ─── the alias rung: the only route to a phonetic brand ──────────────────


@on
def test_alias_rung_reaches_an_option_the_letter_table_cannot():
    """«бу» is not a transliteration of ``b-u`` — it is a curated equivalent.

    ``text.transliterate("бу")`` is ``"bu"``, which is not the option code,
    so without the dictionary this option is unreachable from the word a
    reader actually types.
    """
    from stapel_search.text import transliterate

    assert transliterate("бу") != "b-u"

    answer = extract("бу", language="ru", plan=PLAN, vector=no_vector, match=no_match)
    hit = {f.slug: f for f in answer.filters}["condition"]
    assert (hit.value, hit.method, hit.applied) == ("b-u", "alias", True)
    assert hit.param == "f.condition=b-u"


@on
def test_the_vocabulary_rung_asks_again_in_the_catalogues_own_script():
    """«сяоми» must reach «Xiaomi», and only the equivalents get it there.

    Measured on this stand: «сяоми»~«Xiaomi» is 0.738 in the embedding
    space while «сяоми»~«Сом» is 0.856, so the vector rung ranks a fish
    first. The curated group is the difference between the right filter
    and the wrong one.
    """
    asked = []

    def match(name, payload):
        asked.append(payload["text"])
        if payload["text"] == "xiaomi":
            return {"value": "xiaomi", "label": "Xiaomi", "score": 0.99,
                    "method": "exact"}
        return {}

    answer = extract("сяоми", language="ru", plan=PLAN,
                     vector=no_vector, match=match)

    # Asked as typed FIRST, then through the group — never only the alias.
    assert asked[0] == "сяоми"
    assert "xiaomi" in asked

    hit = {f.slug: f for f in answer.filters}["model"]
    assert (hit.value, hit.method, hit.applied) == ("xiaomi", "alias", True)
    # The span is what the reader typed, not the form that matched.
    assert hit.span == (0, 5)


@on
def test_a_latin_query_is_not_asked_twice():
    """No group to apply means no second round trip — the budget is real."""
    asked = []

    def match(name, payload):
        asked.append(payload["text"])
        return {}

    extract("zzzz", language="ru", plan=PLAN, vector=no_vector, match=match)
    assert asked == ["zzzz"]


# ─── a bare numeral is not a filter ──────────────────────────────────────


@on
def test_a_bare_numeral_never_becomes_a_filter_on_its_own():
    """«айфон 17» must not filter on a column that happens to have a 17.

    Measured on a 20k eval corpus: the bare «17» matched at confidence 1.0
    on `screen_diagonal`, `rim_diameter`, `residual_tread` and three more,
    and recall on the query fell from 1.00 to 0.00. A wrong applied filter
    is indistinguishable from an empty catalogue.
    """
    plan = FacetPlan(
        slugs=("screen_diagonal", "rim_diameter"),
        kinds={"screen_diagonal": "term", "rim_diameter": "term"},
        closed_options={"screen_diagonal": ("17",), "rim_diameter": ("17",)},
        option_labels={"screen_diagonal": {"17": "17"}, "rim_diameter": {"17": "17"}},
    )
    answer = extract("айфон 17", language="ru", plan=plan,
                     vector=no_vector, match=no_match)
    assert answer.filters == ()
    # And it is still TEXT, so the engine can still match it.
    assert "17" in answer.residual


@on
def test_the_numeral_still_reaches_a_vocabulary_phrase():
    """The guard refuses a numeral STANDING ALONE, not «айфон 17» as a term."""
    seen = []

    def match(name, payload):
        seen.append(payload["text"])
        if payload["text"].casefold() == "айфон 17":
            return {"value": "iphone-17", "label": "iPhone 17", "score": 0.98,
                    "method": "exact"}
        return {}

    answer = extract("айфон 17", language="ru", plan=PLAN,
                     vector=no_vector, match=match)
    hit = {f.slug: f for f in answer.filters}["model"]
    assert (hit.value, hit.applied) == ("iphone-17", True)
    assert "айфон 17" in seen


# --------------------------------------------------------------------------
# a slug fed by MORE THAN ONE vocabulary
# --------------------------------------------------------------------------
#
# A pets root draws its plan from its children, and those children answer
# `breed` out of DIFFERENT dictionaries — cats and dogs. Such a slug has no
# single address, so it is absent from `vocabulary_refs` (0.16.6) and this
# rung, which reads that map to learn WHERE to send a phrase, skipped it
# entirely: a breed typed at a root won no chip at all.
#
# The decision of 2026-09-14 is FIRST CONTRIBUTOR ONLY — see MODULE.md. The
# phrase goes to the busiest declaring category's dictionary and to no other,
# which costs exactly what one dictionary cost before and keeps the same rule
# the captions already use. It is deliberately partial, and the tests below
# pin the CHOICE, not only the behaviour: the second one fails the day
# someone widens this to every contributor without restructuring the shared
# `_MATCH_CALL_BUDGET`, which is the failure this policy exists to refuse.

#: A pets root: one axis, two dictionaries, busiest declarer first.
UNION_PLAN = FacetPlan(
    slugs=("breed",),
    kinds={"breed": "term"},
    vocabulary_sources={
        "breed": (("cats-212", "Breed"), ("dogs-215", "Breed")),
    },
)


def _breed_seam(terms):
    """A match seam over ``{vocabulary: {phrase: value}}``, recording calls."""

    def match(name, payload):
        match.calls.append((payload["vocabulary"], payload["level"], payload["text"]))
        value = (terms.get(payload["vocabulary"]) or {}).get(
            payload["text"].casefold()
        )
        if not value:
            return {"match": None}
        return {"match": {"value": value, "label": value, "score": 0.97,
                          "method": "exact"}}

    match.calls = []
    return match


@on
def test_a_union_slug_reaches_its_busiest_dictionary_at_all():
    """Before the decision this slug was skipped: no call, no chip, and a
    reader typing a breed at a pets root got nothing."""
    match = _breed_seam({"cats-212": {"бенгальская": "bengalskaya"}})

    out = extract("бенгальская", language="ru", plan=UNION_PLAN,
                  vector=no_vector, match=match)

    (chip,) = out.filters
    assert (chip.slug, chip.value) == ("breed", "bengalskaya")
    assert match.calls, "the rung asked somebody"
    assert match.calls[0][0] == "cats-212"


@on
def test_a_union_slug_asks_the_first_contributor_and_no_other():
    """The policy, pinned where it costs something.

    «такса» is in the DOG dictionary and in no other, and the answer is no
    chip — not a chip from the second contributor. That is the bounded loss
    the decision accepts (text search still finds the listing; what is lost
    is the filter), and asserting it here is what makes the decision
    revisitable rather than accidental: widening the rung to every
    contributor turns this test red, which is the conversation we want to
    have before the shared call budget is spent across N dictionaries.
    """
    match = _breed_seam({"dogs-215": {"такса": "taksa"}})

    out = extract("такса", language="ru", plan=UNION_PLAN,
                  vector=no_vector, match=match)

    assert list(out.filters) == []
    assert match.calls, "the first contributor was still asked"
    asked = {call[0] for call in match.calls}
    assert asked == {"cats-212"}, asked
    assert "dogs-215" not in asked


@on
def test_a_union_slug_costs_what_one_dictionary_costs():
    """No change to `_MATCH_CALL_BUDGET` and none to its spending: a union
    slug is one level's worth of round trips, exactly as a single-dictionary
    slug is. This is the half of the decision that is about cost."""
    union = _breed_seam({})
    single = _breed_seam({})

    extract("такса", language="ru", plan=UNION_PLAN, vector=no_vector, match=union)
    extract(
        "такса",
        language="ru",
        plan=FacetPlan(
            slugs=("breed",),
            kinds={"breed": "term"},
            vocabulary_refs={"breed": ("cats-212", "Breed")},
        ),
        vector=no_vector,
        match=single,
    )

    assert len(union.calls) == len(single.calls)


@on
def test_the_match_payload_passes_the_installed_callees_schema():
    """Through the real ``comm.call``, which validates against the schema
    ``stapel-vocabularies`` ships and registers for its own Function. A mock
    seam accepts any key; that schema refuses unknown ones."""
    import importlib.util
    import json
    from pathlib import Path

    from stapel_core.comm import register_function
    from stapel_core.comm.registry import function_registry

    # Located rather than imported: the package is not in INSTALLED_APPS.
    spec = importlib.util.find_spec("stapel_vocabularies")
    assert spec is not None, "test dependency stapel-vocabularies is missing"
    root = Path(spec.submodule_search_locations[0])
    schema = json.loads(
        (root / "schemas/functions/vocabularies.match.json").read_text("utf-8")
    )
    received = []

    def provider(payload):
        received.append(payload)
        return {
            "matched": True,
            "code": "iphone-17",
            "label": "iPhone 17",
            "score": 1.0,
            "method": "exact",
        }

    function_registry._providers.pop("vocabularies.match", None)
    function_registry._schemas.pop("vocabularies.match", None)
    register_function("vocabularies.match", provider, schema=schema)
    try:
        out = extract("айфон 17", language="ru", plan=PLAN, vector=no_vector)
    finally:
        function_registry._providers.pop("vocabularies.match", None)
        function_registry._schemas.pop("vocabularies.match", None)

    assert "understanding_match" not in out.degraded
    assert received, "the payload never reached the provider"
    assert [(chip.slug, chip.value) for chip in out.filters] == [
        ("model", "iphone-17")
    ]
