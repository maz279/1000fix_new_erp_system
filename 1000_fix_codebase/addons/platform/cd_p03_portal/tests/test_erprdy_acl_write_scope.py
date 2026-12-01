# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - the P03 write path.
#
# The supply-chain journey (round 2) signed in as a plain base.group_user
# employee and POSTed /p03/model/write on ANOTHER requester's approved
# requisition: cost_centre was written, and writing estimate_amount / qty reset
# that approved requisition to draft - while /p03/model/form refused even to
# show the record. The write, action and attachment endpoints now act only on
# records the caller's list and form would show (the same read scope), and the
# ORM refuses the change too: a requester changes only their own drafts.
import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_attachments as attachments
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api
from odoo.exceptions import AccessError, UserError

_SEQ = itertools.count(1)
MODEL = "fix.requisition"


class FakeRequest:
    def __init__(self, env):
        self.env = env


def _user(env, label, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ACL W %s %d" % (label, n),
                "login": "acl.w.%s.%d@scope.test" % (label.lower(), n),
                "group_ids": [(6, 0, groups)],
            }
        )
    )
    unit = env["operating.unit"].sudo().search([], limit=1)
    if unit and "operating_unit_ids" in user._fields:
        user.sudo().write(
            {"operating_unit_ids": [(4, unit.id)], "default_operating_unit_id": unit.id}
        )
    return user


@pytest.fixture
def call():
    patchers = []

    def _call(env, route, **kw):
        p = mock.patch.object(api, "request", FakeRequest(env))
        p.start()
        patchers.append(p)
        fn = getattr(api.P03GenericApiController, route)
        fn = getattr(fn, "original_endpoint", None) or fn
        return fn(api.P03GenericApiController(), **kw)

    yield _call
    for p in patchers:
        p.stop()


@pytest.fixture
def w(odoo_env):
    env = odoo_env

    class W:
        pass

    x = W()
    x.env = env
    x.plain = _user(env, "Plain")
    x.owner = _user(env, "Owner")
    x.buyer = _user(env, "Buyer", "cd_requisition.group_fix_procurement_buyer")
    unit = env["operating.unit"].search([], limit=1)
    assert unit, "the test database has an operating unit"
    emp = env["hr.employee"].create({"name": "ACL W Requester", "user_id": x.owner.id})
    x.req = (
        env[MODEL]
        .with_user(x.owner)
        .create(
            {
                "operating_unit_id": unit.id,
                "requested_by": emp.id,
                "description": "ACL W requisition",
                "justification": "write-scope probe",
                "estimate_amount": 1000.0,
                "qty": 1,
                "cost_centre": "CC-ACL-OWN",
            }
        )
    )
    return x


def _as(x, user):
    return x.env(user=user.id)


def test_plain_user_cannot_write_another_requesters_requisition(w, call):
    res = call(
        _as(w, w.plain),
        "model_write",
        model=MODEL,
        record_id=w.req.id,
        values={"cost_centre": "CC-HIJACK"},
    )
    assert res.get("error") == "This record is not available to you.", res
    assert w.req.cost_centre == "CC-ACL-OWN"
    # ...and not through JSON-RPC on the ORM either (own-draft rule)
    with pytest.raises(AccessError):
        w.req.with_user(w.plain).write({"cost_centre": "CC-HIJACK"})


def test_plain_user_cannot_run_an_action_on_it(w, call):
    res = call(_as(w, w.plain), "model_action", model=MODEL, ids=[w.req.id], method="action_cancel")
    assert res == {"success": False, "error": "This record is not available to you."}
    assert w.req.state == "draft"


def test_plain_user_cannot_list_or_add_its_documents(w):
    # refused on access (record rules) or on the read scope, never served
    with pytest.raises((UserError, AccessError)):
        attachments.list_attachments(_as(w, w.plain), MODEL, w.req.id)
    with pytest.raises((UserError, AccessError)):
        attachments.upload_attachment(_as(w, w.plain), MODEL, w.req.id, "x.pdf", "JVBERi0xLjQK")
    # the owner lists the documents of their own requisition
    assert "rows" in attachments.list_attachments(_as(w, w.owner), MODEL, w.req.id)


def test_owner_edits_own_draft_and_buyer_works_every_requisition(w, call):
    res = call(
        _as(w, w.owner),
        "model_write",
        model=MODEL,
        record_id=w.req.id,
        values={"cost_centre": "CC-OWN-2"},
    )
    assert res.get("id") == w.req.id, res
    assert w.req.cost_centre == "CC-OWN-2"
    res = call(
        _as(w, w.buyer),
        "model_write",
        model=MODEL,
        record_id=w.req.id,
        values={"cost_centre": "CC-BUYER"},
    )
    assert res.get("id") == w.req.id, res
    assert w.req.cost_centre == "CC-BUYER"


def test_owner_cannot_change_a_requisition_once_it_left_draft(w):
    w.req.sudo().write({"state": "approved"})
    with pytest.raises(AccessError):
        w.req.with_user(w.owner).write({"cost_centre": "CC-AFTER"})
    w.req.with_user(w.buyer).write({"cost_centre": "CC-BUYER-AFTER"})
    assert w.req.cost_centre == "CC-BUYER-AFTER"
