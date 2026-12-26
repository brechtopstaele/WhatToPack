from pathlib import Path

from babel.messages.extract import extract_from_dir
from babel.messages.mofile import read_mo
from babel.messages.pofile import read_po

from whattopack.i18n import LANGUAGES
from whattopack.services.rules_storage import default_rules

PACKAGE = Path(__file__).resolve().parent.parent / "whattopack"
CATALOGUE = PACKAGE / "translations" / "nl" / "LC_MESSAGES"
KEYWORDS = {"_": None, "_l": None}


def test_every_text_is_translated():
    methods = [("**.py", "python"), ("templates/**.html", "jinja2")]
    texts = {m[2] for m in extract_from_dir(str(PACKAGE), methods, keywords=KEYWORDS)}
    with open(CATALOGUE / "messages.po", "rb") as f:
        po = {m.id: m.string for m in read_po(f) if m.id}
    with open(CATALOGUE / "messages.mo", "rb") as f:
        mo = {m.id: m.string for m in read_mo(f) if m.id}
    assert texts and texts - {k for k, v in po.items() if v} == set(), "not translated in messages.po"
    assert set(po) - texts == set(), "no longer used"
    assert mo == po, "messages.mo is out of date, see README"


def test_every_default_rule_has_a_key_and_both_languages(app):
    from whattopack.domain.validation import validate_rules
    rules = default_rules()
    with app.test_request_context():
        validate_rules(rules)
    for named in [*rules["items"], *({"key": k, "name": v} for k, v in rules["categories"].items())]:
        assert named["key"] and set(named["name"]) == set(LANGUAGES), named
    assert {r["category"] for r in rules["items"]} <= set(rules["categories"])
