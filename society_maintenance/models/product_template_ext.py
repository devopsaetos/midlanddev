from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    is_maintenance_product = fields.Boolean(
        string='Maintenance / Utility Product',
        default=False,
        help='If enabled, this service product appears in Maintenance billing and charge types.',
    )
