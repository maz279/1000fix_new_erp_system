# ERP readiness fix wave (30 Nov 2026), stream svc - D6 (M01 -> M02).
#
# The order screen offered Create Field Order to the front desk (R-08), which
# could not even read field orders: the press failed with an AccessError. The
# hand-off now creates the DRAFT (to schedule) field order for the dispatcher,
# and grants the front desk no dispatcher power. `odoo_env` rolls back.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_field_service.tests.test_a02_p0_m02 import w  # noqa: F401
from odoo.exceptions import AccessError, UserError

FRONT_DESK = "cd_front_desk.group_fd_queue_agent"


def _front_desk(w):
    user = (
        w.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC front desk",
                "login": "erprdy.svc.fd.field@svc.test",
                "group_ids": [(6, 0, [w.env.ref("base.group_user").id, w.env.ref(FRONT_DESK).id])],
                "company_id": w.co.id,
                "company_ids": [(6, 0, [w.co.id])],
                "operating_unit_ids": [(6, 0, w.ou.ids)],
                "default_operating_unit_id": w.ou.id,
            }
        )
    )
    return user


def test_d6_front_desk_hands_an_onsite_order_to_dispatch(w):
    fd = _front_desk(w)
    so = w.so()
    so.action_intake()
    created = so.with_user(fd).action_create_field_order()
    fo = w.env["fix.field.order"].browse(created.ids)
    assert len(fo) == 1 and fo.order_id == so
    assert fo.state == "draft" and not fo.technician_id and not fo.scheduled_start
    assert fo.create_uid == fd
    with pytest.raises(UserError, match="already has a live field order"):
        so.with_user(fd).action_create_field_order()


def test_d6_the_front_desk_gets_no_dispatcher_power(w):
    fd = _front_desk(w)
    so = w.so()
    so.action_intake()
    fo = w.env["fix.field.order"].browse(so.with_user(fd).action_create_field_order().ids)
    with pytest.raises(AccessError), w.env.cr.savepoint():
        w.env["fix.field.order"].with_user(fd).create(
            {"order_id": so.id, "zone_id": w.zone.id, "operating_unit_id": w.ou.id}
        )
    with pytest.raises((AccessError, UserError)), w.env.cr.savepoint():
        fo.with_user(fd).action_dispatch(technician_id=w.ea.id)


def test_d6_no_hand_off_role_no_field_order(w):
    plain = (
        w.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC plain",
                "login": "erprdy.svc.plain.field@svc.test",
                "group_ids": [(6, 0, [w.env.ref("base.group_user").id])],
            }
        )
    )
    so = w.so()
    so.action_intake()
    with pytest.raises(UserError, match="front desk, service supervisor or field service role"):
        so.with_user(plain).action_create_field_order()
