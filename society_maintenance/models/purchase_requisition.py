from odoo import fields, models


class MaterialPurchaseRequisitionExt(models.Model):
    _inherit = 'material.purchase.requisition'

    maintenance_request_id = fields.Many2one('maintenance.request')
