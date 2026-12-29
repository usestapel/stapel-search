# Changelog

All notable changes to stapel-search are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.18.9] — 2026-12-30

Patch. No new migration, no settings change, the same response keys.

### Fixed

- **`count` no longer depends on `limit`** (since 0.2.0). On the Postgres
  backend, whether a query is widened to the similarity arm was decided by the
  number of rows on the PAGE being under `TYPO_FALLBACK_THRESHOLD`. A query
  with at least that many stemmed matches was widened whenever `limit` was
  smaller than the threshold, and on any later page holding fewer rows than
  it: `count` answered the wider set with `exact_total: true`. The decision is
  now taken over the whole candidate set.
- **Paging ends, and collects each row once** (since 0.1.0). Three causes: a
  walk could switch arms between pages; the anchor carried a score or distance
  rounded to six places, so among equal scores a page repeated for ever or
  rows were skipped; and `freshness_decay` read a different clock on each
  request.
- A later page of a search whose extracted filters matched nothing is now a
  page of the same plain-text answer as the first one.
- An anchor past the end no longer raises `count` to its offset when the
  backend's total is exact.
- A malformed anchor is a 400 where it answered 500 or 503 before: a number
  out of range, very deep JSON, a value of the wrong type for the sort. Values
  of the right type that the database cannot hold (a date at the edge of the
  calendar with an offset, a decimal of thousands of places) still answer 503;
  no page hands out such an anchor.

### Upgrade

No action. A host notices:

- with `limit` below the threshold (default 3), and on short later pages, a
  query with enough stemmed matches now returns only those: a smaller `count`,
  and weak matches no longer appear on any page;
- `next_anchor` is a different opaque string: it carries the first page's
  clock, and scores through a walk are measured at it. An anchor's clock is
  honoured up to 300 s ahead of the host serving the page, so hosts may differ
  by that much;
- `SearchQuery` and `Cursor` have an optional `as_of` as their last field;
- a backend of your own whose hits have a `sort_value` that is a list, a dict
  or, for relevance, not a number: page two now answers 400, so give a number
  or a string that suits the sort;
- an anchor issued by 0.18.8 still works. It resumes after the row it names, as
  that row sorts at the time of the request (at its recorded value if the row
  has left the index). One issued inside a widened walk of a query that is no
  longer widened continues with the stemmed matches that sort after it. On 20
  equal documents, `limit=3`, a page from an anchor without a clock sends more
  statements than one from a 0.18.9 anchor: 8 against 7 for a stemmed query,
  16 against 14 for a widened one.

### Measured

PostgreSQL 16.15, one corpus of 20,000 documents (a two-word title and 25
random seven-letter words; `bicycle` heads 7, `bicyclette` 80, `phone` about
2,000; `bicycel` is the misspelled word), default settings,
`search()` in one process, median of 7 runs; statements and SQL time,
0.18.8 → 0.18.9:

| request | statements | SQL time, ms |
|---|---|---|
| 7 stemmed matches, `limit=1` | 11 → 8 | 13.2 → 4.2 |
| 7 stemmed matches, `limit=24` | 7 → 7 | 4.0 → 3.6 |
| 1999 stemmed matches, `limit=1` | 11 → 8 | 157 → 26 |
| 1999 stemmed matches, `limit=2`, page 2 | 11 → 8 | 198 → 54 |
| a misspelled word, `limit=24` | 11 → 11 | 13.9 → 15.4 |
| a misspelled word, `limit=2`, page 2 | 10 → 12 | 13.8 → 15.4 |
| no words, `limit=24` | 5 → 5 | 24.8 → 25.4 |

On this corpus the misspelled word's second page was empty on 0.18.8 (rows skipped by the
rounded anchor); it now sends the statement that reads its rows, and one that
counts the stemmed matches. The difference in statements on that row depends on
the data: another corpus gave 11 → 12.

### Not fixed

The Postgres backend ignores `direction=prev` and answers the following rows
(since 0.1.0). `MAX_RESULT_WINDOW` still refuses a page past the window.

## [0.18.8] — 2026-12-29

Patch. No new migration, no API or settings change.

### Fixed

- **A widened search can match by similarity once and reuse the matches.**
  `search()` resolves the matching ids and its statements read `d.id = ANY(...)`,
  each still applying all of its own filters. The ids live for that one call.

Results are identical to 0.18.7 for a corpus that does not change during the
search. A document indexed or edited while a search runs is matched by
similarity as of the resolving statement; visibility and every filter are still
read by each statement.

### Measured

PostgreSQL 16, 200 documents, a synonym dictionary,
`TYPO_FALLBACK_THRESHOLD=10`, `MAX_FACET_FIELDS=24`, `GEO_BANDS` on. Statements
of one `search()` call, `BEGIN`/`COMMIT` and threshold settings included, for a
word that takes the similarity arm; 0.18.7 → 0.18.8 (statements evaluating the
predicate in brackets):

| request | statements |
|---|---|
| `facets=` with 2 slugs, and with 23 slugs | 27 → 16 (6 → 1) |
| same word, geo bands, three vocabulary-backed groups counted | 37 → 26 (9 → 1) |
| one facet filter, three vocabulary-backed groups counted | 33 → 26 (6 → 2) |
| two facet filters, three vocabulary-backed groups counted | 33 → 33 (6 → 6) |
| one range filter, or two, `facets=` with 2 slugs | 27 → 16 (6 → 1) |
| two range filters, `facets=off` | 20 → 13 (4 → 1) |
| two range filters, no `facets=`, three vocabulary-backed groups counted | 33 → 26 (6 → 2) |
| one facet filter and one range filter, `facets=` with 2 slugs | 27 → 27 (6 → 6) |
| one facet filter the plan does not count, no `facets=` | 19 → 19 (4 → 4) |

One evaluation, loaded machine, random text of about 1 KB per row:

| rows, matching | statement | time |
|---|---|---|
| 1,000, 41 | similarity comparisons without `%>`, sequential scan | 233 ms |
| 1,000, 41 | the same with `%>`, sequential scan | 250 ms |
| 1,000, 41 | text predicate with `tsquery`, GIN indexes chosen by the planner | 24 ms |
| 20,000, 7,397 | text predicate with `tsquery`, GIN indexes | 3.6 s |

### Not improved

- two or more facet filters, or a facet filter together with a range filter;
- a facet filter the facet plan does not count;
- more than 20,000 similarity matches: the attempt to resolve the ids is one
  evaluation on top of 0.18.7's;
- a backend verb called directly, outside `search()`.

With one filter that the facet plan counts or bounds and no `facets=` in the
request there are two evaluations where a category rollup is taken before the
plan is known (the category's own plan does not fill `MAX_FACET_FIELDS` and
`FACET_EVIDENCE_CATEGORIES` > 0), otherwise one.

### Corrections to the 0.18.7 notes

Three of its statements were broader than what was measured: "every one of its
statements read the whole table", "evaluates the similarity predicate fewer
times per search" and "a widened search on a large table is still slow". Read
the measurements and the list above in their place.

## [0.18.7] — 2026-12-29

Patch. No new migration, no API or settings change, same results.

### Fixed

- **Facet counting costs one statement, not two per facet.** A search with many
  facets sent the whole candidate predicate twice for each of them. All
  candidate sets (one, plus one per active facet filter) and all buckets now
  come from a single statement. Above `FACET_CANDIDATE_CAP` two more are sent,
  and slugs that share a candidate set now share one `TABLESAMPLE` sample.
- **The typo arm can use the trigram index.** It compared
  `word_similarity()` with the threshold, which no index serves, so a widened
  search (a typo, a rare synonym expansion) could use neither GIN index, and
  without another selective filter every one of its statements read the whole
  table. It now asks `%>` as well, served by `search_doc_trgm_idx`; the
  function comparison stays as the exact test. PostgreSQL still reads a small
  table whole.
  **The limit:** this release evaluates the similarity predicate fewer times
  per search; one evaluation is not faster on a table where many rows truly
  match, so a widened search on a large table is still slow.
- **`pg_trgm` is looked up once per process and database**, not once per
  predicate. Only presence is remembered: installing the extension later needs
  no restart. After *dropping* it, restart or call
  `stapel_search.backends.reset_backend_cache()`.

### Upgrade note

- Nothing to run. The index is the one migration 0002 creates; a database where
  0002 ran without `pg_trgm` still needs the statement in the 0.18.6 note.
- A widened search sets `pg_trgm.word_similarity_threshold` locally in a short
  transaction (a savepoint inside yours) and restores the previous value.

## [0.18.6] — 2026-12-23

Patch. No new migration, no API change.

### Fixed

- **A gated dependent group keeps its name.** A group waiting for its parent's
  choice is not counted, and on a widened (`facet_meta.plan: "evidence"`) plan
  the coverage floor read that as zero coverage: it listed the group in
  `facet_meta.withheld` and stripped `label`, `vocabulary`, `level` and option
  names, while the group still came back in `facets` — so a client printed the
  raw key. The floor now skips gated groups.
- **Query understanding can resolve vocabulary terms.** The
  `vocabularies.match` payload carried `language`, which no released
  `stapel-vocabularies` (0.2.0 – 0.4.5) declares; its schema refuses unknown
  keys, so every lookup failed and the answer carried
  `degraded: ["understanding_match"]`. The key is no longer sent. Nothing that
  worked is lost: the callee takes no language and matches a term's code and
  canonical label.
- **Migration 0002 survives a refused `pg_trgm`.** A failed
  `CREATE EXTENSION` aborted the transaction, so the fallback it was caught for
  never ran and `migrate` failed. The extension and the trigram index now each
  run in a savepoint. This edits an existing migration and changes failure
  handling only: a database that already applied 0002 does not run it again,
  and a database with the extension ends up with the same schema as before.

### Upgrade note

- **Search results change for hosts with query understanding enabled.** With
  `STAPEL_SEARCH["QUERY_UNDERSTANDING"]` on, resolution of vocabulary terms
  takes effect for the first time: recognised words become applied filters, and
  each search makes vocabulary lookup calls. Until this release every lookup
  failed validation and the feature was silently degraded. Filters recognised
  from a category's own options did not depend on the lookup.
- `facet_meta.withheld` no longer lists gated groups, and their entries in
  `facet_labels` now carry their name and vocabulary address.
- A custom `UNDERSTANDING_MATCH_FUNCTION` no longer receives `language`.
- If 0002 completed without `pg_trgm`, installing the extension later does not
  create the trigram index. Run `CREATE INDEX IF NOT EXISTS
  search_doc_trgm_idx ON search_document USING gin (text_plain gin_trgm_ops);`.
- If the database role may not create the `pg_trgm` extension, the migration now
  completes without the trigram index; the system check `stapel_search.E003` is
  an Error, so the next `manage.py migrate` and `check` exit 1 until the
  extension exists. Create the index with the statement above.
- The test suite now needs `stapel-vocabularies` installed.

## [0.18.5] — 2026-12-16

Patch. No migration, no API change (`docs/schema.json` is unchanged), no
consumer edit. Requires stapel-core 0.105.0.

- **`SearchDocument.card` is declared exempt from CDN claims**
  (`CDN_EXEMPT_FIELDS`): it is a derived copy of the source entity's card, and
  its `image` / `images` refs are claimed by the entity that owns them.
  Declaring it keeps stapel-core's `cdn_claims_audit` (and the E003 boot check)
  clean. No other model in this module holds a ref; nothing here claims.
- No upgrade step: the module claims nothing, so no `cdn_claims_sync` is needed.

## [0.18.4] — 2026-11-20

Patch. No migration, no consumer edit. Requires stapel-core 0.99.1.

- `docs/errors.json` lists core's `error.400.too_many_ids` (stapel-core
  0.99.1); `make contract-check` was red against it.
- **Wire gate on every caller state** (`tests/test_contract_wire.py`): each
  recipe request is replayed with no session, as a guest and as a stranger,
  and every answer is validated against `schema.json` and `schema.v2.json`
  (`tests/_contract_gates_next.py`, a verbatim copy of the stapel-tools gate
  until it is released). No finding.

## [0.18.3] — 2026-11-20

Patch. No migration, no consumer edit. Requires stapel-core 0.99.0.

- **Contract profile 2:** `docs/schema.v2.json` (stapel_tools.codegen
  `contract_profile=2`) beside the unchanged-profile `docs/schema.json`, for a
  native client generator: bearer scheme, public operations from the running
  permission stack, error codes bound per response (`x-stapel-errors`).
  Committed-artifact and `make contract-check` lists include it.
- Gates (`tests/test_contract_profile2.py`, on stapel-tools 0.84.0's
  `contract_gates`): `schema.v2.json` is profile 2 of the same surface with
  bound codes drawn from `errors.json`; every example in both documents
  validates against its schema (inversion included); no `@action` declares a
  permission, authenticator or throttle its mount never runs. Search mounts no viewsets; the roster asserts that.

## [0.18.2] — 2026-10-22

### Fixed — `W003` fires when there is no beat schedule at all

The check stayed quiet when `CELERY_BEAT_SCHEDULE` was absent, which is what a
generated app ships, so `search_reindex_stale` never ran and nothing caught the
index up after a lost event. It now warns; a deployment that runs the callable
from cron or a systemd timer adds `stapel_search.W003` to
`SILENCED_SYSTEM_CHECKS`.

## [0.18.1] — 2026-09-18

### Fixed — `/suggest` sent a string in `CategorySuggestion.id`, which is declared an integer

Patch, no migration, no shape change: the contract already said `integer` and
now the wire agrees. Descriptions change in `docs/schema.json` (the `id` and
`degraded` help), nothing else.

A goods-driven row — the half of the type-ahead that runs when no category
NAME matched, which is the ordinary case for a brand query — derived its `id`
from the leaf of the indexed category path and wrote

```python
"id": int(leaf) if leaf.lstrip("-").isdigit() else leaf
```

so the field's TYPE was a function of the data. A client generated from the
contract parses `id` as a number and got a string on every index whose paths
are not ids. The drift gate could not see it: `docs/schema.json` and the
annotation it is emitted from agree, and only `tests/test_contract_wire.py`
drives the real view and validates the body it gets.

A category id is an integer (`categories.names` resolves nothing else), and
the path leaf is the only place this half can learn one. So a leaf that is
not an id yields **no row**, with **`category_listing_ids`** in `degraded[]`
— the shortfall is declared like every other one in this module rather than
papered over with a segment in an integer field, and never with an invented
id. The drop is per row: the resolvable destinations in the same answer are
still offered.

**Who sees a change.** An index loaded with id paths — what
`categories.path` builds and what the fleet runs — is unaffected, and its
rows now carry a true `int` in `id` instead of one only when the digits
allowed. An index loaded with slug paths loses its goods-driven rows and
gains the marker that says why; the name-matched half, the `terms` half and
every count are untouched.


## [0.18.0] — 2026-09-18

Minor: the panel learns the dependency the schema has always declared and the
posting form has always honoured. New wire fields, no removals.

### One field, two halves of one product, two answers

`OptionsRef.parentFeature` says a feature's codes are restricted to the
children of a sibling feature's chosen term: brand -> model, make -> model ->
generation, vehicle type -> body type. The compose form reads it and does not
offer the child until the parent carries a value. `facets.facet_plan` did not
read it at all — it builds every group from the index independently — so the
SERP listed every model of every brand above a reader who had chosen no
brand. The same declaration, obeyed on one side of the product and invisible
on the other.

### Staged, not hidden

`STAPEL_SEARCH["DEPENDENT_FACETS"]` is `"staged"` (default) or `"flat"`, and
the answer says which in `facet_meta.dependent_facets` under BOTH values — a
client that has to guess the mode hides a panel the server sent.

Under `staged`, a group whose parent carries no value comes back PRESENT,
empty and `gated: true`, and **no aggregation is requested for it**: the
saving is real, not cosmetic. Absent would have read as "this leaf has no
model filter", which is why it is present and empty instead. Choose the
parent and the group returns with that parent's children — the parent's own
filter already narrows the aggregation to them, so nothing new is computed.

A request that filters on the CHILD and not the parent — a bookmark, an
address an older panel wrote — keeps its filter and keeps its options, and is
flagged `parent_missing: true` so the client can draw the parent group open
beside it. Dropping the filter would answer a wider page than the link asked
for, which is the most expensive kind of wrong answer. Nothing infers the
parent from the child: `model=iphone-13` implies `brand=apple` only to a
vocabulary walk, and this release does not do one.

`flat` is the pre-0.18 answer byte for byte, with `depends_on`, `gated` and
`parent_missing` absent from `facet_labels` entirely.

### General before specific, in the order too

A gated filter drawn ABOVE the one that unlocks it reads as a broken panel
rather than as an order, so `facets.order_dependents` moves a dependent to
directly below its parent before the `MAX_FACET_FIELDS` budget is cut — a
schema that already reads general-before-specific comes back untouched, slugs
in between included.

### Wire

