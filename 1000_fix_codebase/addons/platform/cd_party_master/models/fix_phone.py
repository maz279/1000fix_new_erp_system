# Bangladesh phone numbers on the party (ERP readiness wave, 30 Nov 2026).
#
# D6: res.partner.phone took anything ("12345", "01211000001", "abc"), while
# the contact point (fix.contact.point) already refused a non-BD mobile. D1/D8:
# the same number stored as "+8801711000001" and "01711000001" was two
# different numbers to the dedup rules and to caller ID.
#
# One reading of a BD number, used by the party write, the entry-time
# duplicate check, the batch dedup job and caller-ID lookup:
#   * a mobile is 01[3-9] + 8 digits; +880 / 880 / 0088 0 prefixes, spaces,
#     dashes and brackets are accepted and normalised to 01XXXXXXXXX;
#   * a fixed line (02-..., 0XX-..., 09XXX IP numbers) is accepted only for an
#     organisation (company / dealer / corporate / government), normalised to
#     its national 0... form; an individual's phone must be a mobile.
import re

_BD_MOBILE = re.compile(r"^01[3-9]\d{8}$")
# National form of a BD fixed / IP line: 0, an area code that is not the
# mobile prefix 01, then the subscriber number; 9 to 11 digits in all.
_BD_FIXED = re.compile(r"^0[2-9]\d{7,9}$")


def phone_digits(value) -> str:
    """The digits of a phone with the BD country code folded into national
    form (+8801711.. / 8801711.. / 008801711.. -> 01711..)."""
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("00880"):
        digits = digits[4:]
    elif digits.startswith("880"):
        digits = digits[2:]
    elif len(digits) == 10 and digits.startswith("1"):
        # typed without the trunk zero: 1711000001
        digits = "0" + digits
    return digits


def normalise_bd_mobile(value):
    """01XXXXXXXXX for a Bangladesh mobile number in any accepted form, else
    None."""
    digits = phone_digits(value)
    return digits if _BD_MOBILE.match(digits) else None


def normalise_bd_phone(value, allow_fixed: bool = False):
    """The stored form of a BD phone, or None when it is not one. A fixed line
    is a phone only when `allow_fixed` (an organisation)."""
    mobile = normalise_bd_mobile(value)
    if mobile:
        return mobile
    if allow_fixed:
        digits = phone_digits(value)
        if _BD_FIXED.match(digits):
            return digits
    return None


def match_key(value) -> str:
    """The key two stored phones are compared on: the national digits.
    Empty for a value with fewer than 6 digits (not evidence of anything)."""
    digits = phone_digits(value)
    return digits if len(digits) >= 6 else ""
