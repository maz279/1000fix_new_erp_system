# A02 independent audit (30 Nov 2026), X-N1 / X-N2: one way for every A02
# report pack and KPI to read its rows. Modelled on controllers/a04/_scope.py.
#
# The packs read with sudo() so that a manager sees the whole register, not
# only the rows their record rules expose. That is only safe when the read is
# limited to the companies the caller is allowed into, and it is only correct
# when it honours the period the screen asked for, on the pack's BUSINESS date
# and on Asia/Dhaka day boundaries. Before this file each A02 controller had
# its own period helper (three of them on the reader's time zone, one on UTC
# "23:59:59"), about 18 history packs ignored the period and several read a
# capped subset (limit=300/500/1000). Use scoped() / scope_domain() instead of
# env[model].sudo().search([...]).
import datetime

import pytz
from odoo import fields

DHAKA = pytz.timezone("Asia/Dhaka")


def _as_date(value):
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return fields.Date.to_date(str(value)[:10])
    except (TypeError, ValueError):
        return None


def dhaka_today():
    """Today's business day in Bangladesh (never the server's or reader's)."""
    return datetime.datetime.now(pytz.utc).astimezone(DHAKA).date()


def dhaka_day_start_utc(day):
    """00:00 Asia/Dhaka of `day`, as a naive UTC datetime (Odoo storage)."""
    day = _as_date(day)
    local = DHAKA.localize(datetime.datetime.combine(day, datetime.time.min))
    return local.astimezone(pytz.utc).replace(tzinfo=None)


def dhaka_day(stamp):
    """The Asia/Dhaka calendar day of a naive-UTC datetime (a date as is)."""
    if not stamp:
        return None
    if not isinstance(stamp, datetime.datetime):
        return _as_date(stamp)
    return pytz.utc.localize(stamp).astimezone(DHAKA).date()


def day_window_utc(day=None):
    """(start, end) of one Dhaka business day as naive-UTC datetimes; end is
    exclusive. ``day`` defaults to today in Dhaka."""
    day = _as_date(day) or dhaka_today()
    return dhaka_day_start_utc(day), dhaka_day_start_utc(day + datetime.timedelta(days=1))


def period_bounds(date_from=None, date_to=None):
    """(start, end) naive-UTC datetimes of the Dhaka days date_from..date_to;
    end is EXCLUSIVE (00:00 Dhaka of the day after date_to). Either may be None."""
    start, end = _as_date(date_from), _as_date(date_to)
    return (
        dhaka_day_start_utc(start) if start else None,
        dhaka_day_start_utc(end + datetime.timedelta(days=1)) if end else None,
    )


def period_domain(Model, date_field, date_from=None, date_to=None):
    """Domain for `date_from <= date_field <= date_to` (inclusive business days).

    - a Datetime field is compared on Asia/Dhaka day boundaries;
    - a Date field directly;
    - a Char field holding a 'YYYY-MM' service month (an MSP period label) by
      the months of the two bounds.
    Either bound may be empty. An unknown field adds nothing."""
    if not date_field or date_field not in Model._fields:
        return []
    start, end = _as_date(date_from), _as_date(date_to)
    field = Model._fields[date_field]
    dom = []
    if field.type == "datetime":
        lo, hi = period_bounds(start, end)
        if lo:
            dom.append((date_field, ">=", lo))
        if hi:
            dom.append((date_field, "<", hi))
    elif field.type == "char":
        if start:
            dom.append((date_field, ">=", start.strftime("%Y-%m")))
        if end:
            dom.append((date_field, "<=", end.strftime("%Y-%m")))
    else:
        if start:
            dom.append((date_field, ">=", start))
        if end:
            dom.append((date_field, "<=", end))
    return dom


def company_domain(env, Model, company_field="company_id"):
    """Rows of the caller's allowed companies (plus shared rows with no company)."""
    if company_field not in Model._fields:
        return []
    return ["|", (company_field, "=", False), (company_field, "in", env.companies.ids)]


def scope_domain(
    env,
    model,
    domain=None,
    date_field=None,
    date_from=None,
    date_to=None,
    company_field="company_id",
):
    """The scoped domain itself, for a grouped read (_read_group)."""
    Model = env[model]
    dom = list(domain or [])
    dom += company_domain(env, Model, company_field)
    dom += period_domain(Model, date_field, date_from, date_to)
    return dom


def scoped(
    env,
    model,
    domain=None,
    date_field=None,
    date_from=None,
    date_to=None,
    company_field="company_id",
    order=None,
    limit=None,
):
    """sudo() search limited to the caller's companies and the report period.
    A report pack passes no limit: the period decides the population."""
    dom = scope_domain(env, model, domain, date_field, date_from, date_to, company_field)
    return env[model].sudo().search(dom, order=order, limit=limit)


def scoped_count(
    env,
    model,
    domain=None,
    date_field=None,
    date_from=None,
    date_to=None,
    company_field="company_id",
):
    dom = scope_domain(env, model, domain, date_field, date_from, date_to, company_field)
    return env[model].sudo().search_count(dom)


def period_note(date_from=None, date_to=None, basis=None):
    """The period line every history pack prints (Dhaka business days)."""
    if date_from or date_to:
        text = "Period: %s to %s (Bangladesh business days)" % (
            date_from or "start",
            date_to or "today",
        )
        return "%s, by %s." % (text, basis) if basis else text + "."
    return "All periods."