`facet_labels[<slug>]` gains `depends_on` (the parent's slug, or `null`),
`gated` (bool) and `parent_missing` (present and true only for the deep-link
case). `facet_meta` gains `dependent_facets`. Nothing was removed and no
existing field changed shape.

### Checks

- `stapel_search.E005` — `parentFeature` names a slug that is in no feature of
  the same leaf. Under `staged` that group can never be opened by anybody.
- `stapel_search.W011` — a leaf authors the dependent above its parent. The
  answer moves it below; the schema is where it gets fixed, because the
  posting form draws from the same schema.
- `stapel_search.E006` — `DEPENDENT_FACETS` is neither `staged` nor `flat`. A
  typo that quietly read as the default would hide a panel.

Both schema checks read the leaves the INDEX holds documents in (bounded at
`checks.MAX_CHECKED_CATEGORIES`, revision-cached through the same
`categories.features` path the plan uses). No database and no provider yields
nothing rather than a crash — but also rather than a green.

## [0.17.2] — 2026-09-15

Patch: the other half of the panel gets the same rule, and a gate so the two
halves cannot drift apart again.

### An answer that asserted an axis it could draw nowhere

The floor is asked its question twice per answer — once of the bucket lists,
once of the measured ranges. 0.17.0 and 0.17.1 taught the FIRST one that a low
count is two different sentences and left the second on the flat floor.

On the live flats parent that produced an axis in neither column.
«Площадь кухни» is an `int`: declared by 30 of 34 candidates' categories and
carried by 7.

  - the GROUP floor, newly narrowed, kept it — so it came back in `counted`
    as five bare integers;
  - no client draws a bucket list for a numeric axis (`int` is not in
    `FACETABLE_FEATURE_TYPES` — a number is narrowed with two bounds), so the
    group half was undrawable by construction;
  - the RANGE floor, untouched, withheld it at 7 < 0.6 x 34.

The answer said the axis was there and a walker searching the whole DOM for
it found nothing. Nothing was red: both halves were individually correct by
their own rule, and the defect lived exactly in the gap between two rules
that were supposed to be one.

`_withheld_ranges` now reads `declared_for` through the same predicate as the
group half. `kitchen_space` (30 of 34 declared, 7 carried) keeps its range;
`living_space` (34 declared, 0 carried) stays withheld, because 0 documents is
not "most sellers left it blank" — there is nothing behind it to filter to.

### The gate

`assert_every_counted_axis_is_drawable` asserts over the WHOLE plan that every
axis in `counted` has at least one drawable half: a group only if the feature
type is one a client builds buckets for, a range only if it is not withheld.
It runs against the flats fixture — which is the live parent leaf for leaf,
including its three `int` area axes — so it is the instance rather than an
analogue, and against a second corpus so it is not one page's assertion.

Against the pre-0.17.2 floor it fails naming the slug, its type, its bucket
count and the withheld row. A rule taught to one half of a two-half panel is
now something the suite refuses to ship.

## [0.17.1] — 2026-09-14

Patch: "every candidate's category declares it" is a SHARE, not an equality.

0.17.0 gave a leaf-declared axis its own floor when `declared_for` equalled
the candidate count. Deployed against the reference stand, that test was too
strict to fire on the page it was written for. The flats parent's 34
candidates span FOUR leaves, and the smallest — 4 documents, the "rent from"
leaf — declares neither the bathroom axis nor the kitchen-area one. At 30 of
34 both fell back into the union branch and were hidden again, exactly as
before the change.

0.88 and 1.00 are the same sentence about a catalogue. The predicate is now
`declared_for >= FACET_LEAF_DECLARED_SHARE * candidates`, and 0.85 is where
the measured stand splits:

| axis | declared_for | share | coverage | outcome |
| --- | --- | --- | --- | --- |
| bathroom | 30 of 34 | 0.88 | 18 | kept |
| kitchen area | 30 of 34 | 0.88 | 7 | kept |
| sale method | 21 of 34 | 0.62 | 12 | withheld — union |

The sale-method axis staying out is the half that makes the split right:
only the selling side of the catalogue has sale options, so a low count
there really does mean "this filter applies to few of these listings".

The guard is unchanged where it was written to bite: a laptops `cpu` filled
by one of nine is 0.11 and still loses, and the four guard tests are still
unedited.

The fixture now reproduces the live parent leaf for leaf — four children with
the measured document counts (14/9/7/4) and the measured declaring sets — and
was run RED against 0.17.0's equality test before going green.

## [0.17.0] — 2026-09-14

Minor: the coverage floor learns which of two sentences a low count is, and
the panel is ordered by the coverage it MEASURED rather than the one it
predicted.

### The floor was answering the wrong question

`FACET_MIN_COVERAGE` withholds a facet group whose buckets cover too little
of the candidate set. On the reference stand's flats parent that withheld the
bathroom axis (18 of 34), the sale-method axis (12) and the kitchen-area axis
(7), and a rail the reference draws at 26 sections stood at 18.

A low count is two different sentences and the floor could only read one:

  - **"this filter applies to few of these listings"** — the axis belongs to
    a minority of the children under a parent. Offering it costs a real axis
    its budget slot. This is the case the floor was written for, and the
    reason it exists is unchanged: a laptops `cpu` filled by one of nine is
    an axis that narrows to a single row.
  - **"most sellers left it blank"** — every candidate's category declares
    the axis, and the people who did fill it can still be filtered to. That
    is a working filter, and the floor was deleting it.

`FacetPlan` now carries `declared_for` — the documents whose category
declares each slug, which the planner already computed as `_Fold.weight` and
threw away. When it equals the candidate count, every candidate's category
declares the axis, and the floor becomes `coverage >= 0.15 * declared_for`
AND at least 2 documents. Below it, the union case, the original threshold
stands unchanged.

Unknown means unchanged: a plan with no weight recorded falls through to
exactly the rule that stood before. Defaulting it to the candidate count
would have silently disabled the floor wherever the number was missing.

### Ordered by measurement, not by prediction

`evidence_plan` ranks before anything is counted, from a prediction —
documents whose category DECLARES a slug. Once the counts exist the same
quantity is available measured, so the BORROWED half of the plan is now
ordered by it, descending. A sparse axis admitted by the narrowed floor sits
low, where a phone's tail-fold takes it first.

The authored half is untouched: a page that has a schema is drawn in that
schema, and a widened plan may add axes below it but may not reshuffle it.

### Notes

- Both changes were run RED against the pre-change module before going
  green, on a fixture that reproduces the live shape — a PARENT over two
  children, which is what `/c/kvartiry` is. A fixture built on a single leaf
  cannot fail: `plan.evidence` excludes the queried category's own slugs, so
  a leaf's own axes were never governed by the floor at all.
- The four existing guard tests are unedited and still pass; their argument
  survives the narrowing (1 of 9 is 0.11 and still loses).

## [0.16.8] — 2026-09-14

Patch, and the last reader of `vocabulary_refs` that 0.16.6 left narrower
than its call site meant. `understanding._vocabulary_rung` reads that map to
learn WHERE to send an unclaimed query phrase, so a slug fed by several
dictionaries — no single address — was skipped entirely and a breed typed at
a pets root won no auto-applied chip.

Unlike the cap in 0.16.7 this was never a wrong predicate: the rung genuinely
needs ONE level to send a phrase to, and a union has none. What was missing
was a policy, and guessing it would have cost something either way. It is now
decided and recorded in `MODULE.md` with its bound and the conditions that
would revisit it.

- **A union slug asks the FIRST contributing dictionary in fold order — the
  busiest declaring category's — and no other.** Cost is identical to a
  single-dictionary slug's, so `_MATCH_CALL_BUDGET` (eight round trips for
  the whole query, slug loop on the outside) is untouched; trying every
  contributor would let a root over twenty children spend all eight on one
  slug and starve the rest. It is also the rule the CAPTIONS of a union group
  already use since 0.16.6, so such a group answers with the busiest
  category's word in both places rather than in one and not the other.
- What the choice costs, stated rather than discovered: a phrase belonging to
  a non-busiest child finds no filter. The text search still finds the
  listing, so what is lost is the chip, not the page — and the loss is silent,
  which is why it is written down.
- The later shape is kept in `MODULE.md` rather than lost: every contributor
  under a per-slug sub-budget, triggered by evidence that such phrases are
  typed at roots often enough to be noticed. A decision whose alternative is
  lost is one nobody can revisit.
- New tests pin the CHOICE, not the behaviour: a union slug is reached at all;
  a term held ONLY by the second contributor yields no chip and that
  dictionary is never asked; and a union slug costs the same number of round
  trips as a single-dictionary one. The second goes red the day someone
  widens the rung without restructuring the budget, which is the conversation
  the policy exists to force.
- No wire change.

## [0.16.7] — 2026-09-14

Patch, and the second half of 0.16.6. A group fed by more than one
vocabulary got its captions back in 0.16.6 and was still sized as if it had
none: `bucket_limit` asked whether a slug was vocabulary-backed by looking it
up in `vocabulary_refs`, which until 0.16.6 meant exactly that and afterwards
means "has exactly ONE vocabulary". So the union group was cut at
`MAX_FACET_VALUES` (200) while each of its children got
`MAX_FACET_VALUES_VOCABULARY` (1000) — and a pets root over a cat breed level
and a dog one holds strictly MORE terms than either child. The one group that
most needed the larger cap was the one excluded from it, and a rail that
filters the bucket list can only filter what it was sent.

- `backends/_shared.bucket_limit` keys on `facets.vocabulary_addresses(plan)`
  — the view that knows "this slug is vocabulary-backed" for the single and
  the union case alike. Same two caps, same rule; only the predicate moved.
  The `groups` list in `services.search` is routed through the same view, so
  "vocabulary-backed" is asked in one place.
- The cap also feeds the coverage floor (a bucket list at its cap makes
  coverage a FLOOR, not a measurement, and a group is not withheld on a
  floor), so a union group was additionally at risk of being withheld on a
  number that could not establish it.
- Audit of every other reader of `vocabulary_refs`, in `MODULE.md`: three ask
  WHICH dictionary and are correct as they stand.
  `understanding._vocabulary_rung` asks which dictionary to send an unclaimed
  phrase to, under a hard ceiling of eight comm round trips per query, and is
  deliberately unchanged — a union slug has no one level, and letting one
  slug spend the whole budget across twenty dictionaries is a policy question,
  not a change of predicate. What a reader loses today is an auto-applied
  chip on a root, not the page.
- No wire change: `docs/schema.json` is untouched.
- New tests: a union group's cap is the vocabulary cap, asserted against the
  SETTING rather than against `1000`, with the single-dictionary child as the
  control; and through the front door, a root over two dictionaries answers
  with all six counted breeds where the inline cap of three would have shown
  three.

## [0.16.6] — 2026-09-14

Patch. A facet group whose values come from MORE THAN ONE vocabulary shipped
an EMPTY caption map, so a storefront printed raw slugs where a reader should
see words. Measured on a live stand: `/c/zhivotnye` is a pets root whose
children use different breed dictionaries, and one page load asked two
questions —

    ?category=142       (the root)  facet_labels.breed.values: {}
    ?category=142/144   (the cats child)
                        facet_labels.breed.values: {"bengalskaya": "Бенгальская",
                        "meyn-kun": "Мейн-кун"}

— so «Порода» offered `bengalskaya`, `nemeckaya-ovcharka`, `meyn-kun`,
`taksa`. The single-dictionary path was right; the multi-dictionary path gave
up entirely rather than partially, and `bengalskaya` has a perfectly good
word in the child's own map.

- The cause was one conflation. Two declaring categories naming different
  vocabulary ADDRESSES for one slug marked it conflicted, which dropped the
  address, which left the post-count resolver with nothing to ask. "No
  single vocabulary" and "no captions exist" are different facts.
- `values` is now the UNION of the contributing dictionaries' words,
  restricted to the codes this answer counted. A code no contributor
  resolves is still ABSENT from the map rather than present as `""`, exactly
  as on the single-dictionary path — a reader falls back to the code.
- `vocabulary` legitimately stays `null` for such a group (there is no
  single one) and `level` stays absent. The new optional
  `facet_labels[<slug>].vocabularies` — `[{vocabulary, level}, …]` — says it
  is a union, so a consumer learns that from a field rather than from an
  emptied map. Absent for a group with one dictionary: nothing about that
  shape moved.
- Collision rule, stated in the code: FIRST CONTRIBUTOR WINS. `sfinks` is a
  cat and a dog with a different word in each. `evidence_plan` folds the
  categories busiest first, so the winner is the dictionary of the category
  most of the page is made of — the word most of the page's readers are
  looking at. `vocabularies` lists them in that same order.
- Cost is unchanged in shape: one batched `labels()` call per contributing
  dictionary, each asked only for the codes still unnamed, and never one
  call per code. A dictionary that cannot be read is logged and the others
  are still asked — under a union, one unreadable level must not cost the
  group the words the rest have. `extras` follows the same walk and the same
  first-contributor rule.
- Wire: `docs/schema.json` gains the optional `vocabularies` key on
  `FacetLabels` and the `VocabularyAddress` schema. Additive — no existing
  key changes type, name or meaning.
- New tests: a root over two breed dictionaries captions every code it can;
  a code only one contributor knows is still captioned; a code nobody
  resolves is absent rather than empty; the union names no single vocabulary
  and says it is a union; a code in both dictionaries takes the busiest
  contributor's word; each dictionary is asked once for the counted codes;
  and the single-dictionary group is pinned key for key, unchanged.

## [0.16.5] — 2026-09-11

Patch. A vocabulary-backed facet shipped a caption per counted code and
nothing else, so a colour axis could name «Чёрный» and not draw it. The
colour is not derivable on the client: the code is a transliteration
(`chernyy`), not a CSS keyword, and the hue lives in the catalogue term's
own `extra` bag alongside the label the panel already reads.

- `facet_labels[<slug>].extras` — `{code: {…}}`, the vocabulary term's own
  bag for the codes that carry a non-empty one. Present only where
  something is carried: absent for a group whose counted codes carry
  nothing, and absent entirely from a deployment whose resolver does not
  serve bags, so a client cannot mistake "no bag here" for "bags are off".
  The captions, the counts and every other key are untouched.
- Read through the SAME resolver the captions come from, over the optional
  `terms_with_extra(vocabulary, level)` (stapel-vocabularies 0.4.1),
  duck-typed the way stapel-categories reads `terms`: a resolver without
  the method yields no `extras` and raises nothing. One read per
  (vocabulary, level) per answer — the method lists a LEVEL, so asking it
  per bucket would read the catalogue once per value drawn — and two slugs
  over the same level share the one read. A failing read is logged and the
  group keeps the answer it had.
- Wire: `docs/schema.json` gains the optional `extras` key on
  `FacetLabels`. Additive — no existing key changes type, name or meaning.
- New tests: the bag reaches the panel for exactly the codes that carry a
  non-empty one (an empty bag and an unknown code both stay out); the
  level is read once per answer, not once per value; a resolver offering
  only `labels` ships no `extras` key and the captions still arrive.

## [0.16.4] — 2026-09-10

Patch. A search answer reported `facet_meta.categories` only when the facet
plan had been WIDENED from it. Any answer whose plan came from the queried
category's own schema — a category that fills `MAX_FACET_FIELDS`, or a
caller that named its own `facets=` — carried `plan: "category"` with
`categories: []` while holding results in its children. A client drawing
partition chips from that rollup cannot tell an empty one from a missing
one, so a car category with three listings printed «Новые 0 · С пробегом 0»
above a button reading «Показать 3 объявления».

- `facet_meta.categories` is now reported under every plan, from the same
  `category_counts` aggregate the evidence plan uses. Empty only when the
  candidate set is, when `FACET_EVIDENCE_CATEGORIES` is 0, or when the
  engine has no `category_counts` — and the last is `facet_plan_evidence`
  in `degraded[]`, never a silent `[]`.
- The rollup is measured over the SETTLED query, beside `facets()` and
  `ranges()`: the plan's own aggregate runs before extraction and before
  the hidden-filter sweep, so a page widened by a dropped `f.vin=` used to
  be described by a candidate set the reader never saw. Reused, not
  re-run, when the query has not moved since the plan was built.
- No wire-shape change: same field, same type, same key.
- New tests: a `plan: "category"` answer names its categories; one
  parametrised test over every way a plan is chosen (budget filled,
  caller-named axes, both, widened) asserting a non-empty rollup that sums
  to `count`; the rollup after a hidden filter is dropped.

## [0.16.3] — 2026-09-05

Patch. `prune_documents()`'s dry-run and apply branches reported two
different units under the same `IndexReport.removed` field: the dry run
counted documents, but apply reported `QuerySet.delete()`'s cascade total,
which also counts every `SearchNumber` row deleted along with its document.
An operator running `--prune --dry-run` then `--prune` on the same
unchanged catalogue could see "would prune 3" followed by "removed 25".

- `prune_documents()` now takes the document count from `delete()`'s
  per-model breakdown in both branches, so `removed` always means
  documents. `IndexReport.removed` is documented as such.
- New test: an orphaned document with several `SearchNumber` rows makes
  dry-run and apply report the same count.

## [0.16.2] — 2026-09-05

Patch. `rebuild()`'s `--prune` (and its tombstone path) could delete a row
that was live at the moment of deletion: a `listing.created`/`.updated`
signal landing while the multi-page snapshot was still being read produced
a row absent from both the old table state and `seen`, which the stale-key
query then treated as an orphan. Both paths now also require
`indexed_at__lt=run_started_at`, a timestamp captured before the first
snapshot page is read, so a row touched during or after this run — by its
own upserts or by a concurrent live write — is never a deletion candidate
regardless of `seen`.

- `rebuild()` / `prune_documents()`: `run_started_at` gates every stale-key
  query alongside `exclude(doc_key__in=seen)`.
- New tests: dry-run and apply now provably agree and spare every live row
  (checked by surviving primary key, not just by count), and a row written
  mid-run by a racing signal is proven to survive `--prune`.

## [0.16.1] — 2026-09-05

Patch. Orphaned index rows stop accumulating forever, and a drift report
says which problem it found.

`search_rebuild`'s stale-row handling only ever tombstoned (`visible=False`)
what it found — left for `purge_tombstones`'s retention beat to delete
later, which may run late or not be scheduled at all. A row whose source has
been gone for a long time sat in the table indefinitely either way, and
`search_drift_check` counted it toward `local` with no way to say why
`local != source`: a source row this index has not pulled yet
(`missing_keys`) and a row this index still shows after its source row is
gone (now `orphaned_keys`) were folded into one unreadable delta.

- **`search_rebuild --prune`** hard-deletes every row of the type whose key
  is absent from the source's full snapshot — visible or already
  tombstoned by an earlier run — instead of leaving it for the beat.
  `--dry-run` (only meaningful with `--prune`) reports the count that would
  be deleted without touching the table. Indexing itself is unaffected:
  only the stale-row tail changes shape, and without `--prune` the original
  tombstone-only behaviour is unchanged.
- **`DriftReport.orphaned_keys`** — index-only keys, computed the same way
  `missing_keys` is but in the other direction. `search_drift_check` now
  prints `orphaned=N` alongside `missing=N` and lists sample keys under
  their own `orphaned:` label, so a non-zero `local != source` reads as a
  diagnosis instead of a number to stare at.
- New `stapel_search.services.prune_documents(doc_type, keys, dry_run=...)`
  — the hard-delete counterpart to `remove_documents`'s tombstone, on the
  usage surface with its own intent line.

`search_reconcile` is unchanged: it re-pulls only currently visible rows and
never holds the source's full key set, so it has nothing to prune from.

## [0.16.0] — 2026-09-05

Minor. A numeric axis is an axis a reader can NAME, on the same budget as
every other axis.

`facet_meta.ranges` shipped two numbers per axis and nothing else. A client
holding the category schema could write a heading over them; every client
that does not — a branch page, a text query, any host rendering a panel from
this answer alone — printed the storage slug, and a live chip row read
`doors`, `kilometrage`, `engine_volume` at buyers. The same page carried six
wholesale measurements («Вес (Для Доставки), кг», «Количество в фасовке» …)
that the facet-group coverage rule would have removed on sight, because that
rule had never been applied to the other half of the panel.

### An entry says what it is, in what, and where

```json
"ranges": {
  "price":    {"min": 9000, "max": 18000, "label": "search.range.price",
               "label_translatable": true, "order": 0},
  "year":     {"min": 2015, "max": 2020, "label": "Год выпуска",
               "label_translatable": false, "order": 2},
  "mileage":  {"min": 40000, "max": 120000, "label": "Пробег",
               "label_translatable": false, "unit": "км", "order": 3}
}
```

`label` is resolved from the SAME source a facet group's heading comes from —
`plan.group_labels`, the category's own `FeatureDef.name` — because a group
and a range are two ways of narrowing one authored feature and nothing about
the axis being numeric changes who named it. `label_translatable` says
whether that is a key or literal text, exactly as it does one level up.

`unit` is `postfix` off the definition, and for a `convertible_unit` the
family's BASE unit (`feature.unit.<code>.name`): the stored value is in the
base unit, so naming the input unit would label a number in one unit as
another, which is the one thing a from/to picker must not do. `postfix1000`
is deliberately not consulted — it abbreviates the VALUE, and using it
without rescaling the bounds labels a slider over ones in thousands. ABSENT,
never `""`, for an axis whose definition names no unit — `price` among them,
because a price's unit is the corpus's base currency and a property of each
document rather than of the axis.

A core range has no feature definition to read its name off, so it takes
`index_schema.CORE_RANGE_LABELS` — this library's own key, because the axis is
this library's. It is emitted to `docs/index.json` as `core_range_labels`
beside `core_range_fields`.

**An axis with no resolvable caption is WITHHELD**, not shipped bare:
`facet_meta.withheld` gains a row with `reason: "unlabelled"`. A control whose
meaning a reader has to guess from the numbers inside it is not a filter, and
`_group_label` refuses to fabricate a caption out of a slug precisely so this
case is detectable.

