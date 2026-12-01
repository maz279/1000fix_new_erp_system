"""A02 lead gaps (1 Dec 2026): the M04-N10 print CONTROLLER.

S1 tested the order's _fd_print_document / action_print_* methods; the lead's
/p03/doc/print_url branch for fix.service.order variants invoice, invoice_80
and money_receipt (controllers/p03_commercial_docs.py) was never exercised.
Here the real handler answers the order's cashier: the error text when
nothing is printable yet, then the M20 money receipt and the A4 / 80 mm tax
invoice; the order's other documents (job card) still resolve as before.
``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (fixtures are imported and used as parameters)
from types import SimpleNamespace
from unittest import mock

import pytest
from odoo.addons.cd_field_service.tests.test_a02r2_field import w  # noqa: F401
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_front_desk_finance.tests.test_a02_order_money_reaches_books import (  # noqa: F401
    books,
)
from odoo.addons.cd_front_desk_finance.tests.test_counter_sale_posting import fin  # noqa: F401
from odoo.addons.cd_p03_portal.controllers import p03_commercial_docs as docs_api

pytestmark = [pytest.mark.financial]


def _print(env, order, variant):
    with mock.patch.object(docs_api, "request", SimpleNamespace(env=env)):
        return docs_api.P03CommercialDocs().doc_print_url(
            model="fix.service.order", record_id=order.id, variant=variant
        )


def test_n10_the_print_controller_serves_the_orders_billing_documents(books):
    m = books
    m.shift(as_user=m.so_cashier)
    order = m.job(1000.0)
    cashier = m.env(user=m.so_cashier)
    # nothing paid, nothing invoiced: an empty URL with the reason, not a 500
    out = _print(cashier, order, "money_receipt")
    assert out["url"] == "" and "nothing was paid" in out["error"]
    out = _print(cashier, order, "invoice")
    assert out["url"] == "" and "no issued tax invoice" in out["error"]
    order.with_user(m.so_cashier).action_mark_settled(
        amount_bdt=1150.0, reference="CTR-A02G", source="counter", tender="cash"
    )
    out = _print(cashier, order, "money_receipt")
    assert out["url"] == "/report/pdf/cd_doc_suite.report_money_receipt/%s" % (
        order.settlement_receipt_id.id
    )
    invoice = m.deliver(order)
    assert _print(cashier, order, "invoice")["url"] == (
        "/report/pdf/cd_doc_suite.report_invoice/%s" % invoice.id
    )
    assert _print(cashier, order, "invoice_80")["url"] == (
        "/report/pdf/cd_doc_suite.report_invoice_receipt/%s" % invoice.id
    )
    # the order's own documents still resolve through the old branch
    card = _print(cashier, order, None)["url"]
    assert card.startswith("/report/pdf/") and card.endswith("/%s" % order.id)
    # an order that does not exist prints nothing
    missing = order.browse(order.id + 10_000_000)
    assert _print(cashier, missing, "invoice")["url"] == ""
