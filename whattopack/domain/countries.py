"""Which countries take the same plugs, to know when a plug adapter is useful."""
from __future__ import annotations

from typing import Optional

# ISO country codes by the plug that fits their sockets. Countries that are not
# listed count as different: taking an adapter for nothing beats needing one.
_PLUG_GROUPS = {
    # C, E and F: most of Europe and a number of other countries
    "EF": """AD AL AM AT AX AZ BA BE BG BY CI CM CV CZ DE DK DZ EE EG ES FI FO FR GE GF GL GP GR HR HU ID IR IS
             KR KZ LT LU LV MA MC MD ME MK MQ NC NL NO PF PL PT RE RO RS RU RW SE SI SJ SK SN TN TR UA UZ XK YT""",
    "G": "AE BH BN CY FK GB GG GI HK IE IM JE KE KW MT MY OM QA SG UG",
    "AB": "BS CA CO CR DO EC GT GU HN HT JM JP MX NI PA PR SV TW US VE VI",
    "I": "AR AU FJ NZ PG WS",
    "J": "CH LI",
    "L": "IT SM VA",
}
_GROUP_OF = {code: group for group, codes in _PLUG_GROUPS.items() for code in codes.split()}


def is_abroad(country: Optional[str], home: str) -> Optional[bool]:
    """None when the destination country is unknown."""
    return country != home if country else None


def has_other_plugs(country: Optional[str], home: str) -> Optional[bool]:
    if not country:
        return None
    if country == home:
        return False
    group = _GROUP_OF.get(home)
    return group is None or _GROUP_OF.get(country) != group