### The coverage floor covers both halves of the panel

`FACET_MIN_COVERAGE` has withheld sparse facet GROUPS since 0.14.3 and ranges
walked past it. They no longer do: a range whose documents cover less than the
floor of the candidate set is withheld with `reason: "coverage"`, carrying the
same two numbers a group's row carries.

The numerator has to come from the engine, so the optional `ranges(q, plan)`
verb now answers `(low, high, documents)` — the third value is how many
candidates carry a number on that axis. It rides inside the aggregate that was
already being taken (`count(DISTINCT n.document_id)` in the same `GROUP BY`),
so the verb still costs two round trips whatever the panel is made of. **Two
values remain valid**: a backend answering the old shape keeps working and its
axes are simply never withheld for coverage, which is the same exemption a
bucket list capped at `MAX_FACET_VALUES` already has and for the same reason —
a floor cannot establish that something describes too little.

Two exemptions carry over from the group rule verbatim: an axis the reader has
already filtered on is never withheld (that would leave the filter applied with
no control to undo it), and nothing is withheld at a floor of 0. One
deliberately does not. A group the QUERIED CATEGORY authored is exempt there,
because a closed option set answering with its zeros is a shipped decision; a
range has no zeros to answer with and no option set to have decided about, so
authorship says nothing about whether the axis describes this page. What
decides that is the count, and the count is the same number either way.

Every `withheld` row now names `axis` (`group` / `range`) as well as `reason`.
One slug can appear as both — an imported `year` is a choice AND a measurement,
and the two are decided by different quantities over the same page — so a
withheld `group` row does not mean the slider is gone, or the other way round.

### `MAX_FACET_FIELDS` counts ranges, and `order` puts them back in place

`FacetPlan.range_candidates` was uncapped, on the reasoning that a bound costs
one grouped aggregate for every axis at once so the budget that governs
counting need not govern it. That is a statement about the server's cost. The
budget is not about the server's cost: it is how wide a panel may be, and a
from/to picker takes exactly as much of a rail as a bucket list. Uncapped, a
phones leaf shipped six measurements past a `MAX_FACET_FIELDS` of twelve, and
the axes a client did not ask for are the ones somebody has to scroll past. One
budget over one ordered list now cuts both halves; a range past the cap is in
`facet_meta.skipped` like any other axis.

Because the cut is made in the plan's own order — mandatory first and then as
authored, for a category's own schema — a measurement the schema puts second is
not pushed below every choice. `order` is the integer that lets a client put it
back: it is shared by `facet_labels[<slug>].order` and
`facet_meta.ranges[<slug>].order`, so drawing both halves sorted by one key
gives «Цена» and «Год» the places the category authored for them instead of
every choice followed by every measurement. Core ranges take the first
positions — they address a column every document in every corpus has, so they
precede anything a category authored.

### Compatibility

Additive on the wire: `min` and `max` keep their names, their types and their
meaning, and no key was renamed or removed. Three things a client may notice:

- a range with no resolvable label, or one describing less than
  `FACET_MIN_COVERAGE` of the page, is now absent from `ranges` and named in
  `withheld` instead. That is the fix, and the answer says so rather than
  going quiet;
- a range past `MAX_FACET_FIELDS` is now in `skipped` rather than in `ranges`.
  Raise the budget to get the old panel back;
- `withheld` rows carry two new keys. A client reading `slug` / `coverage` /
  `candidates` is unaffected; one COUNTING the list should filter by `axis`,
  because a slug that is both a choice and a measurement can now contribute
  two rows.

**No reindex.** Nothing in the stored document changed — every number here is
measured at query time out of the same tables and the same aggregate.

### Sibling caps

`stapel-classified` caps `stapel-search<0.16` (as of composite 0.10.9), so a
fleet resolving that composite cannot install this release until the cap moves.
Nothing else in the fleet caps this package.

## [0.15.0] — 2026-09-05

Minor. A result row now says which seller it belongs to.

### The wire contract: `items[].owner_key`

A storefront drawing a seller panel per card had the id nowhere in the
answer. It could FILTER by owner (`owner=<id>`, the read path `owner_key`
has always had) but could not read the owner off a row, so a card either
went without a seller line or the page paid one search per card to get the
id back — a panel that costs N queries is a panel nobody ships.

Every item now carries it:

```json
{
  "key": "1",
  "score": 1.4,
  "promoted": false,
  "owner_key": "u1",
  "distance_km": null,
  "card": {"title": "Apple iPhone 13 Pro"}
}
```

The value is the opaque id the source indexed, which is the whole point:
it is the same key `owner=` filters on, so a page collects the ids off its
own result set and reads the profiles in ONE batched call by id. `""` when
the source indexed no owner — never a missing key, so a client branches on
the value and not on the shape.

**No reindex.** `SearchDocumentInput.owner_key` is already part of the
host's projection: `build_index_document` copies it onto every
`IndexDocument` and the indexer writes it to `SearchDocument.owner_key`
(`services.py`, the `row.owner_key = index_doc.owner_key` assignment), for
the owner filter and for `user.merged`/`user.deleted` — this release reads
a column that is already populated on every existing row. It costs no
second query either: the response builder already holds the row it reads
`promoted` and `card` from.

Nothing else about the seller is exposed, and the id is neither a facet nor
a scorer: it is not on the facet plan, not counted, not offered as a group,
and no ranking rule reads it. This module stores an opaque key and knows
nothing about a profile behind it.

`index_schema.py` gains the second read path on the field it describes —
`owner_key` is now `filter:owner` **and** `result.owner_key`, so the index
contract says the id is readable off a hit instead of only filterable.

### Verified

Four tests: the id is on every item over the HTTP surface and matches the
corpus owner per key; a row whose indexed owner is blank answers `""` with
the key still present; the `search.query` comm Function serves the same
field, not a thinner item; and the id appears in neither the facet meta nor
the ranking disclosure. The exact item key set pinned by the bands suite is
updated. `make contract` regenerated `docs/schema.json` (the new
`SearchItem` property) and `docs/index.json` (the new read path).

## [0.14.9] — 2026-09-05

Patch. A branch page had no way to tell a vocabulary-backed axis from an
inline one, so it drew 17 checkboxes where the leaf drew a sheet.

### The wire contract: `facet_labels[slug].vocabulary`

The client renders a vocabulary-backed axis (`ref_select`) as a searchable
sheet and an inline option set (`select`) as checkboxes — the right call
when the host has the category's own schema, which types the feature
directly. A branch page has none: `categories.features` answers nothing for
`telefony` the way it answers nothing for `elektronika` (D175), and a text
query names no category at all. On both, `facet_labels` carried a `label`,
`translatable` and `values` for `vendor` and never said which KIND of group
it was — so a leaf's «Производитель» rendered as a sheet and the same axis,
one click up on `/c/telefony`, fell back to a checkbox list of 17.

`facet_labels[slug]` now carries the answer plainly:

```json
"facet_labels": {
  "vendor": {
    "label": "Производитель",
    "vocabulary": "autocatalog",
    "level": "Vendor",
    "...": "..."
  },
  "condition": {
    "label": "Состояние",
    "vocabulary": null,
    "...": "..."
  }
}
```

`vocabulary` is the vocabulary name for a feature whose config carries an
`optionsRef` — `ref_select`, and any host type pointing at a vocabulary the
same way — and `null` for an inline `select`, never simply absent, so a
reader can tell "no vocabulary" from "field not built yet". `level` rides
beside it only when `vocabulary` is non-null.

The source is `FacetPlan.vocabulary_refs`, which already exists for
`vocabulary_labels()`'s caption resolution and already survives the fold
that builds an evidence plan from a branch's own candidate documents — so a
`chips` parent (whose plan is its children's feature intersection, per
stapel-categories 0.20.1) and a plan drawn from evidence both answer this
the same way a leaf's own schema does. No new read: this is the same
feature definition the plan already carries, reported one field further.

### Verified

Two new tests, one per surface: a `ref_select` axis carries `vocabulary` on
a leaf (`categories.features` answers directly) and on its parent branch
(the evidence plan folds it from the leaf's own documents); an inline
`select` carries `vocabulary: null` on both. `make contract` regenerated
`docs/schema.json` for the two new `FacetLabels` fields.

## [0.14.8] — 2026-09-04

Patch. The back-fill no longer looks useful on an engine that ignores it.

`search_backfill_numbers` writes the `search_number` side table, which is
what the naive walk and Postgres filter ranges on. Meilisearch does not: its
numbers live in the engine document as `numeric.<slug>`, written at upsert.
On that backend the pass would have reported a confident row count and
changed nothing a query can see — a green number over an unfixed rail, which
is the one failure mode a back-fill must not have. It now names the backend
and points at `search_rebuild` instead. One test, on the same corpus.

## [0.14.7] — 2026-09-04

Patch. `search_number` was empty on a corpus made of numbers.

### Д263: 0 numeric rows beside 2 901 cars

The audit found the table there and unfilled, and the storefront agreed: a
cars page's answer carried no year, no mileage, no engine volume and no
power, so the rail's from/to block never rendered and the client's
schema-based skeleton appeared and vanished.

**The writer, at `services.py:166`.** A producer that hands over the
`features_search` projection rather than stapel-attributes DAOs took a
branch that returns `numbers = {}` before it looks at a single value. The
projection is values with no type, and the indexer had nothing to call a
range — so the loss was not "some axes", it was every axis, on every
document, on every deployment whose mapper serves that projection. The
fleet's does (`stapel-classified/search_sources.py:map_listing` sets
`features_search=` and no `features=`, deliberately and in a comment).

The branch now reads the VALUE: **a single scalar that parses as a number is
a number** (`services._numeric_code`). The term is still written — an axis
can be both, and `facets=year` keeps counting buckets while `r.year` gets
its bounds.

**The same rule closes the second half, on the DAO path.** `int`, `float`,
`convertible_unit` and `date` were numeric; a vocabulary-backed or inline
CHOICE whose codes are numbers — `year` on an imported leaf, `floor`,
`doors` — was a term and only a term. The catalogue calls it a choice and a
buyer calls it a from/to, and both are now served. Never a `bool` (`False ==
0` is a term, never a bound), never a multi-value axis (no one number to
bound), never a path (a root->leaf address is not a magnitude, however
numeric a segment reads).

### `facet_meta.ranges` — the two ends a picker is drawn from

Writing the rows is half the answer. Nothing ever reported a MIN and a MAX,
so even a corpus with numbers behind it could not tell a client where to put
the ends of a slider:

```json
"facet_meta": {
  "ranges": {
    "year":  {"min": 2015, "max": 2020},
    "mileage": {"min": 40000, "max": 120000},
    "engine_volume": {"min": 1.4, "max": 2.5},
    "price": {"min": 9000, "max": 18000}
  }
}
```

Core columns and attributes in one report, because one rail draws both. An
axis absent has no numbers behind it on this page — a different fact from a
bound of zero. Numbers, not strings: a written price must not be rounded on
its way to a human, a slider END is arithmetic the client does immediately.

**Bounds are measured with the range filters REMOVED**, all of them, in one
pass — the way a facet bucket is counted with its own slug's filter removed.
A slider whose ends are the ends of its own selection is a control that can
only ever narrow.

**Uncapped by `MAX_FACET_FIELDS`.** That budget governs counting, and since
0.14.5 it ranks a choice above a measurement — so on a wide leaf the numeric
axes are precisely the ones it drops, and they are precisely the ones a
from/to picker exists for. A bound is one grouped aggregate over
`(slug, value)` for every axis at once, so the cost that justifies the
budget is not there to pay. `FacetPlan.range_candidates` is the uncapped
list; `plan.hidden` still excludes a VIN from it.

`ranges(q, plan)` is an OPTIONAL backend verb, beside `category_counts` and
under the same rule: naive and Postgres implement it, an engine without it
does not fail `search.E002`, and the service layer reports `facet_ranges` in
`degraded[]` rather than shipping an empty rail that looks like a corpus
with no numbers.

### The back-fill

`manage.py search_backfill_numbers [--type listing] [--dry-run]` re-derives
the missing rows from each document's OWN stored facets: no source pull, no
comm call, no engine, one pass over the index's own table. It only ADDS —
a row written from a DAO knew the feature's type and this pass does not —
and skips a slug whose stored terms carry a `/`, which is how a path facet
is recognized without the schema. `search_rebuild` still does the same and
more, at the cost of re-pulling the whole corpus; reach for that one when
the documents themselves are stale.

### Verified

558 passed / 128 skipped against the naive walk (545 before). Thirteen new
tests: the three write-side rules and their three refusals, a cars leaf
indexed the way the live producer indexes it (bounds for four axes,
`r.year=2015..2018` narrowing to two of three, bounds unmoved by the
filter's own selection, an axis past a `MAX_FACET_FIELDS` of 1 still
bounded), a vocabulary-`year` leaf answering both as buckets and as a range,
and the back-fill recovering an index emptied of its numbers. Plus the
conformance scenario `range_bounds`, which holds every engine to the naive
walk's answer — Postgres included, on CI, where a Postgres is reachable.

## [0.14.6] — 2026-09-04

Patch. A drawn area no longer erases the centre it was drawn around.

### Д262: `distance_km: null` on 15 of 15, and a distance on 24 of 24

Live, on a client storefront, from ONE centre (55.7558, 37.6176):

```
GET /query?type=listing&lat=…&lon=…&radius_km=25
    -> 24 items, distance_km on 24 of them
GET /query?type=listing&category=32/149/163&lat=…&lon=…&bbox=…
    -> 15 items, distance_km null on 15 of them
```

The phone leaf applies its place as a RECTANGLE — a city area, not a pin —
and `parse_geo` read the `bbox` first and returned a rectangle-only
`GeoFilter`, dropping the `lat`/`lon` the same request carried. Everything
downstream measures from `q.geo`: `_shared.geo_distance_km` returns `None`
the moment `has_center` is false, and the Postgres projection becomes
`NULL::double precision` (`backends/postgres.py:_distance_to`). So the card
had nothing to draw, on a page whose card code is the home band's card code.

The tell was already in the file. `parse_near` reads `lat`/`lon` **off the
params directly**, "so that a `bbox` query can still be banded around a
point" — so one request had two answers about one centre: the band called
the row `nearby` and the distance said it did not know. That is the seam,
not the arithmetic; the category had nothing to do with it beyond being the
page that draws an area.

**A box says which rows; a centre says how far.** `parse_geo` now keeps the
centre on a `bbox` filter (`query.py:_center`), read exactly as the band
reads it: half a pair is ignored, as `parse_near` has always ignored it, so
no link that works today starts refusing; an out-of-range pair is refused,
as `parse_near` already refused it. The rectangle still decides membership,
grown onto the public grid for an anonymous reader — `grid_aligned_bbox`
grows it through `replace`, so the centre rides along untouched.

**`radius_km` is deliberately NOT carried onto a box.** The box is the cut,
and adding a second one would change which rows come back — this release
changes what an answer SAYS about its rows, never which rows they are.

Two consequences, both wanted: `sort=distance` is now available to a query
that drew a box and gave a centre (it was a 400), and a geo-decay scorer
sees a distance on such a query instead of zero.

### Verified

545 passed / 126 skipped against the naive walk. Four new tests: the
conformance scenario `bbox_with_centre_reports_distance` (both engines — the
box still cuts to `{1, 2}` and both hits carry a distance), the end-to-end
Д262 pair on a category-scoped page (the leaf's box + centre reports on
every hit; a box with NO centre still reports `null`, so the fix is not
"always emit a number"), and the parse contract for the centre a box keeps.

## [0.14.5] — 2026-09-04

Patch. The facet budget is now cut in the order the page is DRAWN in.

### «Год» was 43rd of 60, and no budget a deployment sets reaches that

Live, on a cars leaf with `MAX_FACET_FIELDS` raised to 24: `year` still came
back in `facet_meta.skipped`, with «Марка», «Модель» and «Пробег» beside it or
below it. Raising the budget again would not have fixed it. 0.8.0 ranked a
CHOICE above a MEASUREMENT — a fix for a phone board that spent its whole
budget on parcel dimensions — and on an imported cars leaf that puts every one
of the forty inline selects, the comfort block included, above the three
numbers a car buyer actually narrows by.

