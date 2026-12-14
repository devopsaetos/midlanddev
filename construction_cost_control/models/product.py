# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    # No longer used: bill / PO lines take their Cost Category from the product type
    # (see product.product._cc_guess_category). Kept, hidden from the views, so the old
    # values stay in the database.
    construction_category = fields.Selection(
        [
            ('material', 'Material'),
            ('labour', 'Labour'),
            ('overhead', 'Overhead'),
        ], string='Cost Category', tracking=True,
        compute='_compute_construction_category', store=True, readonly=False,
        help='Cost Sheet category (Material / Labour / Overhead) that vendor bill and purchase '
             'lines of this product are booked in. Taken from the Product Category\'s Construction '
             'Cost Type, else from the product type: goods = Material, services = Labour.')

    @api.depends('categ_id.construction_cost_type', 'type')
    def _compute_construction_category(self):
        for product in self:
            if product.categ_id.construction_cost_type:
                product.construction_category = product.categ_id.construction_cost_type
            elif product.construction_category == 'overhead':
                # chosen by hand: the product type does not decide Overhead
                product.construction_category = 'overhead'
            else:
                # default from the product type: goods = Material, services = Labour
                product.construction_category = 'labour' if product.type == 'service' else 'material'


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _cc_guess_category(self, company=None):
        """Cost Category of a bill / PO line of this product, from the product type:
        goods = Material, services = Labour. The company's Overhead Budget Product is the
        one exception (Overhead), so Overhead budget lines on a Cost Sheet still get their
        actuals. The product's own Cost Category field is no longer used."""
        self.ensure_one()
        company = company or self.env.company
        if self and company._construction_budget_product('overhead') == self:
            return 'overhead'
        return 'labour' if self.type == 'service' else 'material'
