"""ERP readiness round 6 (SCM4-1, role holder): an inter-OU stock transfer
was impossible for single-OU holders.

Commit 7377b9105 (an isolation-rule regeneration) dropped the generated
SENDER-OU rule of fix.stock.transfer, because the hand-written receiving-OU
rule names operating units and the generator then treats the model as
hand-ruled. Only the receiving rule remained: the real Head Office
storekeeper could not create or dispatch a transfer to OU4, and the sending
unit's inventory controller could not open it from the inbox.

The sender rule is back, in a hand-written file the generator does not
own. Proved with single-OU storekeepers on OU1 and OU4 and single-OU
inventory controllers, and a fitness check that the generator never
re-owns (or drops) the rule.
"""

import importlib.util
import itertools
import sys
from pathlib import Path

import pytest
from odoo.exceptions import AccessError

from .conftest import IC, SK

_SEQ = itertools.count(1)


def _unit_user(inv, login, unit, *groups):
    env = inv.env
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 %s %s" % (login, inv.tag),
                "login": "r6inv.%s.%s.%d@r6.test" % (login, inv.tag.lower(), next(_SEQ)),
                "group_ids": [(6, 0, ids)],
                "assigned_operating_unit_ids": [(6, 0, unit.ids)],
                "default_operating_unit_id": unit.id,
            }
        )
    )


@pytest.fixture
def w(inv):
    env = inv.env
    inv.ou4 = env["operating.unit"].create(
        {
            "name": "R6 OU4 " + inv.tag,
            "code": "R64" + inv.tag[:4],
            "partner_id": env.company.partner_id.id,
            "company_id": env.company.id,
        }
    )
    inv.ou7 = env["operating.unit"].create(
        {
            "name": "R6 OU7 " + inv.tag,
            "code": "R67" + inv.tag[:4],
            "partner_id": env.company.partner_id.id,
            "company_id": env.company.id,
        }
    )
    inv.far = env["fix.stock.location"].create(
        {
            "name": "R6 OU4 store",
            "code": "R6F-" + inv.tag,
            "location_type": "branch",
            "operating_unit_id": inv.ou4.id,
        }
    )
    inv.sender = _unit_user(inv, "sk1", inv.ou, SK)
    inv.receiver = _unit_user(inv, "sk4", inv.ou4, SK)
    inv.ctl1 = _unit_user(inv, "ic1", inv.ou, IC)
    inv.ctl4 = _unit_user(inv, "ic4", inv.ou4, IC)
    inv.outsider = _unit_user(inv, "sk7", inv.ou7, SK)
    return inv


def _transfer(w):
    return (
        w.env["fix.stock.transfer"]
        .with_user(w.sender)
        .create(
            {
                "from_location_id": w.central.id,
                "to_location_id": w.far.id,
                "operating_unit_id": w.ou.id,
                "line_ids": [(0, 0, {"part_id": w.part.id, "qty": 2.0})],
            }
        )
    )


def test_single_ou_storekeepers_send_and_receive_an_inter_ou_transfer(w):
    transfer = _transfer(w)  # the OU1 storekeeper creates it
    transfer.with_user(w.sender).action_submit()
    if transfer.state == "submitted":
        approver = transfer.approval_request_id.task_ids.mapped("assigned_user_id")
        decider = w.ctl1 if w.ctl1 in approver else w.ctl4
        assert decider in approver, approver.mapped("name")
        w.approve_in_inbox(transfer, decider)
    assert transfer.state == "approved"
    transfer.with_user(w.sender).action_dispatch()  # the sender dispatches
    transfer.with_user(w.receiver).action_receive()  # the OU4 storekeeper receives
    assert transfer.state == "received"
    assert w.qty(w.part, w.far) == 2.0


def test_the_controller_of_either_unit_opens_it_and_an_outsider_does_not(w):
    transfer = _transfer(w)
    for user in (w.sender, w.receiver, w.ctl1, w.ctl4):
        assert transfer.with_user(user).read(["state"])[0]["state"] == "draft"
        found = w.env["fix.stock.transfer"].with_user(user).search([("id", "=", transfer.id)])
        assert found == transfer
    with pytest.raises(AccessError):
        transfer.with_user(w.outsider).read(["state"])
    assert not w.env["fix.stock.transfer"].with_user(w.outsider).search([("id", "=", transfer.id)])


def test_the_isolation_generator_never_owns_or_drops_the_sender_rule(w):
    """Fitness: the sender rule is installed, lives outside the generated
    file, and the generator plans no operating-unit rule of its own for
    fix.stock.transfer (it skips a model whose hand-written rules name
    operating units)."""
    rule = w.env.ref("cd_inventory.rule_fix_stock_transfer_sending_operating_unit")
    assert "operating_unit_id" in rule.domain_force and rule.perm_read
    root = Path(__file__).resolve().parents[5]
    generated = (
        root / "addons/domain/e_supply_chain/cd_inventory/security/fix_isolation_rules.xml"
    ).read_text(encoding="utf-8")
    assert "rule_fix_stock_transfer_sending_operating_unit" not in generated
    spec = importlib.util.spec_from_file_location(
        "r6_gen_iso", root / "tooling/generators/generate-isolation-rules.py"
    )
    gen = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = gen  # dataclasses resolve their module
    try:
        spec.loader.exec_module(gen)
        plans = gen.plan(root / "addons", set())
    finally:
        sys.modules.pop(spec.name, None)
    planned = {m.name: m for m in plans["cd_inventory"].models}
    transfer = planned.get("fix.stock.transfer")
    assert transfer is None or not transfer.ou_field
