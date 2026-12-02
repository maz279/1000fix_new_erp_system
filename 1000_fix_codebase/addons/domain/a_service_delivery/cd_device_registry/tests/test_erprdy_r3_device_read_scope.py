# ERP readiness round-3 journeys (2 Dec 2026), SVC3-2 (P2, owner decision 2).
#
# Read scope is role-based: base.group_user still read every customer's
# device, its history, warranty, components and identifiers (IMEI / serial)
# and the MSP alerts and monitored estate. Those reads now belong to the
# roles that work devices - the device registry and service-order
# workspaces, the cashier, QC and supervisors of an order, the workshop,
# field service, warranty claims, logistics, the contact centre and CX,
# finance, MSP - and a plain employee reads none of them.
import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

DEVICE_MODELS = (
    "fix.device",
    "fix.warranty",
    "fix.device.history",
    "fix.device.component",
    "fix.device.identifier",
)
MSP_MODELS = ("fix.msp.alert", "fix.monitored.asset")

DEVICE_ROLES = (
    "cd_rbac_ext.group_ws_front_desk",
    "cd_rbac_ext.group_ws_service_orders",
    "cd_device_registry.group_device_registry_user",
    "cd_device_registry.group_warranty_officer",
    "cd_service_order.group_so_cashier",
    "cd_service_order.group_so_qc_inspector",
    "cd_service_order.group_so_supervisor",
    "cd_front_desk.group_fd_cashier",
    "cd_workshop.group_fix_workshop_user",
    "cd_field_service.group_fix_field_service_user",
    "cd_warranty_claims.group_warranty_claims_clerk",
    "cd_msp_contract.group_msp_engineer",
    "cd_contact_centre.group_cc_agent",
    "cd_cx_feedback.group_cx_officer",
    "cd_consignment.group_fix_logistics_rider",
    "account.group_account_user",
    "account.group_account_manager",
)
MSP_ROLES = (
    "cd_msp_contract.group_msp_engineer",
    "cd_msp_contract.group_msp_change_manager",
    "cd_msp_contract.group_msp_credit_approver",
)


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 device reader %d" % n,
                "login": "r3.device.reader.%d@device.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_a_plain_employee_reads_no_device_or_msp_estate(odoo_env):
    plain = _user(odoo_env)
    for model in DEVICE_MODELS + MSP_MODELS:
        with pytest.raises(AccessError):
            odoo_env[model].with_user(plain).check_access("read")


@pytest.mark.parametrize("role", DEVICE_ROLES)
def test_the_roles_that_work_devices_still_read_them(odoo_env, role):
    user = _user(odoo_env, role)
    for model in DEVICE_MODELS:
        odoo_env[model].with_user(user).check_access("read")


@pytest.mark.parametrize("role", MSP_ROLES)
def test_the_msp_roles_read_the_monitored_estate(odoo_env, role):
    user = _user(odoo_env, role)
    for model in MSP_MODELS:
        odoo_env[model].with_user(user).check_access("read")
