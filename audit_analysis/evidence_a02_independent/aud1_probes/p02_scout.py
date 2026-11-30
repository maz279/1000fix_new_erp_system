U = env["res.users"].sudo()
def info(login):
    u = U.search([("login", "=", login)])
    ous = u.assigned_operating_unit_ids.mapped("name") if "assigned_operating_unit_ids" in u._fields else []
    return "%s emp=%s ous=%d %s" % (login, u.employee_id.name, len(ous), ous[:3])
for l in ["jahidul.alam@1000fix.com", "mainul.hasan@1000fix.com", "tanjin.rabby@1000fix.com", "ashish.kumar@1000fix.com", "fahad.ratul@1000fix.com"]:
    print("USER", info(l))
br = env["fix.branch"].sudo().search([("name", "ilike", "Shewrapara")], limit=1) or env["fix.branch"].sudo().search([], limit=1)
print("BRANCH", br.id, br.name, br.operating_unit_id.name, br.company_id.name)
g_agent = env.ref("cd_front_desk.group_fd_queue_agent")
ou = br.operating_unit_id
agents = U.search([("share", "=", False)]).filtered(lambda u: g_agent in u.all_group_ids and ou in u.assigned_operating_unit_ids)
print("agents at branch OU", [a.login for a in agents][:5])
# users in that OU by groups
inou = U.search([("share", "=", False)]).filtered(lambda u: ou in u.assigned_operating_unit_ids)
print("users in OU", len(inou))
for u in inou[:15]:
    print("  ", u.login, "| so_qc", u.has_group("cd_service_order.group_so_qc_inspector"), "ws_user", u.has_group("cd_workshop.group_fix_workshop_user"),
          "fd_agent", u.has_group("cd_front_desk.group_fd_queue_agent"), "bm", u.has_group("cd_entity_config.group_dofa_tier_2"), "emp", bool(u.employee_id))
# acl: can a so_qc inspector / ws user create fix.service.order
for model in ["fix.service.order", "fix.estimate", "fix.estimate.line", "fix.workshop.job", "fix.qc.checklist", "fix.workshop.part.line"]:
    acc = env["ir.model.access"].sudo().search([("model_id.model", "=", model)])
    print("ACL", model, [(a.group_id.full_name if a.group_id else "ALL", "".join(c for c, f in (("r", a.perm_read), ("w", a.perm_write), ("c", a.perm_create), ("u", a.perm_unlink)) if f)) for a in acc])
for model in ["fix.service.order", "fix.workshop.job", "fix.estimate"]:
    rules = env["ir.rule"].sudo().search([("model_id.model", "=", model)])
    print("RULES", model, [(r.name, r.domain_force, [g.name for g in r.groups]) for r in rules])
loc = env["fix.stock.location"].sudo().search([("name", "ilike", "Non-Warranty")]) if "fix.stock.location" in env else None
print("LOC", [(l.id, l.display_name, l.operating_unit_id.name if "operating_unit_id" in l._fields else None) for l in (loc or [])])
OH = env["fix.stock.onhand"].sudo()
oh = OH.search([("qty", ">", 1), ("unit_cost", ">", 100), ("location_id", "in", loc.ids if loc else [])], limit=5)
for o in oh:
    print("ONHAND", o.id, o.part_id.part_number, o.part_id.product_id.id if "product_id" in o.part_id._fields else None, o.qty, o.unit_cost, o.location_id.display_name, getattr(o, "ownership_class", None))
Eq = env["fix.equipment"] if "fix.equipment" in env else None
print("equipment model", Eq is not None)
for m in ["fix.equipment", "fix.tool.register", "fix.test.equipment", "fix.equipment.register"]:
    if m in env:
        print("EQ", m, env[m].sudo().search_count([]))
print("cert", env["fix.certification"].sudo().search_count([]) if "fix.certification" in env else None)
print("price floors", [(f.display_name, getattr(f, "floor_price", None), getattr(f, "state", None)) for f in env["fix.price.floor"].sudo().search([])])
wc = env["fix.working.calendar"].sudo().search([]) if "fix.working.calendar" in env else []
print("working calendars", [(c.id, c.name, c.timezone, len(c.line_ids), len(c.holiday_ids)) for c in wc])
print("branch calendar field", [f for f in br._fields if "calendar" in f])
env.cr.rollback()
