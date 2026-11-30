# ERP readiness fix wave (30 Nov 2026), stream scm, M37.
# - The category_tree pack counts by category and type in one grouped query
#   (it walked every item for every category: 54 s on the real estate) and
#   still counts exactly what the item list holds.
# - A standard repair time baseline is approved from a publisher's M63 inbox
#   (owner decision 4); covered in test_m37_capture_live.py.
import uuid

from odoo.addons.cd_p03_portal.controllers.a04 import m37

TAG = "ERPC-%s" % uuid.uuid4().hex[:6]


def test_category_tree_counts_items_per_category_and_type(odoo_env):
    env = odoo_env
    cat = env["product.category"].create({"name": TAG})
    empty = env["product.category"].create({"name": TAG + " empty"})
    Item = env["fix.catalogue.item"]
    for n, item_type in enumerate(("service", "service", "part", "accessory")):
        tmpl = env["product.template"].create({"name": "%s %d" % (TAG, n)})
        Item.create({"product_tmpl_id": tmpl.id, "item_type": item_type, "category_id": cat.id})
    pack = m37.category_tree(env)
    rows = {r["category"]: r for r in pack["rows"]}
    mine = rows[cat.complete_name]
    assert (mine["items"], mine["services"], mine["parts"]) == (4, 2, 1)
    assert rows[empty.complete_name]["items"] == 0
    # the totals still add up to the catalogue itself
    assert pack["totals"]["items"] == sum(r["items"] for r in pack["rows"])
    scoped_items = m37._items(env)
    assert pack["totals"]["items"] == len(scoped_items.filtered("category_id"))