The client does not draw the page in that order. It draws the category's
features in **schema order with the mandatory ones first**, which is what
stapel-categories states for the composer ("required-bearing blocks first, and
required first inside a block") — so a plan ranked by anything else spends its
slots in the MIDDLE of the page: groups with counts sit below groups without
them, and «Обогрев» is counted while «Год» is not.

**The rank is now the schema's own.** `facet_plan` orders the mandatory
features in authored order, then the rest in authored order. Two refinements
sit on top of it and nothing else does:

- **a free-text axis sorts last**, whatever its position — a `term`/`path`
  axis of a free-text type with no option set and no vocabulary pointer. It
  has a bucket per DOCUMENT, not a group of choices: on the live leaf those
  are the plate number, four discount blurbs and the three `*_id` twins of the
  vocabulary chain. A NUMBER is not this and keeps its schema position, which
  is the whole point of the release;
- **a `divergent` feature sorts after the ones the children agree on** — see
  below.

The measured effect on the 59-feature cars fixture at a budget of 12: the plan
is the twelve mandatory features in authored order — make, model, fuel type,
transmission, **year**, doors, body type, drive type, wheel side,
availability, colour, body number — and the heating select is `skipped`. What
this gives up, deliberately: the vocabulary chain (generation → modification →
complectation) no longer jumps ahead of the mandatory block, and a mandatory
`int` is in the plan again. Both are where the category's author put them, and
that is now the answer to "why is this group here and that one not".

`evidence_plan`'s ranking is **unchanged** — coverage band, then 0.8.0's flags
— for every page that has no schema to be in order with: a `tiles` branch, a
root, a text query. It is what still ranks the BORROWED half of a widened
plan.

### A widened plan may add axes below the page's own, never reorder them

`evidence_plan` takes the queried category's plan as `authored` and puts it
first, in the order it arrived. Before this, a category that has a schema AND
borrows axes — a `chips` parent, whose candidate set holds its children — had
its own mandatory `year` sorted below an optional select that half the feed
cannot answer.

### A `chips` parent has a schema now, and gets everything that follows from one

stapel-categories 0.20.1 answers a partition parent (`Автомобили` over
`Новые`/`С пробегом`) with the INTERSECTION of its children's schemas,
`effective_from: "children"`. Nothing here had to change to consume it — the
plan reads `categories.features` and now gets features where it used to get an
empty list — but two things follow and are pinned by tests:

- **the page has short `url_key`s** (0.14.4). The rule is "unambiguous among
  the features of the category in scope", and the scope now has features, so
  the chip row's page addresses `f.make` exactly as the leaf under it does;
- **a `divergent` feature ranks after the non-divergent ones.** The parent
  carries the WIDENED config where its children disagree and marks it
  `divergent: true` so a client can hide a control that means something
  different per chip. Last in the plan is where a control like that belongs —
  ahead of nothing, and it does not cost a slot a group every chip shares
  could use.

### Verified

539 passed / 124 skipped against the naive walk. Seven new tests — the budget
cut on the cars fixture (year kept, heating dropped), the optional half still
in authored order, the free-text tail, a `chips` parent's effective schema
planned and ranked, its short keys, the widened plan keeping the page's own
order on top (fails on 0.14.4 with `warranty` above `year_int`), and the
evidence-only ranking pinned unchanged for a category with no schema. Three
0.8.0 assertions were rewritten to the new rank and say what it gave up.

## [0.14.4] — 2026-09-04

Patch. Two things about a category page: the address bar says how a feature
is STORED, and the page could withhold its own axes.

### `f.make`, not `f.make_ref_select` — a scoped short key

An importer mints a type suffix onto every slug it creates, so the address
of a filtered car board reads `?f.make_ref_select=toyota&r.year_int=2015..`
— "make" once, "how the make is stored" once, and nothing else. Every group
in `facet_labels` now carries the key it has in the address:

```json
"facet_labels": {
  "make_ref_select":  {"url_key": "make",             "label": "Марка", …},
  "condition_select": {"url_key": "condition_select", "label": "Состояние", …}
}
```

**The rule.** Drop the type suffix — exactly `_select`, `_ref_select`,
`_int`, `_bool`, `_string`, at the end, longest match first so
`make_ref_select` loses `_ref_select` and not `_select` — when the result is
unambiguous among the FEATURES OF THE CATEGORY IN SCOPE: the query's
resolved category, inherited features included, read from the same
`categories.features` the plan reads. `url_key` is the slug itself when

- two slugs of the scope shorten to the same form (`condition_select` and
  `condition_ref_select` — neither may take `condition`);
- the short form is a real slug of the scope (`body` exists, so
  `body_select` keeps its full slug and `f.body` is `body`);
- the slug carries no such suffix;
- **there is no category scope at all** — a text query, a root, a branch.

Derived on every read and never stored: the slug remains the feature's
identity, and this is only its address. The scope is a category rather than
the catalogue because a global strip is not available: the audit behind this
counted 181 suffixed slugs with 29 bases carrying two or three
differently-typed variants. On the reference cars leaf, 5 of 62 features are
suffixed and all five shorten cleanly (`make`, `fuel_type`, `body_type`,
`drive_type`, `power`).

**Parsing** takes both forms. Inside a scope `f.<key>`/`r.<key>` resolve a
short key to its slug by that same map — so `f.make=toyota` in `141/151` IS
`f.make_ref_select=toyota`, and `r.year=2015..2020` is `r.year_int` — while
a key that matches a real slug is that slug and is never re-read as somebody
else's short form. Outside a scope only real slugs filter anything. It runs
after `category=` is resolved to ids, so a slug address gets short keys on
the same terms an id path does, and it costs no extra call in the steady
state: it reads the revision-cached features the plan reads one step later.

An unrecognised key is left **exactly** as it arrived, which is 0.14.3's
behaviour for an unknown facet: it is not a 400, it is carried into the
query, matches nothing, and the answer reports what it actually counted in
`facet_meta.counted`. This release does not invent a refusal there — a link
that works today does not acquire a new way to fail.

### A category page cannot withhold its own axes

0.14.3 raised `FACET_MIN_COVERAGE` to 0.6 and stated an exemption: a slug
the QUERIED CATEGORY authored is not governed by it. Widening erased that.
`evidence_plan` marks everything it ranked as evidence, and the widening
runs whenever the queried category's own plan does not fill the budget — so
a thin leaf was widened from an aggregate containing only ITSELF, and its own
axes came back marked borrowed. A leaf whose mandatory make is filled by one
listing in three then withheld the make from its own page, with real buckets
behind it. Worst on exactly the group that cannot be recovered client-side: a
vocabulary-backed axis carries a pointer and no options, so a client can
neither enumerate it nor draw it (`search-react/MODULE.md`, "the gap the seam
does not close: EXISTENCE").

The widened plan now keeps the queried category's authored slugs out of
`evidence`, which is what the documented exemption always said. A borrowed
axis is governed exactly as before: the uncategorised feed still withholds
`memory_size` and `ram_size`.

Checked against the deployed stand before writing this: on the cars leaf the
mandatory `make_ref_select` IS counted, with buckets and a caption for every
one of them, so the integrator's note is not reproduced there — what is
missing from that panel (`drive_type_ref_select`, `power_ref_select`, `year`)
is missing to `MAX_FACET_FIELDS` and is named in `facet_meta.skipped`, which
is a budget the deployment sets, not a defect. The withholding path above is
the one that deletes an axis silently, and it is the one closed here.

### Verified

532 passed / 124 skipped against the naive walk, and CI green on the tagged
commit. Eleven new tests for the key rule — the suffix dropped in scope, a
collision keeping the full slug, a real slug owning its key, no scope
shortening nothing, `f.make` in `141/151` parsing to `f.make_ref_select`, a
range taking the short key, an unknown key untouched, both forms filtering
the same page, and every group stating a `url_key` — plus two for the
exemption, the first of which fails on 0.14.3's code with
`{"slug": "make_ref_select", "coverage": 1, "candidates": 3}` in `withheld`.

## [0.14.3] — 2026-09-04

Patch. A category page whose address reads `/c/avtomobili` could not ask
this API for its own feed — `category` took ids and only ids — and the
unfiltered feed of a mixed catalogue offered the phones minority's axes
above a desk.

### `category=` takes ids, slugs, and any mix of them

`Category.slug` is `unique=True` across the whole tree, which makes a single
leaf slug a complete address: `avtomobili` names exactly one node. So all of
these now answer the same page, and the last four are new:

| sent | filtered on |
|---|---|
| `category=141/151` | `141/151` (unchanged) |
| `category=151` | `141/151` (0.14.2) |
| `category=avtomobili` | `141/151` |
| `category=transport/avtomobili` | `141/151` |
| `category=141/avtomobili` | `141/151` |
| `category=transport/151` | `141/151` |

It is 0.14.2's resolution over a second key, through the same provider
abstraction and with the same three outcomes — resolved, **400**
`error.400.search_unknown_category` naming the offending SEGMENT, and the
segment left standing with `degraded: ["category_rollup"]` when nobody
answered. An outage is never a 400.

Which namespace a segment belongs to is decided by the segment: numeric is
an id, anything else is a slug, and the other namespace is consulted only
when the first has no such node — where it can turn the answer into a hit
but never into a refusal. That ordering is load-bearing rather than tidy.
`categories.by_slug` has no provider in the fleet yet, so reading every
unknown id as a possible slug would have turned 0.14.2's unknown-id 400 into
a degradation on every fleet, everywhere. It also means a catalogue whose
slug is `2107` still answers, once no category has that id.

A multi-segment path of ids is untouched, and deliberately not looked up:
0.14.2 left it alone, so no link that works today acquires a new way to be
refused. Prefix semantics are untouched too — `transport` finds everything
under it, exactly as `141` does.

### The answer says which node it is, in both forms

New response field, present on every `/query` answer:

```json
"category_resolved": {"path": "141/151", "slugs": ["transport", "avtomobili"]}
```

- **`path`** — the slash-joined ID path this answer actually filtered on;
  what to send back as `category`, and not necessarily what was sent in;
- **`slugs`** — the same node as slug segments, root→leaf, which is what a
  readable URL is built from;
- **`null`** as the whole field when the query named no category. The key is
  always present, so a client reads it without asking whether it is there.

`slugs` is `null` rather than partial when any segment has no slug: half a
slug path builds a WRONG address and a client cannot see that by looking.
`null` there with `category_names` in `degraded[]` means the names provider
was unreachable, not that the node has no slug. The slug half comes from
`CATEGORY_NAMES_FUNCTION` (`categories.names`, already deployed), cached per
id for `CATEGORY_CACHE_TIMEOUT`, so the steady state costs no extra call.

This is what makes either address rewritable from the other: a storefront
linked to by ids can put `/c/avtomobili` in the address bar, and a page
addressed by slug can still hand ids to whatever speaks ids.

### Provider contract — `categories.by_slug`

The lookup is `CATEGORY_SLUG_FUNCTION`, default `categories.by_slug`, and
**nothing in the fleet provides it yet** — the canonical name is declared
here first (the `stapel-shop/projections.py:23-35` canon), the way
`categories.path` was declared by this module before stapel-categories
answered it. Until it exists, every slug segment degrades and no answer
changes shape.

It has to be stapel-categories that registers it, for the reason
`categories.path` lives there: this module owns the tree, and any other
answer re-derives the hierarchy from the outside. Nothing else in the fleet
needs editing — `stapel_categories` and `stapel_search` sit in the same
process (`stapel-classified/preset.py:32,37`), registration happens on
import from `stapel_categories/apps.py:ready()`, so a categories release
that adds the Function is picked up by a pin bump alone.

The shape is `categories.path`'s, keyed by slug:

```python
@function("categories.by_slug", schema=_schema("categories.by_slug"))
def by_slug_function(payload: dict) -> dict:
    """{"slugs": ["transport", "avtomobili"]} ->
       {"transport": ["141"], "avtomobili": ["141", "151"]}"""
```

- **payload** — `{"slugs": [<str>, ...]}`, capped in the schema the way
  `categories.path` caps `category_ids` (`maxItems: 1000`);
- **result** — a flat mapping, one entry per slug that names a row: the
  node's root→leaf ancestry as ID strings, the node itself last. Ids as
  strings on both sides, so a JSON round trip cannot change a key type;
- **a slug with no row is simply ABSENT** (the `projections.read()`
  convention `categories.path` and `categories.names` both follow). That
  absence is what this module turns into the 400; it must not be an error,
  an empty list, or a null;
- **errors** — none of its own. An unknown slug is absence; a
  `LookupError`/`CommError` (no provider, or one that cannot answer)
  degrades here and is never reported to the caller as a bad request;
- **inactive / soft-deleted** — answer for an inactive row the way
  `categories.names` does (a listing may sit in a category retired after
  publication) and omit a soft-deleted one.

A rename is the one thing this module cannot be told about:
`category.changed` carries `{category_id, revision}` and no slug, so the
slug→path cache expires on `CATEGORY_CACHE_TIMEOUT` (300s) instead of being
dropped. Adding a slug to that event would close it, and is not needed for
this release.

### A facet group must describe most of the page

`FACET_MIN_COVERAGE` — the floor a group borrowed by the evidence plan has
to clear, in place since 0.14.0 — moves from **0.05 to 0.6**. Founder's
case: `/query?type=listing` with no category and no `q` over 90 listings of
everything offered `memory_size`, `ram_size`, `camera_flaws` and
`box_sealed`. Every one of those is a real axis of the phones MINORITY, kept
by a floor that admitted anything a twentieth of the page carried. 5% was
measured against the six 1.9% slivers of one branch page and it withheld
those correctly; it says nothing about a feed that is mostly not phones.
0.6 says the thing the reader needs it to say — most of what is on this page
carries it.

Nothing else about the mechanism changes, and the two exemptions are why a
category page keeps every group it had: a slug the QUERIED CATEGORY authored
is not governed by this at all, and a slug the reader has already filtered
on is never taken away. A query scoped to a leaf, or a text query whose hits
sit in one leaf, has coverage ≈ 1 anyway. Groups every leaf declares
(condition, and the core ranges that are not counted at all) pass on their
own. The withheld groups are named with their numbers in
`facet_meta.withheld` — `{slug, coverage, candidates}`, unchanged, so a
panel can say «3 filters apply to too few of these» rather than «no
filters». `facet_meta.categories` remains the drill-down for the
uncategorised case.

One fix rides with the number, and it only becomes visible at a floor this
high: a group whose bucket list hit `MAX_FACET_VALUES` is never withheld.
Coverage is the sum of the buckets ANSWERED, so a truncated list reports a
FLOOR on coverage rather than a measurement of it, and a group is withheld
for describing too little — which a floor cannot establish. A make dictionary
cut at 200 of 418 read as half a page.

### Verified

581 passed / 62 skipped against real PostgreSQL 16, 520 / 123 against the
naive walk, and CI green on the tagged commit — postgres, meilisearch,
contract, e2e and three Python minors (run 33845661245). The Postgres number
above was taken against a PostgreSQL 16 container that was already running on
the development machine, NOT the throwaway one this release meant to use on
the stand: that container was started and reachable only from the stand
itself, the local forward to it never came up, and the suite silently used
the port a previous release's container still held. Its numbers are real and
its provenance was not what this file first said. CI's own PostgreSQL 16
service is the gate that ran on the tagged commit. Twenty-two new tests: every one of the six address forms answering the
same page, both echo directions, `slugs: null` under a names outage, an
unknown slug as a 400 at the service and over HTTP, a numeric slug found
after the id lookup misses, an unknown id still a 400 while slugs have no
provider; and, on a 20-phones/70-desks feed, the minority's axes dropped,
the majority's kept, the leaf itself keeping all of them, the floor
configurable, and a capped bucket list never withheld.

## [0.14.2] — 2026-09-04

Patch, and all three parts of it are things the answer already knew and did
not say. A browse page over an imported catalogue: the panel counted a make
group and printed its slug as the heading, a link built from a category ID
answered `count: 0`, and a make dictionary arrived with 218 of its 418 terms
missing.

### A facet group now carries its own name

`facet_labels` shipped captions for the VALUES and nothing for the GROUP, so
a host that renders a panel from the answer alone had no heading to print
but the slug — `make_ref_select` above the makes. That is the same defect
0.4.0 closed one level down (`«Состояние: b-u»`) and it was left open one
level up.

The name is the feature definition's own (`FeatureDef.name`), read exactly
the way an option caption is read: the text, plus the flag that says how to
read it. `FeatureDef.translate` (`all` / `title` / `none`) is that flag, and
it is the same field a category author already sets for the title.

```json
"facet_labels": {
  "make":      {"label": "Марка", "label_translatable": false,
                "translatable": false, "values": {"toyota": "Toyota"}},
  "condition": {"label": "feature.condition", "label_translatable": true,
                "translatable": false, "values": {"b-u": "Б/у"}},
  "colour":    {"label": null, "label_translatable": false,
                "translatable": true, "values": {}}
}
```

Two rules the shape encodes:

- **an entry exists for every group in `facets`**, captions or not. It used
  to exist only for slugs with inline options or a resolved vocabulary,
  which is precisely the set that did not include the group a panel could
  not name;
- **`label: null` when the definition carries no name** — a slug counted
  through `facets=<slug>` that no category declares, or a definition whose
  `name` is empty. The slug is never promoted into a heading here. A client
  that falls back to it can tell it is doing so, which is what makes the
  fallback something a storefront test can fail on.

### `category=<id>` is the node, not a root segment

`category` is a path and it filters by PREFIX, so a bare `166` was read as a
root: it matched documents whose ancestry STARTS at 166, a leaf three levels
down has none, and the answer was `count: 0` with an empty panel at HTTP
200 — over a node that holds listings and answers `141/151/166`. Every link
carrying a category id rather than a rendered path landed there.

A one-segment filter is now resolved through the same `categories.path` the
INDEXER writes each document's ancestry with — one place knows the tree —
and three outcomes stay three answers:

| the provider | the answer |
|---|---|
| resolves the id | filter on the full path; `166` == `141/151/166` |
| knows no such id | **400** `error.400.search_unknown_category`, naming it |
| is unreachable | the segment stands, `degraded: ["category_rollup"]` |

The 400 is the point of the middle row: `count: 0` cannot be told apart from
an empty category, so a typo in a link and a catalogue that lost a branch
looked identical. The third row is why it is not simply "no path, no
answer": an outage upstream does not make a caller's request invalid, and
`lookup_path` reports which of the two happened instead of collapsing both
into the single-segment fallback `category_path` still owes the indexer.

Multi-segment paths are untouched, prefix semantics included: `141` still
finds everything under it.

### The bucket cap was 200, hardcoded, and a dictionary is bigger

`_exact_counts` / `_sampled_counts` ended in a literal `LIMIT 200`; the
reference walk had no cap at all. So the cap was invisible (no setting named
it, no field reported it), engine-dependent (200 buckets on Postgres, all of
them on the naive backend — two products), and **below the size of the data
it was cutting**: the autocatalog make level holds 418 terms. Ordered by
count, that left the 200 commonest makes in the panel and silently deleted
the tail, which is fatal for a client-side dictionary control — it can only
filter the buckets it was sent.

Of the two ways out, this takes the smaller one: **raise the cap for
vocabulary-backed groups**, not add a `facet_query=<group>:<prefix>`
server-side filter. The filter would be a new query parameter through the
query parser, the plan, all four backends and their SQL, and it would have
to reproduce the translit-aware matching the client already does (`тимберленд`
→ `timberland`) or answer differently from the control above it. The cap is
one number, and the group whose option set is DATA rather than a hand-written
list is exactly the group that needs a bigger one:

- `MAX_FACET_VALUES` — **200**, unchanged, for every other group;
- `MAX_FACET_VALUES_VOCABULARY` — **1000**, for a group the plan knows is
  vocabulary-backed (`optionsRef`).

Both are switches now, read by `backends/_shared.bucket_limit`, and the
naive backend applies them too — a cap is a semantic, and the reference
semantics an engine is held to cannot be the one answer with no cap in it.
The response does not grow by the cap: the buckets a query produces are
bounded by the distinct values its own candidate set carries, never by the
level's size. Meilisearch's engine-side `maxValuesPerFacet` (default 100)
is NOT touched by this release and remains that deployment's own ceiling.

### Verified

558 passed / 63 skipped against real PostgreSQL 16 (throwaway container,
this module's exact dependency pins), 497 / 124 against the naive walk.
Eleven new tests: the label present, localized and null; the bare id equal
to its path, the path still a prefix, the unknown id a 400 at the service
and over HTTP, an unreachable provider still answering; and both caps
measured on one corpus at the same moment.

## [0.14.1] — 2026-09-03

Patch, and it changes numbers a client can see on one kind of page: a
**typo-widened** one. Found by running 0.14.0's own suite against real
PostgreSQL 16 rather than against the naive walk, where neither of these two
defects can exist.

### The facet side counted a different page than the one on screen

`query()` runs the strict arm and, when it lands under
`TYPO_FALLBACK_THRESHOLD`, re-runs through trigram — and it has always said
what that obliges, in a comment above its own totals:

> Counted over the SAME arm the hits came from. Counting the exact arm behind
> a fuzzy page is how `count: 0` ends up printed over four visible cards.

`facets()` hardcoded `trigram=False` and never applied it, and 0.14.0's new
`category_counts` inherited the same mistake. Measured on Postgres 16 against
a `ru` corpus with a header-less «телефоны» — the `search.W007` shape, and
exactly what a storefront that forgets `lang` sends:

| | strict arm | what the page showed |
|---|---|---|
| `query()` total | 0 | **8** |
| `category_counts` aggregate | `[]` | 8 in one category |

So on a **leaf**, where the plan is authored, every option was counted over a
candidate set nobody was looking at and the panel offered «Vendor» and
«Memory» with *every bucket empty* above eight results. On a **branch** or a
text search, whose plan 0.14.0 draws *from* that aggregate, the plan came back
empty and the panel said there were no filters at all — D175 itself, through a
second door, in the release that exists to close it.

The suite's own corpus carries the same shape and had encoded the bug as an
expectation: `?q=iphone&category=c1` answers `count: 2` over «Apple iPhone 13»
and «A phone from a vendor the catalogue lost», while the panel counted
`{apple: 1}` — one listing claimed above two shown, with no control that could
reach the second. That test now asserts the invariant it should always have
asserted (the codes resolved are the codes counted, and the codes counted
account for the page), which is true on both engines instead of on one.

- **`_widened_arm(q)`** — one decision procedure, used by `facets()` and by
  `category_counts()`. A net, not a new default: when the strict arm already
  answers at or above the threshold it returns `False` and not one query
  changes, and the probe is a capped count (`LIMIT threshold + 1`), not a
  second scan. It MIRRORS `query()`'s decision rather than sharing it, because
  the two are separate verbs in the backend protocol and `facets(q, plan)`
  never sees the `QueryResult`; where they can disagree is a page deep in a
  cursor whose strict arm holds more than the threshold while the PAGE holds
  fewer, and there the counts stay strict, which is what they were.

The naive backend has no typo arm and is unchanged.

### The test that hid it

`test_a_text_query_plans_from_the_categories_in_its_result_set` searched
«Телефон» with no `lang`. The corpus is indexed `ru`, the test settings
default to `en`, and it passed anyway — because «Телефон» is its own stem
under both analyzers. «телефоны» in the same place answered **zero** facet
groups. It now declares `lang` like every other Russian-text query in this
suite and asserts the language it got, so it tests this module rather than the
Russian stemmer's nominative singular.

### Verified

546 passed / 64 skipped against real PostgreSQL 16 (throwaway container, this
module's exact dependency pins), 487 / 123 against the naive walk. Three new
tests pin the widened-arm rule, including one that fails if a query whose
strict arm answers is widened anyway.

## [0.14.0] — 2026-09-03

Minor. A branch category page and a text search each offered **zero** filters
over a corpus that plainly had axes; both now draw a plan from the categories
their own result set is made of.

### The facet plan follows the evidence, not the URL

Measured by a UX walker on a live classified stand and then re-measured
against that stand's own API (2026-09-03, 90 listings):

| surface | listings | facet groups |
|---|---|---|
| `/c/mobilnye-telefony` (leaf) | 46 | **12** |
| `/c/telefony` (branch) | 46 | **0** |
| `/c/elektronika` (root) | 52 | **0** |
| `?q=iPhone` (text) | 14 | **0** |

Forty-six phones on `/c/telefony`, every one of them carrying a manufacturer,
under the words «Для этого поиска фильтров нет». A buyer who arrives through
the search box — which is most of them — never saw a filter at all.

**The cause was entirely in the PLAN, and nothing downstream was broken.**
`facet_plan` asks `categories.features` for ONE category, and that Function
resolves a category's own features plus the ones it inherits from its
ANCESTORS. A branch therefore owns nothing — its LEAVES do; `telefony` and
`elektronika` both declare zero features on that stand — and a text query
names no category at all, so `facet_plan(None)` folded an empty list. Asked
to count explicitly, the same deployed server answered both surfaces
perfectly:

```
?category=32/149&facets=vendor   -> apple 13, samsung 10, xiaomi 9,
                                    realme 6, google 3, honor 3
?q=iPhone&facets=vendor          -> apple 13
```

The engine had the answer and was never asked for it, which is what makes the
empty state a lie rather than a shortfall.

**The naive repair is worse than the defect.** Union the subtree's schemas and
`telefony` offers 83 feature definitions drawn from 27 categories — of which
exactly ONE holds a listing; `elektronika` offers 439 from 210 categories, of
which SEVEN hold a listing and one of those holds 88.5% of them. Against a
budget of `MAX_FACET_FIELDS` that is the «Вес/Длина/Высота (Для Доставки)»
shape again: twelve slots spent on axes that describe nothing.

So the categories come from the corpus, not the catalogue.

- **`category_counts(q, *, limit)`** — a second OPTIONAL backend verb beside
  `suggest_categories`, answering `[(category path, documents)]` for the
  query's own candidate set, busiest first. One `GROUP BY category_path_arr`
  over the same `_where` and the same `trigram=False` arm `facets()` counts
  through, so the plan is drawn from exactly the set that will be counted, and
  the category filter, the facet filters and the geo box all narrow it.
  Postgres reuses the `_category_groups` helper 0.10.4 already wrote; naive
  implements the reference semantics; the conformance scenario
  `category_counts` holds every engine to them, and Meilisearch skips it and
  degrades loudly rather than answering an empty panel.
- **`evidence_plan`** folds those categories' resolved features into one plan,
  weighting each slug by the documents whose category declares it. The
  admission rules are the SAME code `facet_plan` uses (`_collect`), extracted
  rather than restated — non-public before anything else, `skip` kinds and
  `facet: false` excluded and un-re-admittable — and across categories they
  are fail-closed: one category marking a slug `owner` withholds it from a
  branch page whose other leaves call it public.
- **The trigger is "the queried category's own schema did not fill the
  budget"**, not "the category is a branch" — the second needs a tree walk
  this module has no business doing, and the first is the fact that matters.
  A wide leaf therefore pays **nothing**: 19 authored slugs against a budget
  of 12, no aggregate, byte-identical answer. A thin leaf pays one aggregate
  and gets its own plan back, because the only category in its candidate set
  is itself.

### Ranking is coverage, and it is the fleet's existing one

`@stapel/search-react` has ordered facet groups by `facetCoverage` — the sum
of a group's bucket counts — on both the chip row and the rail since 0.18.0,
because schema order on the deployed phones leaf put battery health and four
parcel dimensions above the brand. That function needs counts, which exist
only after counting; a planner needs to choose WHAT to count. So this ranks by
the same quantity predicted from the aggregate, and `_facet_rank` stays
**unchanged** as the tie-break. Two surfaces sorting by evidence and a planner
choosing by authoring flags is how a budget gets spent on axes that describe
nothing.

**The prediction is coarse, and pretending otherwise was measured wrong.** A
category DECLARING an axis is not the same fact as its documents carrying a
value for it. On `/c/elektronika`, `case_condition` is declared by the
46-listing phones leaf and by a 1-listing laptop leaf, so it predicted 47
against `color_ref_select`'s 46 and took its budget slot — while the counts,
once taken, were 31 and 44. Deciles do not fix that: 46 and 47 out of 52
straddle a decile boundary, which is how it was found. What the prediction can
honestly say is which of three things a slug is — an axis most of this page
carries, one a tenth of it carries, or a sliver — and inside a band
`_facet_rank` decides. `EVIDENCE_BANDS` is `(0.5, 0.1)` and is deliberately
not a setting: it states what the prediction can resolve, not a dial.

### A group with thin support is withheld, and SAID to be

`FACET_MIN_COVERAGE` (default `0.05`) — a slug the aggregate borrowed from
another category must describe at least this share of the candidate set, or it
is counted, withheld, and named in `facet_meta.withheld` with its coverage and
the denominator. Measured, not chosen: `/c/elektronika` holds 46 of 52
listings in one category and one listing in each of six others, 1.9% apiece.

Three exemptions, and the second is the one that would otherwise trap a
reader: a slug the QUERIED CATEGORY authored is never governed by this (a
closed option set answering with its zeros is a shipped decision — a panel
that only ever shows values already present cannot narrow anything); a slug
the reader has already filtered on is never withheld, because taking that
group away leaves the filter applied with no control to undo it; and `0`
withholds nothing.

### The answer stops claiming there is nothing

`facet_meta` gains three fields, so a panel can tell the three cases apart
instead of rendering "no filters" over all of them:

- **`plan`** — `category` (the queried category's authored schema) or
  `evidence`.
- **`withheld`** — `{slug, coverage, candidates}` per group left out. «No
  filters for this search» is false whenever this list is not empty.
- **`categories`** — `{category, count}` for the categories the candidate set
  is made of, busiest first, `category` being the same slash-joined id path
  the `category` filter takes. This is the material a panel needs to offer the
  CATEGORY itself as the first filter on a text search — on the stand,
  `?q=iPhone` is 14 results in exactly one category, so the category is a
  fact worth stating rather than a choice worth offering, and the panel can
  now tell which of the two it is looking at.

An engine without `category_counts`, or one whose aggregate fails, reports
`facet_plan_evidence` in `degraded[]` — never an empty panel that cannot say
why.

### Measured, before and after, on the stand's real corpus

Plan computed by this code against the stand's own `categories.features`
payloads and its own category distribution; counts and `took_ms` from the
stand's live Postgres engine asked for exactly that plan. Nothing deployed.

| surface | groups before | groups after | top axes after (coverage) | withheld | `took_ms` |
|---|---|---|---|---|---|
| `/c/mobilnye-telefony` (leaf) | 12 | **12** (untouched, no aggregate) | — | — | 38 → 38 |
| `/c/telefony` (branch) | 0 | **10** | vendor 44/46 (96%), model 44/46, memory 44/46, … box_sealed 13/46 (28%) | 2 at 0% | 60 → 95 |
| `/c/elektronika` (root) | 0 | **10** | condition 44/52 (85%), vendor 44/52, color_ref_select 44/52, … box_sealed 13/52 (25%) | 2 at 0% | 50 → 93 |
| `?q=iPhone` (text) | 0 | **10** | vendor 13/14 (93%), model 13/14, memory 13/14, … box_sealed 3/14 (21%) | 2 at 0% | 77 → 53 |

Every kept group on every surface covers at least 21% of its page, and on
`/c/elektronika` all 45 slugs contributed by the six 1-listing sibling
categories sit past the budget rather than in the panel. The added cost is one
grouped scan plus the counting of groups that previously were not counted at
all; the leaf, which was already correct, is not touched by either.

### Added

- `stapel_search.facets.evidence_plan`, `EVIDENCE_BANDS`, and the shared
  `_collect` fold behind both planners.
- OPTIONAL backend verb `category_counts` (naive, Postgres) + the
  `category_counts` conformance scenario.
- `FACET_EVIDENCE_CATEGORIES` (24) and `FACET_MIN_COVERAGE` (0.05).
- `FacetPlan.evidence`; `facet_meta.plan` / `.withheld` / `.categories`;
  `degraded: ["facet_plan_evidence"]`.

### Unchanged

A leaf category's authored plan, its order, its zero-filled closed option
sets, and its cost. `FACET_EVIDENCE_CATEGORIES = 0` restores 0.13.0 byte for
byte.

## [0.13.0] — 2026-09-03

Minor, and it changes numbers a client can see: for an anonymous reader every
geo answer is now measured against the same ~1.1km grid a public card
publishes, and `distance_km` comes back floored to that grid's quantum.

### The public geo grid — a stranger's answer may not beat the card

`stapel-listings` 0.21.0 stopped publishing the seller's pin on the public
card: the coordinates round to `PUBLIC_COORD_PRECISION` (~1.1km) and the
public `geohash` comes back empty. This module defeated that from the other
side. `/query` is `AllowAny`, the caller picks the centre, and each hit
carried `distance_km` computed from the TRUE stored coordinates — rounded to
two decimals (ten metres) on Postgres and Meilisearch, and not rounded at all
on the naive backend. Two cheap attacks followed, and both are now performed
against the fixed code in `tests/test_geo_privacy.py` rather than described:

- **Trilateration.** Three centres, three distances, one exact point.
- **Bisection.** `bbox` EXCLUDES rows, so halving the rectangle around a
  listing converges on it in about forty requests. `radius_km` is the same
  oracle in polar form, and under `geo_mode=rank` so is the `nearby` label.

**Rounding the answer would have closed none of them.** The caller's centre
and rectangle are continuous: whatever number comes back, moving the centre
until it flips traces a circle of known radius around the true point, and
three of those are the point. So the fix is at the position, not at the
number — **for an anonymous reader a row's position is read through the
public grid**, and every geo answer becomes a function of the point the card
already publishes and of nothing finer. Two pins 1.2km apart inside one cell
are now one answer, to any number of requests.

| What | Anonymous | Owner of the `owner=` scope, staff, service |
|---|---|---|
| `distance_km` | measured from the grid point, floored to the cell **diagonal** (~1.574km) | exact |
| `radius_km`, `sort=distance`, the `nearby` band, geo decay | measured from the grid point | exact |
| `bbox` | grown OUTWARD to whole cells; the smallest expressible box is one cell | as drawn |
| `card` | coordinate keys rewritten onto the grid, unrecognised position keys removed | as stored |

The quantum is **derived, not chosen**: the grid declares one square cell of
side `111.32 × 10⁻ᵖ` km (1.113km at `CARD_COORD_PRECISION` 2) the same place,
so the largest distance between two points it cannot tell apart is that
cell's diagonal, `side × √2` = 1.574km. A finer quantum would separate two
points the card does not, and a difference that survives repetition is a
position. It is floored rather than rounded, so proximity is never
overstated, and it travels into the keyset cursor as well — an opaque anchor
is not a private one.

The audience is **`stapel_attributes.visibility`'s**, resolved by the same
rule as `stapel_listings.serializers.AudienceRedactionMixin` (service
transport and staff read as staff; a reader scoped to their own `owner=` key
reads as owner), because the coordinates this gates are the coordinates that
mixin coarsens. `SearchQuery.audience` defaults to `anonymous`: a backend, a
comm caller or a management command that never says who it is gets the grid.
`search.query` takes `audience` in its payload for the callers that are
entitled to more.

Per backend: **naive** measures and bands through the grid and stops emitting
a raw float; **postgres** snaps the columns in SQL with the identical
arithmetic (`floor(v·10ᵖ + 0.5)/10ᵖ`, ties toward +∞ on both sides, which
Python's banker's rounding and Postgres' half-away-from-zero would not have
agreed on) and floors the projected `distance_km`, so `ORDER BY`, the keyset
and the emitted value are one number; **meili** cannot be asked to round a
stored point, so its engine-side geo filter becomes a widened prefilter with
the exact cut in Python, and the `_geoPoint` window sort takes a snapped
centre — either end of the measurement on the grid destroys the continuous
probe. Every coarse prefilter is widened by half a cell diagonal: an
optimisation that removes correct answers is a defect.

Nothing about the two-band work changes shape. `distance_km` still drives
«Объявления поблизости» and the per-card distance — a card saying «12 км»
never needed metres.

### The card promise, enforced on every path

`_card_area`'s docstring promised "the card never carries full-precision
coordinates". The code under it ran only inside `geo_mode=rank`, which needs
`GEO_BANDS`, which is off — so on this fleet it was dead, and safe only by
accident (the host's card carries no coordinates). Where it did run it
*overwrote* `lat`/`lon` instead of removing what it did not recognise, so a
card carrying `geohash`, `latitude` or a nested `location` walked straight
through. Now, on every path and whatever the flags: a key naming half a pair
is rewritten onto the grid from the row's own columns, a key carrying a
position that cannot become an area is removed (the same reason the mixin
blanks the public geohash instead of truncating it — two differently-aligned
areas around one point intersect down to a sliver), and `geo_precision_km`
says how wide the area is.

### Also

- New deploy check **`stapel_search.W010`**: `CARD_COORD_PRECISION` and
  stapel-listings' `PUBLIC_COORD_PRECISION` are one published area described
  twice, and until the shared helper moves to `stapel-core` nothing else keeps
  them equal. Silent when stapel-listings is not installed.
- `docs/index.json`, `docs/schema.json` and the `search.query` schema
  regenerated; `SearchItemSerializer.distance_km` and `.card` now describe
  what they actually contain.
- The conformance suite asks as **staff** by default — two engines computing
  the same great circle must be compared on the arithmetic, not on the
  rounding that hides four decimals of it — and gains three `public_grid_*`
  scenarios so every engine is held to the grid as well.
- **Follow-up, deliberately not in this release:** `coarse_coordinates` now
  exists twice in the fleet, here and in `AudienceRedactionMixin`, and the two
  must agree. The durable home is `stapel-core`; that is a release under the
  whole fleet and this one is a privacy fix that ships now. Both call sites
  are named in MODULE.md → Known gaps.

## [0.12.0] — 2026-09-03

Minor, and both halves are flag-gated OFF: with `QUERY_UNDERSTANDING` and
`GEO_BANDS` unset the answer is byte-identical to 0.11.2, which the suite
asserts rather than claims.

### Query understanding — a query's words become filters

`understanding.py` turns «красные штаны» into `f.color=krasnyy` plus one word
of text, against the option space of the RESOLVED category (a global scan over
815k terms is not a query-path operation). Four rungs, one slug claimed at
most once: **exact** (a folded token equals an option caption or code — this
catalogue writes `{"label": "Красный", "value": "krasnyy"}`, so the code IS
the transliterated slug and the singular lands here), **translit**,
**alias**, then **vector** for morphology, which `text.py` deliberately does
not do.

What is extracted becomes a PRE-APPLIED, visible, REMOVABLE filter, reported
under a new `query_understanding` key. Each filter carries `param` — the
literal parameter to replay — plus `span` into the raw query, so a UI can
underline the words that became a chip and drop the chip by omitting the
parameter. New `qu=auto|off` lets a caller that is managing filters itself
stop the server re-adding the one the reader just removed. An explicit
`f.<slug>` from the caller always beats an extracted value, and an extracted
filter that was overruled reports `applied: false` — a chip that narrowed
nothing must not render as one that did.

The **alias rung is not an optimisation**, and the measurement is why it
exists. On this fleet's own corpus (LaBSE, 73,664 vocabulary labels)
«сяоми»~«Xiaomi» is 0.738 while «сяоми»~«Сом» — a fish — is 0.856: the vector
rung ranks the wrong answer first, and no floor separates them. «бош»~«Bosch»
is 0.658. Since `brand` and `model` are `ref_select` on this catalogue (all
704 of them), the vocabulary rung now asks each phrase as typed AND once more
through the curated equivalents, which is the only route from a phonetic
brand to its term.

A **bare numeral never becomes a filter on its own**. On a 20k-listing eval
corpus «айфон 17» sent the lone «17» into the option space, where it matched
at confidence 1.0 on `screen_diagonal`, `rim_diameter`, `residual_tread` and
three more — six columns that have a value called 17 and nothing to do with a
phone — and recall on that query fell from 1.00 to 0.00. A numeral means
something only beside the word it qualifies, so it stays available to the
vocabulary rung as part of a phrase and is refused only standing alone.

A hit whose similarity the provider did not STATE is refused outright rather
than given an invented number, and a hit below `UNDERSTANDING_VECTOR_FLOOR`
(0.86) is not dropped either — it survives as a SIGNAL that ranks through the
new `Hit.match_count` without excluding a row. A suggestion a human reads and
ignores may be wrong; a filter that silently narrows the answer may not.

### Geo bands — distance becomes a label, never a filter

An answer is ordered `near` first, then `far` carrying every remaining row, so
a query can never come back empty because of geo. `radius_km` and `bbox`
remain the only inputs that exclude anything.

One `items` list with a `band` per row, one cursor, plus `bands[]` for the
headings — not two lists, because two lists need two cursors and a client that
decides for itself where the boundary is will disagree with the server about a
row that changed band between requests. The band travels inside the cursor's
`sort_value` as a tagged composite; the wire shape is unchanged.

The bands are executed as two separate indexed queries and concatenated, NOT
as one query sorted by a band expression. Measured on a 1M-row corpus with
production's indexes: band-as-sort-key costs 656–699 ms for a 24-row page,
because the expression must be evaluated over every row before anything can be
sorted; the same page as per-band queries costs 0.3–2.7 ms. A page that
straddles the boundary is filled from both.

The near predicate is a geohash cell cover (`NEAR_BAND_CELL_PRECISION`, 4 —
a 25km disc covers 16–20 cells, each an indexed prefix range) narrowed by an
exact haversine, so a card labelled "nearby" never shows 30 km. The far band
is the NULL-SAFE complement: a row whose geohash sits inside the cover while
its coordinates are NULL would otherwise match neither band and vanish, and
`compute_geohash_draft` maintains the two on separate paths, so the state is
reachable. The invariant `count(near) + count(far) == count(unbanded)` is
asserted with that row deliberately constructed.

Cards gain `lat`/`lon` rounded to `CARD_COORD_PRECISION` (2, ~1.1 km) and
`geo_precision_km`, so a client draws an AREA rather than a seller's pin; the
exact `distance_km` still rides on the hit, computed server-side from the true
coordinates, so the reader loses no accuracy.

### Fixed

**The filtered ANN search was silently returning short answers — and this
one bites 0.11.x in production, not just the new code.** Every corpus shares
one `search_vector_embedding` table and one HNSW index, so an HNSW search
walks the graph for the whole space and only THEN drops the rows whose `kind`
does not match; a caller asking for N gets however many of its own kind
happened to survive. Measured on the live stand at 78k vectors, asking for
50: `vocab_label` returned **40**. Measured on a 118k-vector corpus with five
kinds: `vocab_label` returned 41, and a kind holding 20,000 rows returned
between **0 and 17** depending on the probe.

What that costs, measured on the labelled eval by changing nothing but this
setting: an arm searching listing vectors alone lost **75% of its recall**
(0.300 → 0.075) and **20 of 28 queries came back empty** (against 4). The
isolated arm is the honest measure — a fused condition confounds it, because
a starved facet rung also produces fewer spurious filters and so looks better
on some rows for the wrong reason.

It degrades invisibly — a short answer is indistinguishable from a corpus
with nothing more to offer — and it gets worse as other kinds grow.
`vector/store.search` now sets `hnsw.iterative_scan = relaxed_order`, probed
with `current_setting(name, true)` (a failed `SET` would abort the whole
transaction) and scoped with `SET LOCAL` inside an explicit `atomic()`, since
outside a transaction `SET LOCAL` is a warning and a no-op.

**An extraction that empties the page is withdrawn.** An extracted filter is
a guess about what a reader meant, and an empty page over a catalogue that is
not empty is the one outcome that proves the guess wrong: the query is re-run
without the extraction and the chips come back stamped `applied: false` with
`understanding_withdrawn` in `degraded`. First page only — a cursor names an
anchor inside a population, and changing the population underneath it would
repeat or skip rows rather than rescue anybody. When the plain text search
finds nothing either, the filters were a true description of what was
searched for and stay applied. This is the single measured win of the
2026-09-03 labelled eval: recall@10 **+0.057**, CI [+0.011, +0.125]; MRR@10 **+0.096**,
CI [+0.012, +0.203]; both P(gain) = 1.00, paired bootstrap over 28 queries.
It fired on 7 of them — every one a query whose extraction ANDed the page to
empty, e.g. «телефон на гарантии» picking up `brand=garantnik` at cosine
0.864. Larger than embedding every listing title bought, and free.

`_shared.geo_distance_km` returned `OUT_OF_RANGE` for a coordinate-less row
whenever a centre was given even with no `radius_km`, so the naive backend
dropped such rows while Postgres kept them. A bare centre bounds nothing; it
now returns `None`. Banding walked straight into this — `lat`/`lon` given only
as a band centre would have dropped exactly the rows the design promises never
to drop. The conformance suite never saw it because its only coordinate-less
document is a draft.

### Added

`text.token_spans()` — `tokenize()` with each token's offsets in the original
string, one regex and one definition of a word, so a caller pointing back at
what the reader typed cannot drift from what the normalizer saw.

One equivalents group in `dictionaries/ru.json`: `["брюки", "штаны"]`. The
same rule the brand groups follow, applied to a CATEGORY word — on the
labelled eval «красные штаны» scored 0.10 recall under every condition
because «штаны»~«Брюки» is 0.784 in the embedding space, below any floor
safe to apply, and no letter table reaches it either. The colour half always
resolved; the category half is what failed. Confirmed rather than assumed:
that one line takes q01 from recall 0.10 to **1.00** under every condition
and moves no other query. It also SUPPRESSES a wrong answer — without it
«штаны» is uncurated, so it transliterates to `shtany`, which matches nothing
in a Russian corpus. Only that pair was added: «кеды»
is a different shoe and «порты» would have been a guess, and this file's rule
is measured-not-guessed.

## [0.11.2] — 2026-09-03

Patch. Cap only: `stapel-attributes` admits 0.9.

stapel-attributes 0.9.0 changes one rule semantic — a VALUE predicate (`in` /
`not_in`) no longer matches a controller that reads EMPTY, so a
`require when X not_in […]` rule stops firing before anyone has answered `X`.
Two UX walkers had hit that wall on an imported catalogue: a field starred and
refusing "Next" while its own help line said it was needed only *if* another
field said so, with that field untouched.

This module reads a feature CONFIG to decide what is facetable and never
evaluates rules, so no verdict here shifts. The cap moves so a fleet can
install one attributes version instead of being pinned to the engine with the
defect by its least-recently-capped member. The suite is green against 0.9.0
with no edit.

## [0.11.1] — 2026-09-03

### Fixed

- A client fleet's hostnames were named in 0.11.0's changelog entry. No code
  change; the sweep that catches this runs pre-push in some repos of the
  fleet and not in this one, which is the actual gap.

## [0.11.0] — 2026-09-03

### Added

- Every category suggestion now carries **its own destination**: `count_scope`
  (`category` | `query_in_category`) and `query`, the exact `/query`
  parameters the row's `count` was computed for. Send them verbatim.

### Fixed

- **A suggestion's count promised a page the tap never opened.** The two row
  kinds count different things — a NAME row is a place and its count ignores
  the typed text; a goods-driven (`listings`) row is «where your words lead»
  and its count is already text-conditioned — and the answer did not say
  which. A storefront reading it had one rule for both. On a live stand it
  appended the query to every link, so «Одежда, обувь, аксессуары · 2» opened
  `?category=140/145&q=одежда` and showed NOTHING (no listing under
  that category spells the category's own name), and «Телефоны · 47» opened a
  page with 3. Both existing gates passed throughout: each hard-coded the
  destination its own row kind assumes, so between them they proved every
  arithmetic and nothing about the seam.
  `test_every_row_count_is_the_count_of_the_page_it_opens` is the replacement
  gate — it follows what the ROW declares, for every kind of row present and
  future.

## [0.10.5] — 2026-09-02

Patch (additive): `services.reconcile` + `manage.py search_reconcile`.

### Added — the sweep for writes that never became events

An index is only as honest as the events it is fed. A source write that
skipped its own emitter — a queryset `.update(status=...)`, a raw
`Model.save()` on an emitter too old to guard its index boundary, a lost
delivery — leaves rows the index still SHOWS and the source no longer
serves: ghost cards whose click answers «no longer published». Six of them
sat at the top of a client stand's feed and search results.

`reconcile(doc_type)` re-pulls every VISIBLE row through the same `ingest`
path a live signal uses, so the pulled document's `status` decides
(`visible_statuses`) and a key the source no longer serves is removed — no
second predicate, no special case for the ghost. Keyset-paged by `doc_key`,
so tombstoning a row mid-sweep cannot shift the cursor under the reader.
Idempotent, safe on a live stand.

It is deliberately distinct from the two jobs already here: `rebuild`
replays the source's whole snapshot (heavier, and also ADDS what is
missing), `reindex_stale` is the rolling beat catch-up over a bounded
batch. This one asks exactly one question — "is everything the index still
shows actually there?" — which is the question a ghost card fails.

`manage.py search_reconcile [--type X] [--batch-size N]` runs it over one
source or every registered one, and reports the ghost count per type: zero
is `SUCCESS`, anything else is a `WARNING`, because a sweep that keeps
finding something is a signal about the emitter, not routine hygiene.

## [0.10.4] — 2026-09-02

### Fixed — the goods verb broke the count law on Postgres; 0.10.3 shipped it red

The strict-predicate fix that stopped a brand-word typo from being offered
an unrelated category (`goods_suggestions_do_not_guess`) collided with the
older law the same verb lives under: the count on an offered row is the
count the tap will show (`suggest_categories`), and the tap's query()
widens through the trigram arm below `TYPO_FALLBACK_THRESHOLD`. On
Postgres the two scenarios could not both pass, main went red, and the
v0.10.3 wheel carries the collision. Reconciled by splitting the two
promises the verb was conflating:

- **WHICH** categories may be offered is the strict predicate's answer
  alone — a near-miss still nominates nothing;
- **THE COUNT** on each strictly-nominated path is re-answered by exactly
  query()'s own decision procedure for that (text, category) request —
  strict at or above the threshold, the trigram arm's grouped count below
  it, and a path whose faithful count lands on zero is dropped, because a
  promise of zero goods is not a destination.

Both conformance scenarios pass on naive and on a real Postgres 16.

## [0.10.3] — 2026-09-02

### Fixed — the store takes its promised growth step at 73k vectors

The exact scan store.py shipped with was measured at ~250ms over a
73k-row corpus on the target stand — outside the type-ahead's latency
budget, and exactly the size the module said would want an index. The
step, as promised, changes only the store: `ensure_index(dims)` builds an
HNSW EXPRESSION index over `embedding::vector(<dims>)` (the
pgvector-documented pattern for mixed-dims tables — the untyped column
stays, so two embedding spaces still coexist during a re-embed, each
index serving its own dimensionality), the search's ORDER BY casts
through the same expression whenever the model tag names its dims (one
query text, index or honest exact scan), and the index builder ensures
the index after every build. Measured on the same stand, same corpus,
same query: 249ms exact scan → 2.5ms index scan.

## [0.10.2] — 2026-09-02

### Fixed — the similarity floor becomes kind-aware

Calibrated on a live board: one floor cannot serve two corpora, because a
model's similarity range depends on what it is ranging over. LaBSE
separates cross-script brand-label matches («тимбирленд» → Timberland)
over a wide gap, but against 3.4k short Russian category names it scores
character-overlap accidents («кросовки» ~ «Креветки», 0.85) as high as
real matches — a global floor either drowns the dropdown in accidents or
starves the corpus where the net actually earns its keep. New
`VECTOR_KIND_FLOORS` (`{kind: floor}`, default `{}`) overrides
`VECTOR_SIMILARITY_FLOOR` per corpus; an explicit `floor` in a
`search.similar` payload still overrides both.

## [0.10.1] — 2026-09-02

### Fixed — 0.10.0's wheel did not carry the package 0.10.0 was

Same wound as 0.9.1, one layer down: pyproject's explicit
`[tool.setuptools] packages` list did not name `stapel_search.vector`, so
the PUBLISHED 0.10.0 wheel imports fine, boots fine, and raises
`ModuleNotFoundError` on the first suggest request with a query — for
every PyPI consumer; a git checkout was unaffected. The package is listed
now, and `test_every_python_subpackage_ships_in_the_wheel` derives the
required list from the tree itself, so an explicit list can no longer
silently under-ship. **Pin `!=0.9.1,!=0.10.0`.**

## [0.10.0] — 2026-09-02

### Added — the vector net under the deterministic floor

«тимбирленд» is not a prefix of «Timberland», not a substring, and no
transliteration table maps one onto the other — it is a phonetic spelling,
the class of query every deterministic layer (fold, synonyms, translit,
trigram) misses in its own honest way. An embedding space catches it,
because closeness there is learned from how people actually spell things.
New `vector/` package, flag-gated and OFF by default — off means off:
byte-identical answers, no request, no cache read.

- **Storage: pgvector, behind an honest gate.** One metadata table
  (`search_vector_embedding`, migration `0003`) exists everywhere; the
  `vector` column and every piece of SQL touching it exist only where the
  extension does (`vector/store.py`, raw SQL — no driver dependency, no
  ORM field). Untyped column + a `<model>@<dims>` tag on every row: two
  embedding spaces can coexist during a re-embed and are never compared,
  and changing the model makes the needed re-embed DETECTABLE. Exact
  cosine scans — perfect recall, single-digit ms at the intended corpus
  (10³–10⁵ short strings); the ANN growth step is one module's change.
  Without the extension: `degraded: ["vector_suggestions"]` and
  `stapel_search.W009` at boot, the usual posture.
- **Embeddings by comm name** (`VECTOR_EMBED_FUNCTION` → `llm.embed`,
  stapel-agent's provider seam): no HTTP client, key or proxy here. Query
  embeddings are cached a week under the NORMALIZED query — type-ahead
  traffic is Zipfian; every repeat of a popular misspelling is a cache
  hit, not a proxied round trip.
- **The normalizer is a seam, not a copy** (`VECTOR_QUERY_NORMALIZER`,
  `vector/seam.py`): `(raw query, language) -> canonical string`, used as
  both embedding input and cache key. Defaults to a `text.fold` wrapper;
  point it at the shared translit/alias canon when that layer exports a
  single-string form.
- **Suggest integration, below everything.** Vector rows are considered
  only when NO first-class row exists (the goods-driven fallback's own
  trigger), appended under whatever determinism produced, graded
  `match: "vector"` — a grade the ranking already sorts last-class, so
  the two layers cannot disagree about precedence. A destination already
  offered is never offered twice; the similarity floor
  (`VECTOR_SIMILARITY_FLOOR`) turns nearest-garbage into nothing.
- **`search.similar`** — the comm door for sibling modules
  (stapel-vocabularies' term typeahead): `{kind, q, language?, limit?,
  floor?}` → `{results: [{key, text, payload, similarity}], degraded}`.
  Flag off answers `degraded: ["vector_disabled"]` without paying for an
  embedding, so a caller can stay wired and follow this module's switch.
- **`VECTOR_CORPORA`** — MERGE registry `{kind: provider dotted path}`,
  empty by design (the `SOURCES` rule): the composite that knows
  categories and vocabularies declares the entries.
  `manage.py search_vector_index` builds the store; `--estimate` prices
  the corpus BEFORE any request is made.

### Fixed — 0.9.1 shipped half of this feature's wiring

The 0.9.1 release commit carried the `services.suggest` call into
`stapel_search.vector` without the package (a concurrent-release seam
defect in our own tree): on 0.9.1 every suggest request WITH a query
raises `ModuleNotFoundError`. 0.9.1 is superseded the hour it appeared;
pin `!=0.9.1`.

## [0.9.1] — 2026-09-02

### Fixed — «айфон» suggested plumbing siphons; «samsung» suggested nothing

The type-ahead on a classified stand answered «айфон» with exactly one
suggestion: «Сифоны» — the plumbing traps. Three small correctnesses lined
up to produce it. The ru dictionary's iphone group carries «ифон», a
loose-typing fragment that exists for SERP recall; against category NAMES
that fragment substring-matches exactly one thing on a real board, and it is
not phones. The siphon category happened to be stocked. And the ranking
sorted stocked-before-empty FIRST, across grades, so a stocked mid-word
accident outranked every word-boundary hit on the board. Meanwhile «samsung»
— a query the SERP answers with real listings — suggested nothing at all,
because no category name anywhere contains a brand word. A dropdown is a
promise about the next page; both halves of it were broken in opposite
directions. Three mechanisms, each with the failing case as its test:

- **Match class now outranks stock.** The strong grades (`exact` / `prefix`
  / `word`) sort as one class above `substring`; stocked-before-empty
  decides only BETWEEN real hits, where 0.7.0's product decision was right
  all along. A stocked «Сифоны» substring row loses to an empty «Телефоны»
  word row, and a substring-only answer still shows when nothing better
  exists — on a sparse board it may genuinely be the place.
- **Mid-word fragments no longer reach the name matcher.** `query_terms` —
  the suggest-only path; SERP normalization is untouched — drops a group
  member that is buried mid-word inside a sibling of its own group, with
  combining marks stripped for the containment test («ифон» is «айфон»
  minus the breve, which is precisely why the group carries it). Prefix
  stems survive («самсунг» ⊂ «самсунга», «авто» ⊂ «автомобиль»): the
  shipped groups inflect almost every brand, and a literal drop-every-
  substring rule would have deleted the brands themselves. The dictionary
  file is unchanged; the SERP keeps its recall.
- **When no name answers, the goods do.** A new OPTIONAL backend verb —
  `suggest_categories(doc_type, query, *, language, limit) -> [(category
  path, count)]`, implemented by the Postgres backend (one `GROUP BY
  category_path_arr` over `_where`'s candidate set, trigram fallback
  mirroring `query()`) and by the naive backend (the reference walk) —
  answers which categories hold documents matching the query. When the name
  matcher yields nothing in the strong class, those pairs become rows
  graded `listings`, ranked below `word` and above `substring`, each
  carrying the count the `?q=…&category=…` tap will actually show
  (asserted against the query endpoint, like the name-matched count gate).
  An engine without the verb — Meilisearch and OpenSearch today — answers
  exactly what 0.9.0 answered plus `degraded:
  ["category_listing_suggestions"]`; `search.E002` does not require it and
  the conformance scenario skips it.
- **Goods-driven rows read as places, not numbers.** Their display names
  resolve through ONE batched read of a new comm Function,
  `categories.names` (`CATEGORY_NAMES_FUNCTION`, stapel-categories 0.13+):
  `{ids: […]}` in, `{names: {id: {name, slug}}}` out. Ids are this
  module's, names are the tree provider's — the same ownership rule as
  every other category fact here. A segment the provider does not answer
  for keeps its id (a truthful segment, never an invented name), and a
  provider that is missing or down leaves every id in place with
  `degraded: ["category_names"]`. The `category` filter string keeps the
  IDS regardless: display changed, the tap did not.

## [0.9.0] — 2026-09-02

### Security — an identifier was indexed, countable and exactly queryable

Some catalogue attributes do not describe an object, they *identify* one: a
VIN, an IMEI, a serial, a registry number. They are legitimate fields —
mandatory, validated, moderated — and knowing one lets a stranger act as the
owner of that specific unit. Until this release the indexer was FeatureDef-
blind and the read path was unvalidated, so a VIN was written into all three
index shapes and every one of them answered a question nobody should be able
to ask:

- **`?f.vin=<value>` was a working exact-match oracle.** `build_facets`
  synthesized a `"vin=<value>"` term for every slug it saw, `parse_query`
  turned any `f.<slug>` into a facet filter with no check against the plan or
  the schema, and the match is exact equality. One hit confirms which listing
  is that car.
- **`?r.<slug>=a..b` was the same oracle for numerics.** A numeric mapping
  wrote a `SearchNumber` row, and a range filter is an indexed semi-join on
  it: twenty queries bisect the exact mileage or the exact serial.
- **`?facets=vin` re-enumerated the values.** A slug ranked past
  `MAX_FACET_FIELDS` could be re-admitted by naming it explicitly, and it came
  back as a value list with counts.

`FeatureDef.visibility` (stapel-attributes **0.8**) is the one place that
decision is now recorded — `public` by default, so nothing that existed before
the axis changed — and this release makes it three refusals, because each of
the three shapes leaks on its own.

**The writer is the fix.** `services.build_facets` skips a DAO whose own
`visibility` stamp says it is not public — `stapel_attributes.visibility.
is_public`, fail-closed on a stamp this library does not recognise, because
the alternative to "index nothing" is "index a VIN because somebody wrote
`private`". Nothing is written for it: no `facets` entry, no `facet_terms`
term, no `SearchNumber` row. The stamp travels WITH the value, so the indexer
needs no schema lookup — which matters, because a comm call in the write path
fails *open* when the provider is down.

`SearchDocumentInput.hidden_features` is new, optional and empty by default:
the producer's explicit denylist. It is the only channel the `features_search`
fallback has, because that projection is `{slug: [values]}` — values only, no
stamp, no type — and it is obeyed on the DAO path too, so an explicit denylist
beats a missing stamp. An existing mapper indexes exactly what it indexed
before.

**The plan is the second refusal.** `facet_plan` puts a non-public feature in
the HARD `excluded` set, beside `facet: false`: not counted, and an explicit
`?facets=<slug>` does not re-admit it the way a budget-`skipped` slug can. The
set is reported as `FacetPlan.hidden`. Visibility is read defensively off the
FeatureDef and then off its config, the `categories.path` canon again —
stapel-categories does not serve the field yet, and `public` is what a
category that says nothing reads as.

**The reader is the belt.** `services.search()` drops `f.<slug>` / `r.<slug>`
filters on a slug the category hides, before the query reaches an engine, and
reports them in the new `facet_meta.dropped_filters` — dropped, never
silently ignored. The answer is then a superset of what was asked for, which
is the property that makes it not an oracle: it discriminates nothing. A
cross-category query (no `category`) has no plan and drops nothing; that is
named in the code rather than papered over, because visibility is a property
of a FeatureDef, which is a property of a CATEGORY — the same slug can be
public in one branch and hidden in another — so no fleet-wide
slug→visibility map exists and one could not be right if it did.

### Existing documents stay leaky until they are reindexed

This release stops the indexer from WRITING a hidden value. It does not
retroactively remove the terms and numbers already in the index, and the read
path's belt only covers a query that names a category. Every stand carrying
documents indexed before 0.9.0 must run:

```
python manage.py search_rebuild --type <doc_type>
```

Pair it with the projection side: a value stored before its definition became
non-public still carries no stamp, so `listings_reproject_features` (stapel-
listings) has to re-stamp the values before a rebuild can see them.

### Changed

- Floor raised to `stapel-attributes>=0.8,<0.9` — `stapel_attributes.
  visibility` is imported by the indexer and by the facet plan.
- `facet_meta.dropped_filters` is a new response field (`schema.json`
  regenerated). Additive: a client that ignores it reads the answer as before.

## [0.8.1] — 2026-09-02

Patch. `__version__` said `0.7.0` in the 0.8.0 artifact: the version lives in
two places and the release moved one of them. Nothing else changed — 0.8.0 is
functionally this release and is left on PyPI rather than yanked, but a module
that misreports its own version is exactly the class of fact nothing
downstream can check, so it does not stand.

## [0.8.0] — 2026-09-02

### Fixed — the two rankings that decided what a buyer never saw

Both defects were measured on a live board at full catalogue scale (3583
categories, 3036 leaves, ~100 listings) and both were RANKING, not matching:
the right answer was computed, ranked below something worse, and cut.

**1. `/suggest` ranked an empty catalogue by name.** 0.7.0 sorted by live
count, then depth, then name. On a board where almost every leaf is still
empty every count is `0`, so the tie-break was the NAME — and «Мужская
одежда › Шорты», the node the buyer typed letter for letter, came THIRD
behind two «Брюки и шорты», because Б precedes Ш. A transliterated fragment
made it worse: «iphone» normalizes to «ифон», which is a mid-word substring
of «Сифоны» and of nothing else on the board, so a plumbing trap was the
single suggestion offered.

The order is now **stocked before empty, then match quality, then count,
then depth, then name**:

- stocked first keeps 0.7.0's product decision where it was right — a
  dropdown is a prediction of what the buyer will find;
- match quality is the new key and the only evidence that survives an empty
  corpus. `categories.suggest` grades every hit `exact` / `prefix` / `word` /
  `substring` (stapel-categories **0.10**), and the grade is what puts a
  word-boundary hit above one buried inside a word.

`MATCH_QUALITY` is exported and states the order once. An unknown grade
sorts last rather than raising, so a provider that grows a fifth kind
degrades instead of breaking a dropdown.

**Pairing:** deploy with stapel-categories >= 0.10. Against an older
provider every hit still arrives as `prefix` or `substring` and the ranking
still runs — it just cannot tell an exact name from a prefix, or a
word-boundary hit from a mid-word one.

**2. The facet plan spent its last budget slot on a body number.** On an
imported cars leaf — 59 features against `MAX_FACET_FIELDS` of 12 — 0.7.0
ranked on the author's flags alone (`show_at_title`, `show_as_badge`,
`mandatory`). `vin`, a mandatory `int`, took a slot; the vocabulary chain
(generation, modification, complectation, engine size, power) fell past the
cap. The SERP then offered a car buyer the body number and nine dealer
promotions to filter by, and not the make.

`_facet_rank` now sorts on TWO keys. First the band: a feature with a
bounded option set — inline `options`, or an `optionsRef` into a vocabulary
— outranks one without, always. That is not a slug list; it is the
difference between an axis a panel can draw as a list of choices and one it
cannot, and numbers lose nothing by it, because a range axis is drawn from
the category schema and from `core_ranges`, neither of which this budget
caps. Then the author's own flags, with one insertion: a vocabulary-backed
field ranks directly under `show_at_title`, because a catalogue's identity
chain is made of vocabulary values and a hand-written five-option `select`
is not.

Measured against the same 59-feature shape, the plan is now make, model,
colour, generation, modification, complectation, fuel type, transmission,
engine size, doors, body type, drive type — and the body number, the plate
and the nine promotions are the last things counted.

## [0.7.0] — 2026-08-31

### Added — the type-ahead offers CATEGORIES, with the SERP's own counts

Typing «шорты» into a classified has three right answers and none of them is
a string. 0.6.0's `/suggest` answered `{"items": ["Шорты мужские", "Шорты
карго", …]}` — titles, no destination, no idea which of the three clothing
branches a buyer meant. A search box on a board this size is a navigation
control before it is a query control.

```
GET /search/api/v1/suggest?q=шорты&limit=10
{
  "categories": [
    {"id": 101, "slug": "muzhskaya-odezhda-shorty", "name": "Шорты",
     "path": ["Одежда", "Мужская одежда", "Шорты"],
     "category": "46/48/101", "count": 128, "depth": 3, "match": "prefix"},
    …
  ],
  "terms": [...], "language": "ru", "degraded": [], "backend": "postgres"
}
```

- **`categories[]`** — every row carries the whole ancestor path (the only
  thing that tells three identically named leaves apart), the number of live
  listings behind it, and a `category` string ready to paste into
  `/query?category=`. Serving the joined ids rather than only the segments is
  deliberate: a frontend that invents its own join misses silently.
- **Ranking is live count desc, then depth asc, then name.** The row is a
  prediction of what the buyer will find; a path with two listings above one
  with two hundred is wrong on the only axis they care about.
- **`count` is the SERP's count, and the test says so.**
  `test_suggest_count_equals_the_serp_count` asks this module for the number
  and `/query` for the same category, and fails if they differ — code that
  merely resembles the SERP's predicate would pass review. The rule is the
  SERP's: `doc_type` + `visible`, and a category path PREFIX, so a parent
  counts its descendants.
- **One aggregate, never one count per row.** `GROUP BY category_path` over
  the index plus a prefix rollup, cached per `doc_type` and dropped by the
  indexer when a batch lands. Measured on Postgres 16 at 100k rows / 2850
  distinct paths: HashAggregate over a sequential scan, 35 ms — the right
  plan, not a missing index, since 95% of the table satisfies the predicate.
  `test_counting_is_one_aggregate_and_does_not_grow_with_the_answer` pins it.
- **`terms`** is the old `items`, renamed; `items` still ships as a
  deprecated alias for one minor, because removing a field a live frontend
  reads is a deletion and a deletion gets its own release note.
- **`type` is optional** when exactly one document type is registered. A
  type-ahead should not have to name the only corpus there is.
- **`Cache-Control: public` + a weak `ETag`, and `If-None-Match` → 304.** The
  module's first conditional read: this payload carries nothing that varies
  with the clock, which is what makes a validator worth sending. `query` has
  none and should not.

### Added — `categories.suggest`, declared and provided

Names, ancestry and the retired/test/soft-deleted state of a node belong to
stapel-categories, so they are asked for by comm name — the `categories.path`
canon applied a second time, no import either way. This module sends
already-normalized terms and receives nodes; it does not send a query
language, because there is exactly one of those and it lives here.
stapel-categories 0.9.0 is the provider. Without one, `/suggest` still
answers its `terms` half, reports `degraded: ["category_suggestions"]`, and
**`search.W008`** says so at deploy time.

### Fixed — `shorty` reached `шортй`, a word in no corpus

A SERP fix as much as a dropdown one. GOST sends both `й` and `ы` to `y`, so
the reverse direction is ambiguous, and the table picked `й` unconditionally
— turning the most common shape of a Latin-typed Russian noun, the plural
`-y`, into nothing at all, at HTTP 200, with an empty result set as the only
symptom. Position resolves it: `ы` follows a consonant, `й` follows a vowel.

- `shorty` → `шорты`, `moy` → `мой`, `krasnyy` → `красный`
- a medial `y` is untouched: `mayka` → `майка`
- `transliterate(transliterate("шорты")) == "шорты"` is now a test

### Changed

- `query.resolve_language` is extracted and shared. Suggestions resolving the
  language a second way would reintroduce, as a disagreement between the
  dropdown and the page it leads to, the live defect where `айфон` found 2
  and `iphone` found 15 because no header reached the service.
- `services.suggest(params, *, accept_language="")` — the header now reaches
  it, as it already reached `search`.

### Settings

`CATEGORY_SUGGEST_FUNCTION`, `SUGGEST_CATEGORY_CANDIDATES`,
`SUGGEST_COUNT_CACHE_TTL`, `DEFAULT_SUGGEST_LIMIT`, `MAX_SUGGEST_LIMIT`,
`SUGGEST_CACHE_SECONDS` — all documented in CONFIG.MD.

## [0.6.0] — 2026-08-31

### Added — the other half of the panel gets captions too

0.4.0 shipped `facet_labels` for slugs whose options are inline in the
category config and left the vocabulary-backed slugs out, on the reasoning
that their level lives outside the schema and inventing a caption would lie.
The reasoning was right and the conclusion was wrong, and one screen showed
why: a live panel read

```
Состояние: Новое 12 · Б/у 31          <- captioned by 0.4.0
Производитель: apple 13 · xiaomi 10   <- still a storage code
Модель: redmi-note-12 3 · c55 3
Встроенная память: 128-gb 18
```

Neither half was wrong about its own type. The panel was wrong as a whole,
and the four rows a buyer of a phone actually uses are all in the bottom half.

- **`facets.vocabulary_labels(plan, counts)`** resolves the captions AFTER the
  count, through `stapel_attributes`' vocabulary resolver — the same
  abstraction `ref_select` validates and snapshots through, so a deployment
  wires a vocabulary once and every reader of it agrees. It cannot happen in
  `facet_plan`: a level of a real phone catalogue holds 15 844 terms and the
  plan does not know which of them a query will produce. What a query produces
  is at most `MAX_FACET_VALUES` codes per slug, asked for in one batched call
  per slug — asserted, so a future edit cannot turn it into a loop.
- **`FacetPlan.vocabulary_refs`** — `{slug: (vocabulary, level)}`, the address
  the post-count pass needs. Not captions.
- `translatable` is `False` for these without asking: a vocabulary term's
  label is literal text an owner curated, never a translation key. That is
  most of the difference between a vocabulary and an inline option list.
- **A code the vocabulary cannot resolve is ABSENT from the map, not echoed.**
  This is why the pass calls `VocabularyResolver.labels` rather than
  `refs.resolve_labels`: the latter labels an unresolved code as itself, which
  is correct for a stored DAO (something must be shown) and destroys the
  distinction here, where the map is an overlay. `{"apple": "apple"}` would
  make a map that resolved nothing look exactly like one that resolved every
  term to its own name — and `realme`'s catalogue label really is `realme`.
- **No resolver registered answers exactly as before.** A caption is an
  improvement on a code, never a precondition for answering; a resolver that
  raises is a warning and an uncaptioned facet, never a failed query.

Companion to stapel-attributes 0.7.0, which does the same thing for the same
defect on the write side: an inline `select`'s DAO now carries the option copy
it used to throw away, so `b-u` stops reaching a listing card. Between them a
code no longer reaches a reader on either surface.

## [0.5.0] — 2026-08-31

### Added — the cross-script reach is a conformance scenario, not a unit test

0.4.0 fixed the two mechanisms behind «айфон» finding 2 where `iphone` found
15 — the unresolved language and the brand forms transliteration cannot reach
— and proved both against `normalize_query`. That is the mechanism, but it is
not the defect. The defect was a COUNT, and a normalizer that expands
perfectly into an engine that ignores the expansion answers 2 just the same.
That is not hypothetical: it is exactly how the shipped `ru` dictionary sat
unused since 0.1.0 while every unit test over it passed.

- **`SCENARIOS` gains `synonym_cross_script`.** The existing
  `synonym_expansion` covers Latin query -> Cyrillic text, which is the half
  that was never broken. The new one covers the half a Russian buyer actually
  types against a Latin brand catalogue — «айфон» and «эпл» reach the Apple
  document, «самсунг» reaches the Samsung one — and it carries its own
  negative in the same scenario, so no engine can pass the reach without also
  passing the restraint: «эпоксидка» is Cyrillic, phonetically near two
  curated groups, in none of them, and must find nothing. Green on all three
  engines (naive, Postgres FTS, Meilisearch).
- Corpus-level assertions through `services.search` for the six brands
  measured live, plus the symmetry itself — `iphone` and «айфон» must answer
  the *same* key set, which is the sentence the report actually made.

**A third-party backend must now pass one more scenario**, which is why this
is a minor and not a patch. No runtime behaviour changed.

### A note on where the synonym data comes from

Deriving the brand groups from vocabulary term labels was considered and
measured against the live catalogue rather than assumed. It does not work,
and the measurement is worth keeping:

- A `Vendor` level is `{code: "apple", label: "Apple"}` — **both sides
  Latin**. A code<->label synonym source emits nothing a Cyrillic query can
  use. `эпл` is not derivable from any row that exists.
- A `Color` level is `{code: "chernyy", label: "черный"}` — a genuine
  cross-script pair, and already reachable: `stapel_vocabularies.slug`
  produces a code with a GOST-like table close enough to
  `stapel_search.text.transliterate` that the query term folds onto the code
  without any dictionary at all.

So the curated groups stay curated, because phonetic spelling is not a letter
mapping; and the *labels* problem is closed where labels live, by attribute
DAOs carrying their display snapshot (stapel-attributes 0.7.0), not by
shipping a derived dictionary this module would then have to keep in step
with someone else's catalogue.

## [0.4.0] — 2026-08-31

### Added — a listing's own price is a filter axis

`r.price` answered `count: 0` for every bound, at HTTP 200, on a live
classified board. Every range predicate resolved against the
`SearchNumber(slug, value)` side table, which is written only by numeric
*attribute* mappings; price is a column of the document, so the semi-join
found nothing and said nothing. Meanwhile `price_base` had declared
`filter:range` among its read paths since 0.1.0 — the contract claimed the
capability before any code implemented it, and `IDX002` passed because the
prefix was implemented *somewhere*.

- **`index_schema.CORE_RANGE_FIELDS`** — `{"price": "price_base"}`, emitted
  to `docs/index.json` as `core_range_fields`. An entry reserves the slug
  fleet-wide, so the map is short and lives in the contract rather than
  inside one backend.
- **`backends/_shared.split_ranges`** is the single place the two axes part
  company; postgres, meili and naive all call it, so they cannot drift about
  what `r.price` means. A core range is a plain column comparison, so a NULL
  price is outside every bound — an unpriced listing is not a cheap one.
- **`core_range_price` is a conformance scenario.** A backend that forgets
  the split fails the suite instead of quietly answering zero.
- `facet_meta.core_ranges` announces the axes, so a panel offers «Цена от …
  до …» without keeping its own list of which slugs are core.

### Added — the caption ships with the count

Facet buckets were `{value: count}` and nothing else, on the reasoning that
the frontend has the category schema already (spec §1.3). True of a compose
form, which fetches the category to draw itself; false of a SERP, where a
host rendering a panel from the search answer alone printed storage slugs at
buyers — «Состояние: **b-u**», «Вид объявления: **prodayu-svoe**».

- **`facet_labels`** — `{slug: {translatable, values: {value: caption}}}`,
  built from the same option dicts `facet_plan` already walks for
  `closed_options`, so it costs no extra I/O. `translatable` rides along
  because `b.apple` and `Б/у` are both strings and the reader cannot tell a
  key from a caption by looking.
- A vocabulary-backed slug is **absent** from the map rather than guessed at:
  its level lives outside the category schema.

### Changed — the facet budget goes to what the category flagged

`MAX_FACET_FIELDS` overflow was decided by authoring order, an accident of
the feed a category was imported from. Live, a phone board counted parcel
weight, length, height and width — the delivery block is authored first —
and reported Colour and RAM as `skipped`.

- `facet_plan` ranks by `show_at_title`, then `show_as_badge`, then
  `mandatory`, then the authored order as a stable tie-break. No list of
  slugs lives in this module.
- **`facet: false`** on a FeatureDef (or its config) drops the feature from
  the plan entirely — neither counted nor `skipped`. Default `true`, so a
  category that says nothing is unaffected. The `categories.path` canon
  again: name the field the owner does not serve yet, consume it the moment
  they do. It is what an author needs to say "the parcel's width is a
  shipping input, not a filter" — which no library can infer from the type,
  because the same `int` is a filter axis one category over.

### Fixed — a multi-word synonym was a 500, and the notice about it was false

- **`syntax error in tsquery`.** Every group member was spliced into one
  `to_tsquery` string after stripping `'` and `\`, so a multi-word member
  produced `to_tsquery('(бу | б/у | бывший в употреблении)')`. The shipped
  `ru` dictionary has held that phrase since 0.1.0; it reached no engine only
  because nothing resolved a language. `_tsquery_expression` renders
  single-word members as `to_tsquery` alternatives and multi-word ones as
  `phraseto_tsquery` terms, OR-ed with `||` within a group and AND-ed with
  `&&` across groups.
- **`PostgresSearchBackend` now declares `phrase_synonyms: True`.** The old
  `False` described the rendering, not the engine: `phraseto_tsquery` *is*
  the adjacency the capability names.
- **A shortfall is a property of the answer, not of the engine class.**
  `phrase_synonyms` was reported for every query with text, so every buyer
  saw a yellow «Синонимы не подставлялись» on every SERP — a sentence that
  was also untrue, since query-side expansion runs on every backend and
  `iphone` did reach `айфон`. It is now reported only when
  `NormalizedQuery.multiword_expansions` is non-empty, i.e. when this query
  actually had a phrase to lose. `exact_total` has been governed this way
  since 0.2.0; both are now the same rule.
- **`degraded[]` is deduplicated across layers, not only within each.**
  `_degradations` derived a shortfall from `capabilities()` while the
  backend reported the same one from the branch it took, and every answer
  shipped `["phrase_synonyms", "phrase_synonyms"]`. The postgres backend no
  longer re-emits what the service derives.

### Fixed — the dictionary that silently did not apply

`language` resolves as `lang` → `Accept-Language` → `DEFAULT_LANGUAGE`, and
it selects the dictionary. A Russian board on the `"en"` default therefore
analyzed every header-less request with the English dictionary: no ru
equivalents, no transliteration, no sign of it anywhere. Measured live —
`айфон` 2, `iphone` 15, and the same `айфон` with `?lang=ru` 16.

- **The answer states its `language`.** The only place a caller could ever
  have seen which dictionary answered.
- **`search.W007`** warns at deploy time when `DEFAULT_LANGUAGE` has no
  dictionary while other languages do — silent on a genuinely English
  deployment.
- **`dictionaries/ru.json` v2** adds the brand forms transliteration cannot
  reach, because a Russian buyer types the brand as it *sounds*: `эпл` is
  not `epl`. Apple, realme, honor, oppo, vivo, tecno, infinix, nokia,
  motorola, sony, asus, lenovo, zte, oneplus, google/pixel, nothing, ipad,
  airpods, plus the `ксиоми`/`редми`/`poco` spellings the existing xiaomi
  group missed. Contract data in its designated home, under the existing
  `search_dictionary_lint` gate.

347 passed, 52 skipped (postgres backend conformance included).

## [0.3.2] — 2026-08-31

### Added — the composite type is not a search axis

stapel-attributes 0.6.0 registers `group`, the composite kind: one feature
holding a list of **rows** of child DAOs. Undeclared it would have reached
`DEFAULT_FACET_MAPPING` — the generic term branch `search.W002` exists to
flag — and `test_every_builtin_attribute_type_has_a_declared_mapping` would
have gone red on the floor it already allows.

- `BUILTIN_FACET_MAPPINGS["group"] = FacetMapping("skip", …)`, next to
  `header`. A group has no single value to filter on: five discount-ladder
  steps are one answer, not five terms, and flattening them would count a row
  rather than a listing. A composite is a form shape, not a search axis; a
  child worth filtering on belongs outside the group.
- **A `skip` slug named explicitly in `facets=` is now refused too.** The plan
  built its exclusion from the category schema but then re-admitted any
  requested slug with `kinds.setdefault(slug, "term")`, so an explicit
  `facets=ladder` (or `facets=heading` — `header` had the same hole since
  0.1.0) planned a term facet over a slug the writer never indexes, and the
  panel answered empty for every query. `facet_plan` now carries the skipped
  slugs and drops them from `requested`.

The dependency floor stays `stapel-attributes>=0.5,<1.0`: declaring index
semantics for a slug the installed library may not register costs nothing, and
this module needs nothing from 0.6.

## [0.3.1] — 2026-08-30

### Added — index semantics for the two vocabulary-backed attribute types

stapel-attributes 0.5.0 brings `ref_select` and `ref_hierarchical_select`:
selects whose options live in an external vocabulary instead of inline in the
category schema. `BUILTIN_FACET_MAPPINGS` is keyed by attribute-type slug and
`test_every_builtin_attribute_type_has_a_declared_mapping` compares it against
the live registry, so the moment the floor moved to 0.5 the two new slugs were
undeclared — and an undeclared slug is not an error, it is the `search.W002`
generic branch, which is precisely the silent-default disease that gate exists
to stop. They are now declared:

- `ref_select` -> `term`, `ref_hierarchical_select` -> `path` — the same pair
  their inline twins `select` / `hierarchical_select` get, and for the same
  reason: a ref DAO stores term **codes** in `value` and carries `labels` only
  as a display snapshot, so the codes are the axis and a path still rolls up
  by prefix.
- `facet_plan` builds **no closed option set** for a vocabulary-backed field.
  Zero-filling means answering with every option the schema declares, and a
  ref field declares none — its level lives outside the schema and can hold
  thousands of terms (14 962 phone models in the catalogue this was designed
  against). The test is a config carrying `optionsRef`, not a hard-coded type
  slug, so a host type that points at a vocabulary the same way plans open too.

### Changed
- Dependency floor `stapel-attributes>=0.5,<1.0`.

## [0.3.0] — 2026-08-30

### Added — `user.merged`: a guest's documents stay findable after signing in

When stapel-auth folds an anonymous guest into an existing account on sign-in
it DELETES the guest row. `SearchDocument.owner_key` is a copy of the source's
owner, and nothing else in the fleet corrects it: the source modules re-parent
their own rows with a bulk `UPDATE` and emit no per-document signal, so an
index left alone kept every one of the guest's documents filed under an id
that can no longer sign in — missing from "my listings", and never erased,
because no erasure was ever requested for it. `user.deleted` was the wrong
tool for it in both directions: that handler *removes* documents, and a merge
removes nothing.

stapel-core 0.52.1 makes the omission a system-check ERROR
(`stapel_core.lifecycle.E001`): an app that answers one half of an account's
life cycle and not the other has a silent wrong answer for the other half, and
the failure has no symptom at the seam.

`services.reassign_owner(from_key, into_key)` is the new service; the
`user.merged` subscriber in `actions.py` is a thin wrapper over it.

- **It is a re-index, not an `UPDATE`.** The index has two halves. Rewriting
  only the table would leave the engine's copy of every document owned by the
  account that stopped existing, so each touched row is pushed back through
  the same `_row_to_index_document` path a signal write uses.
- **It is deliberately not a re-pull**, which is the shape every other
  invalidation in this module takes. Two reasons: `ingest` re-reads the
  source, which may not have processed its own merge yet, and would then
  re-stamp the guest's id onto the row this handler had just corrected — with
  no per-document signal ever coming to fix it; and `ingest` treats a
  document missing from the source's answer as a *delete*, which a transport
  hiccup during a merge must not trigger. A merge changes exactly one indexed
  thing, and the row already holds the rest.
- **Signal-owned columns are untouched** (`boost`, `promoted`, `popularity`,
  `promotion_expires_at`), and so are the ordering tokens (`source_seq`,
  `source_event_id`) — those record the SOURCE's last word about a document,
  and a merge is not one. A merge must not undo a promotion, and must not make
  a later real event look stale.
- **No ordering raise.** Unlike the modules that hold a real FK to the user
  table, `owner_key` is an opaque `CharField`: nothing has to exist here
  before the id can be written, so there is no "survivor not projected yet"
  case to retry. Idempotent for the same reason — a redelivery matches no rows
  and reports zero.
- **Malformed and missing ids are logged and dropped.** An escaping exception
  is a poison pill the bus redelivers forever, and no redelivery fixes a typo.

The handler walks index rows rather than the source registry, so a host that
has dropped a source from `STAPEL_SEARCH["SOURCES"]` has not thereby given up
its documents' ownership.

Schema: `schemas/consumes/user.merged.json`. Tests: `tests/test_user_merged.py`.
No migration, no query-surface change.

## [0.2.2] — 2026-08-24

### Fixed — `stapel_search.__version__` said 0.2.0 in the 0.2.1 release

The version bump moved `pyproject.toml` and not the module constant beside it,
so 0.2.1 shipped reporting itself as 0.2.0. Package metadata was correct (pip
resolves the right thing), but anything reading `stapel_search.__version__` —
a host's drift check, a support log — was told the wrong release. `make lint`
and `make contract-check` do not cover it; `tests/test_contract.py::
test_the_version_matches_pyproject` does, and it is the gate that caught this.
0.2.1 cannot be re-uploaded, so the correction is a release of its own.

No behaviour change from 0.2.1.

## [0.2.1] — 2026-08-24

### Fixed — a tighter radius stopped returning MORE results, and then any

The Postgres backend's geo prefilter narrows candidates by the geohash cell
containing the whole search box, and it ANDed `d.geohash LIKE 'prefix%'`
unconditionally. `SearchDocument.geohash` is `blank=True, default=""`, so a
source may fill `lat`/`lon` and leave it empty — which is the case on any
deployment where nothing has stamped the column on the source rows yet. Every
such document failed the LIKE and left the candidate set, in front of an exact
`lat`/`lon` box test three lines below that would have matched it.

The failure was silent (no degradation flag, no log line) and INVERTED: a
tighter box shares a longer geohash prefix, so the smaller the radius the more
documents were dropped. Measured on a live fleet whose listings all carry
coordinates and no geohash — `radius=50km` → 0 results, `radius=500km` → 3
results with the nearest at 11.67 km, a listing the 50 km search must have
returned.

A document with no geohash is *unknown*, never *elsewhere*. The prefilter is an
optimisation over the box beside it, and an optimisation that removes correct
answers is a defect, so it now narrows only documents that carry the column it
reads. The naive backend (no prefilter) and Meilisearch (`_geoRadius`, no
geohash column) were already correct.

Pinned by `test_a_document_with_no_geohash_is_still_found_by_a_tight_radius`.

**Note for hosts.** Stamping `geohash` on the source rows is still worth doing —
it is what makes the prefilter an index-backed narrowing rather than a full box
scan. `stapel-geo` publishes `geo.geohash_encode` for exactly that, and
`stapel-geo`'s MODULE.md documents listings' `geohash` column as its consumer.
Correctness no longer depends on it; performance at scale does.

## [0.2.0] — 2026-08-24

### Fixed — the count contract: never `0` beside items

A relevance query answered `count: 0` with a full page of `items` and
`degraded: ["exact_total"]`, and the storefront printed «Примерно 0
объявлений» over the visible cards. Two causes, both closed:

- **The Postgres total was counted over the wrong arm.** The typo fallback
  answers from the `word_similarity` arm; the total kept counting the
  `to_tsquery` arm that had just found nothing. `_candidate_count(q,
  trigram=...)` now counts the same question the page answered.
- **Nothing enforced the invariant above the backends.** `services`
  now floors every engine's number with what the page proves — the cursor's
  offset, the rows on this page, and one more when `has_next` says another
  exists — so a number under that floor becomes the floor and is marked a
  lower bound. `count: 0` beside a non-empty `items[]` is unreachable by
  construction, for a third-party backend too.

### Changed — wire meaning (the minor)

- **`count` is now nullable.** `null` means the engine cannot say and is
  rendered as no count at all. Unknown was previously spelled `0`, which is
  a claim rather than an absence.
- **New `count_is_lower_bound: bool`.** True when `count` is a floor: at
  least this many match, possibly more. Render `N+`, never `N`. Postgres
  sets it past `FACET_CANDIDATE_CAP`; Meilisearch sets it when the result
  window truncated the engine's answer.
- **`exact_total` describes the ANSWER, not the engine**, and equals `count
  is not null and not count_is_lower_bound`. `degraded: ["exact_total"]`
  follows it, so an engine with no guaranteed exact total no longer reports
  a small, exactly counted candidate set as degraded.
  `BackendCapabilities.exact_total` keeps its meaning ("exact at ANY corpus
  size") and stays the engine-level declaration.
- Meilisearch no longer reports `estimatedTotalHits` as an exact total: below
  the window the ranked rows are counted (the estimate also counts the rows
  the geo pass just removed), and past the window the number is a floor.
- `QueryResult.total` is `int | None` and gains `total_is_lower_bound`.
  A backend that returns the old shape still works — the service enforces
  the invariant on top of it.

### Added

- Conformance scenario `count_never_contradicts_hits`: no engine may report
  fewer matches than the page it just returned, checked on the plain and the
  fuzzy (relevance) path.
- Frontend note: a `degraded[]` that contains **only** `exact_total` is a
  count nuance, not a failed search, and must not raise a degradation
  banner (`@stapel/search-react` 0.4.0 implements this).

## [0.1.0] — 2026-08-21

First cut: a materialized search index with one swappable engine seam, three
shipped engines behind a single conformance suite, and a mechanical gate
against the defect that killed the legacy it replaces.

### The index

- `SearchDocument` / `SearchNumber` / `SearchSignal`, owned by this module in
  **both** topologies. `Projection`'s local mode has no table and only a keyed
  batch read, and search answers "find the matching ones" rather than "give me
  fields for these keys" — so the index is a real table, and all four
  Projection guarantees are borrowed **by name** instead: idempotency on
  redelivery (`source_event_id`), ordering (`source_seq`), `rebuild` from the
  owner's snapshot with the `{cursor, limit} → {rows, cursor, total}` contract
  verbatim, and `drift_check`.
- `SearchNumber` is a narrow side table because a btree on a JSONB path would
  need a migration per slug — impossible against an open category schema — and
  `jsonb_path_ops` answers containment, not `<`/`>`. Every range predicate is
  an indexed semi-join instead.
- Models carry `@access.ops`: an admin hand-editing a derived row produces a
  value the next re-index silently reverts, so the admin is read-only too.

### Event → pull

- Sources are an open registry (`BUILTIN_SOURCES = {}`). A `SourceSpec` names
  the invalidation signals, the keyed-batch content Function, the cursor
  snapshot Function and the mapper — and it is declared by the **composite**,
  the one place allowed to know both the corpus and the index.
- The `listing.*` payloads carry identity only, so the event is a signal and
  the document is pulled over comm. The same `call()` is in-process in a
  monolith and a bus round trip in a split.
- **Visibility comes from the pulled document's `status`, never from the event
  name.** Republishing a live listing emits `listing.updated` with
  `status: pending` and emits no `listing.removed` at all; an index reading
  event names would keep a withdrawn listing searchable. A key the source no
  longer serves is the source saying "deleted".
- One dispatcher serves every registered source (the stapel-docs INGEST form);
  a broken registry entry raises `ImproperlyConfigured` rather than
  log-and-skip.

### Engines

- **`PostgresSearchBackend` (default)** — `russian`-family FTS with per-language
  configs, a `pg_trgm` second arm that keeps the AND semantics of the first
  (widening spelling, never meaning), and the two GIN structures: `facets`
  jsonb with `jsonb_path_ops` for filtering, `facet_terms text[]` for counting.
  The three Postgres-only columns are added by migration 0002 and maintained by
  the backend, which keeps the model portable and `FTS_CONFIGS` a setting
  rather than something frozen into a migration.
- **`MeilisearchBackend`** behind the `[meili]` extra — native typo tolerance,
  exact totals, exact facet counts and `_geoRadius`. Ordering, scoring and
  keyset pagination run through the **shared** code the naive backend runs, so
  two engines agree because they execute the same ordering function.
- **`NaiveSearchBackend`**, declared — it exists so the Postgres backend never
  has to degrade into a silent `icontains`. A SQLite demo gets an honest
  `typo_tolerance: False` instead of a worse engine wearing the same name.
- **`OpenSearchBackend`** — a pointer, not a promise.
- Differences travel in `BackendCapabilities` and reach the caller as
  `degraded: [...]`. Nothing degrades into a log line.

### The conformance suite

- `stapel_search.testing` — 48 scenarios, public and importable, written
  **before** the second backend rather than after. All three shipped engines
  pass it; Postgres skips exactly the two capabilities it honestly declares
  false, and Meilisearch skips none.
- Release rule: a new backend without a green run does not merge. A scenario
  may be skipped only when the matching capability is `False`, and it *fails*
  when the capability is `True` and the behaviour diverges.

### The gate against "indexed silently, read by nothing"

- `INDEX_FIELDS` — 28 fields, each with a source, the query capabilities that
  READ it, and the pytest node id that proves the round trip. Emitted to
  `docs/index.json`; the dataclass refuses a field with no read path and no
  test, so "for later" is not expressible.
- `tests/test_index_contract.py` — one round trip per field, against the
  configured engine, every one with a mandatory negative half.
- `stapel-index-lint` (stapel-tools 0.42.0, composed into `stapel-verify`) —
  IDX001…IDX005 statically. It found four real dead-haulage fields on its
  first run here; they are now waived by name with reasons.

### Query contract

- `type`, `q`, `lang`, `category` (prefix rollup), `f.<slug>` (OR within,
  AND between), `r.<slug>` ranges, `lat`/`lon`/`radius_km` or `bbox`, five
  sorts, `facets=on|off|<slugs>`, and an opaque keyset cursor whose envelope
  is `AnchorPagination`'s exactly — `AnchorPagination` anchors on one model
  field and relevance is not a column in any engine, so the cursor differs and
  the envelope does not.
- `min_lon > max_lon` crosses the antimeridian, borrowed verbatim from
  `GeoSearchBackend.bbox` and the first scenario of the conformance suite.
- Deep paging past `MAX_RESULT_WINDOW = 1000` is **refused**, not truncated:
  one explicit shared limit is what makes the engines interchangeable.
- `lang` picks the analyzer always and narrows the corpus only when a caller
  typed it — an `Accept-Language` header must not hide a whole catalogue.

### Facets

- Drill-down semantics: each facet is counted with **its own filter removed**,
  so choosing a value does not zero its neighbours.
- `FACET_CANDIDATE_CAP = 15000`, calibrated by benchmark rather than feel: a
  single connection stays comfortable to ~130k candidates while eight
  concurrent clients breach the 200ms target at ~31k. The `TABLESAMPLE`
  fallback is live from day one and reports `approximate: true`.
- A closed option set answers with **every** option, zeros included — that is
  the reason a category plan exists rather than "count what showed up".
- Facet semantics per attribute type live here, keyed by type slug and cached
  on stapel-attributes' own `registry_version()`. An eleventh, host-registered
  type indexes by a generic default **and raises `search.W002`**.

### Ranking and disclosure

- `GET /search/api/v1/ranking` and `docs/ranking.json` are rendered from the
  scorer registry that does the ranking, under the same drift gate as every
  other artifact — the P2B Art. 5 text cannot drift from the behaviour.
- `promoted` is serialized on every item under every sort, false included
  (DSA Art. 26).
- An explicit sort never receives a promotional boost — structural, not a
  setting: `promotion_boost` declares `relevance` and nothing else.
- `popular` is absent from the shipped sorts, because no popularity signal
  exists in the fleet. `search.W004` applies the same rule to a host.

### Text

- One normalizer for every engine: rewrites, stopwords, symmetric synonym
  groups, transliteration. Morphology stays in the engine. Stopwords are
  removed from the query only — a corpus indexed without them can only be
  repaired by reindexing everything.
- Diacritic folding is done in Python for indexed text and queries alike, so
  the Postgres `unaccent` extension is not required and nothing degrades
  without it. Cyrillic diacritics are deliberately preserved: NFD decomposes
  «й» into «и» + breve, and dropping it would merge two different letters.
- Shipped `ru` and `en` dictionaries as contract data, extensible by settings
  or at runtime, with `manage.py search_dictionary_lint` over cycles,
  duplicate group membership and stopword/synonym collisions.

### Surface and operations

- `GET query|suggest|ranking` (anonymous, module-namespaced throttles),
  `GET health` and `POST reindex` (operator).
- comm Functions `search.query` and `search.reindex`; Actions consumed:
  `search.signal`, `category.changed`, `user.deleted` (GDPR erasure reaches
  the index — derived data is still data).
- Management commands `search_rebuild`, `search_drift_check`,
  `search_apply_settings`, `search_dictionary_lint`; beat tasks
  `search_reindex_stale`, `search_expire_signals`, `search_purge_tombstones`.
- Seven contract artifacts under one drift gate: the quintet plus
  `index.json` and `ranking.json`. `translations/errors.{ru,es}.json` ship in
  the first release — the stapel-docs lesson, not repeated.
- `e2e/run_e2e.py` runs one identical assertion function against Postgres and
  then Meilisearch, after changing a single settings key. That is the proof
  the seam is real, and it also measures the ≤5s freshness target.

### Known gaps

- `categories.path` has no provider in the fleet. The canonical name is
  declared now; until something answers it, `category_path` degrades to one
  segment — exact-category filtering works, rollup does not, `search.W006`
  says so at deploy time and every answer carries
  `degraded: ["category_rollup"]`.
