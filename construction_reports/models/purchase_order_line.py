from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    # stored so the PO Register can filter on it (a field-vs-field comparison
    # can't be expressed in a search domain)
    is_pending_delivery = fields.Boolean(
        string='Pending Delivery', compute='_compute_is_pending_delivery', store=True,
    )

    @api.depends('product_qty', 'qty_received', 'order_id.state', 'display_type')
    def _compute_is_pending_delivery(self):
        for line in self:
            line.is_pending_delivery = (
                not line.display_type
                and line.order_id.state == 'purchase'
                and line.qty_received < line.product_qty
            )
