# AUD2 probe 5: who can act per branch on fix_real_a02aud (read-only).
env = env(user=env.ref("base.user_admin").id, su=True)
def holders(*xids):
    us = env["res.users"]
    for x in xids:
        g = env.ref(x, raise_if_not_found=False)
        if g:
            us |= g.all_user_ids
    return us.filtered(lambda u: u.active and not u.share and u.id != 2)
acceptors = holders("cd_front_desk.group_fd_cashier", "cd_service_order.group_so_cashier", "cd_front_desk.group_fd_branch_manager")
riders = holders("cd_consignment.group_fix_logistics_rider")
hubs = holders("cd_consignment.group_fix_logistics_hub")
techs = holders("cd_field_service.group_fix_field_service_user")
branches = env["fix.branch"].search([("operating_unit_id", "!=", False)])
no_acc = no_rider = no_tech = 0
tech_any = 0
for b in branches:
    ou = b.operating_unit_id
    a = acceptors.filtered(lambda u: ou in u.operating_unit_ids)
    r = riders.filtered(lambda u: ou in u.operating_unit_ids)
    t = techs.filtered(lambda u: ou in u.operating_unit_ids)
    no_acc += not a
    no_rider += not r
    no_tech += not t
print("branches with an OU:", len(branches))
print("branches with NO field-cash acceptor (cashier/branch manager holding the OU, admin excluded):", no_acc)
print("branches with NO rider able to work their legs (OU rule):", no_rider, "| riders:", riders.mapped("login"), [u.operating_unit_ids.mapped("name") for u in riders])
print("hub operators:", hubs.mapped("login"), [len(u.operating_unit_ids) for u in hubs])
print("branches with NO field technician holding the OU:", no_tech)
emps = env["hr.employee"].search([("user_id", "in", techs.ids)])
print("field technicians with work contact:", len(emps.filtered("work_contact_id")), "/", len(emps))
print("technician employees by OU (top):", sorted(((len(emps.filtered(lambda e, o=o: e.operating_unit_id == o)), o.name) for o in emps.mapped("operating_unit_id")), reverse=True)[:5])
env.cr.rollback()
