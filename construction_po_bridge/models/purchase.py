from odoo import api, fields, models
class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    is_cost_sheet = fields.Boolean(string='Is Cost Sheet', default=False)

    @api.onchange('project_id')
    def _onchange_project_id(self):
        self.task_id = False
        return {'domain': {'task_id': [('project_id', '=', self.project_id.id)]}}

    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        invoice_vals['project_id'] = self.project_id.id or False
        invoice_vals['task_id'] = self.task_id.id or False
        invoice_vals['task_subcontract_id'] = self.task_subcontract_id.id or False
        invoice_vals['is_cost_sheet'] = self.is_cost_sheet
        return invoice_vals


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    task_cost_sheet_id = fields.Many2one(
        'task.cost.sheet',
        string='Cost Sheet',
        store=True,
        domain="[('project_id', '=?', parent.project_id), ('task_id', '=', parent.task_id)]",
    )

    def _prepare_account_move_line(self, move=False):
        res = super()._prepare_account_move_line(move)
        res['task_cost_sheet_id'] = self.task_cost_sheet_id.id or False
        # Link the bill line to the Material line it buys, so the bill's
        # Bill Reference shows on that Cost Sheet line.
        material_line = self.task_cost_sheet_id.material_task_cost_line_ids.filtered(
            lambda l: l.product_id == self.product_id)[:1]
        if material_line:
            res['task_cost_line_id'] = material_line.id
        return res
