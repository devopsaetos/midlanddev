from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Fill the Cost Category of existing products that have none: the Product
    Category's Construction Cost Type, else goods = Material / services = Labour
    (the same default new products now get)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    products = env['product.template'].with_context(active_test=False).search(
        [('construction_category', '=', False)])
    for product in products:
        product.construction_category = product.categ_id.construction_cost_type or (
            'labour' if product.type == 'service' else 'material')
