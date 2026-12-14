from odoo import api, fields, models

COST_TYPES = [
    ('material', 'Material'),
    ('labour', 'Labour'),
    ('overhead', 'Overhead'),
]


class ProductCategory(models.Model):
    _inherit = 'product.category'

    # Which Cost Category products of this category are booked in
    construction_cost_type = fields.Selection(
        COST_TYPES, string='Construction Cost Type',
        help='Cost Sheet category (Material / Labour / Overhead) that products of this category '
             'are booked in.')
    # optional: budget lines of this category use this product instead of the company default
    construction_product_id = fields.Many2one(
        'product.product', string='Default Budget Product',
        domain="[('categ_id', '=', id)]",
        help='Product used for budget lines of this category on the Cost Sheet, Purchase Orders '
             'and Vendor Bills. Empty = the company\'s Budget Product of the cost type.')


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Budget lines are entered by Description + Rate only; these products carry them on the
    # Cost Sheet, the Purchase Order (material) and the Vendor Bill (labour / overhead).
    construction_budget_material_product_id = fields.Many2one(
        'product.product', string='Budget Material Product', check_company=True)
    construction_budget_labour_product_id = fields.Many2one(
        'product.product', string='Budget Labour Product', check_company=True)
    construction_budget_overhead_product_id = fields.Many2one(
        'product.product', string='Budget Overhead Product', check_company=True)

    def _construction_budget_product(self, cost_type):
        self.ensure_one()
        field = 'construction_budget_%s_product_id' % cost_type
        return self[field] if field in self._fields else self.env['product.product']


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    construction_budget_material_product_id = fields.Many2one(
        related='company_id.construction_budget_material_product_id', readonly=False)
    construction_budget_labour_product_id = fields.Many2one(
        related='company_id.construction_budget_labour_product_id', readonly=False)
    construction_budget_overhead_product_id = fields.Many2one(
        related='company_id.construction_budget_overhead_product_id', readonly=False)


class BudgetLineProductMixin(models.AbstractModel):
    """Budget lines are entered by Description + Rate: the product is set automatically -
    the category's Default Budget Product when the line has a category, else the company's
    Budget Product of the line's cost type (Material / Labour / Overhead)."""
    _name = 'construction.budget.line.mixin'
    _description = 'Budget Line Product'

    def _cc_budget_cost_type(self):
        """Material / Labour / Overhead of this line."""
        return 'material'

    def _cc_budget_company(self):
        return self.env.company

    def _cc_default_product(self):
        self.ensure_one()
        return self.category_id.construction_product_id \
            or self._cc_budget_company()._construction_budget_product(self._cc_budget_cost_type())

    def _cc_product_depends(self):
        return ['category_id'] + (['cost_type'] if 'cost_type' in self._fields else [])

    @api.depends(lambda self: self._cc_product_depends())
    def _compute_product_id(self):
        for line in self:
            default = line._cc_default_product()
            line.product_id = default or line.product_id

    @api.depends('product_id')
    def _compute_uom_id(self):
        for line in self:
            line.uom_id = line.uom_id or line.product_id.uom_id
