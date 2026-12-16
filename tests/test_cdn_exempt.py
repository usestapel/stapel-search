"""The index claims no CDN media: ``card`` is a derived copy of the source's card.

Its ``image`` / ``images`` refs are claimed by the entity that owns them. The
module declares that in ``CDN_EXEMPT_FIELDS`` so the boot check and
``cdn_claims_audit`` stay clean while the column really holds refs.
"""
import json
from io import StringIO

import pytest
from django.core.management import call_command

from stapel_search.models import SearchDocument

REF = "image/" + "a" * 64


def test_card_is_exempt_with_a_reason():
    from stapel_core.django.cdn.claims import exempt_fields, is_exempt

    assert is_exempt(SearchDocument, "card")
    assert exempt_fields(SearchDocument)["card"].strip()


def test_the_module_declares_no_claim():
    from stapel_core.django.cdn.claims import claim_for

    assert claim_for(SearchDocument) is None


def test_e003_is_clean_for_the_module():
    from stapel_core.django.cdn.checks import unsanctioned_media_fields

    import stapel_search.models as m

    models = [SearchDocument, m.SearchNumber, m.SearchSignal]
    assert unsanctioned_media_fields(models) == []


@pytest.mark.django_db
def test_audit_does_not_flag_refs_in_the_card():
    SearchDocument.objects.create(
        doc_type="listing", doc_key="1", card={"image": REF, "images": [REF]}
    )
    out = StringIO()
    call_command("cdn_claims_audit", "--json", stdout=out)
    report = json.loads(out.getvalue())
    flagged = json.dumps(report)
    assert "SearchDocument" not in flagged, report


def test_without_the_exemption_the_audit_would_flag_it(monkeypatch):
    """Inversion: the exemption is what keeps the audit quiet."""
    from stapel_core.django.management.commands.cdn_claims_audit import audited_fields

    assert "card" not in [f.name for f in audited_fields(SearchDocument)]
    monkeypatch.setattr(SearchDocument, "CDN_EXEMPT_FIELDS", {}, raising=False)
    assert "card" in [f.name for f in audited_fields(SearchDocument)]
