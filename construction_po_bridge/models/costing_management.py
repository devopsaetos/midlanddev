from odoo import _, fields, models
from odoo.exceptions import UserError


class TaskCostSheet(models.Model):
    _inherit = 'task.cost.sheet'

    bill_count = fields.Integer(compute='_compute_bill_ids', string='Bills')

    def _get_bills(self):
        """Non-cancelled vendor bills created from this sheet's Labour/Overhead lines.
        Read as superuser: a bill can belong to a company that isn't selected in the
        user's company switcher, and the sheet must still open (and still know it has
        been billed) instead of raising the account.move multi-company access error."""
        self.ensure_one()
        sheet = self.sudo()
        lines = sheet.bills_line_ids.bill_line_ids | sheet.overhead_task_cost_line_ids.bill_line_ids
        return lines.move_id.filtered(lambda m: m.state != 'cancel')

    def _compute_bill_ids(self):
        for rec in self:
            rec.bill_count = len(rec._get_bills()) if rec.id else 0

    def action_view_bills(self):
        self.ensure_one()
        bills = self._get_bills()
        hidden = bills.filtered(lambda m: m.company_id not in self.env.companies)
        if hidden:
            raise UserError(_(
                'This Cost Sheet has bills in company "%s". Select that company in the '
                'company switcher (top right) to open them.'
            ) % ', '.join(hidden.company_id.mapped('name')))
        bills = bills.with_env(self.env)
        action = {
            'name': _('Vendor Bills'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'domain': [('id', 'in', bills.ids)],
            'view_mode': 'list,form',
        }
        if len(bills) == 1:
            action.update(view_mode='form', res_id=bills.id)
        return action

    def _bill_analytic_distribution(self):
        # bill lines carry the Cost Sheet's (project's) analytic account
        return {str(self.analytic_account_id.id): 100} if self.analytic_account_id else False

    def _cost_lines_to_invoice_commands(self, lines):
        # labour lines are billed by the hour: Labours x Hours / Labour
        return [(0, 0, {
            'product_id': line.product_id.id,
            'name': line.description or line.product_id.name,
            'quantity': line.total_hours,
            'price_unit': line.unit_price,
            'task_cost_sheet_id': self.id,
            'task_cost_line_id': line.id,
            'analytic_distribution': self._bill_analytic_distribution(),
        }) for line in lines if line.product_id]

    def _overhead_lines_to_invoice_commands(self, lines):
        # Overhead lines carry their amount in over_head_value (quantity/unit_price are
        # not reliable there: percentage-generated lines keep unit_price at its default).
        return [(0, 0, {
            'product_id': line.product_id.id,
            'name': line.description or line.product_id.name,
            'quantity': 1.0,
            'price_unit': line.over_head_value,
            'task_cost_sheet_id': self.id,
            'task_cost_overhead_id': line.id,
            'analytic_distribution': self._bill_analytic_distribution(),
        }) for line in lines if line.product_id]

    def action_create_purchase_order(self):
        """Open the PO form prefilled with the Material tab only (goods)."""
        action = super().action_create_purchase_order()
        order_lines = [(0, 0, {
            'product_id': line.product_id.id,
            'name': line.description or line.product_id.name,
            'product_qty': line.quantity,
            'product_uom_id': (line.uom_id or line.product_id.uom_id).id,
            'price_unit': line.unit_price,
            # the given price stops purchase from computing Expected Arrival: set it here
            'date_planned': fields.Datetime.to_string(fields.Datetime.now()),
            'task_cost_sheet_id': self.id,
        }) for line in self.material_task_cost_line_ids if line.product_id]
        action['context'] = dict(action.get('context') or {}, default_order_line=order_lines, default_is_cost_sheet=True)
        return action

    def action_create_bill(self):
        """Vendor bill for the Labour and Overhead tabs (material goes via Purchase Order)."""
        self.ensure_one()
        if self._get_bills():
            raise UserError(_('A Bill has already been created for this Cost Sheet.'))
        invoice_line_ids = (
            self._cost_lines_to_invoice_commands(self.bills_line_ids)
            + self._overhead_lines_to_invoice_commands(self.overhead_task_cost_line_ids)
        )
        if not invoice_line_ids:
            raise UserError(_('This Cost Sheet has no Labour or Overhead lines with a Product set to bill.'))

        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'is_cost_sheet': True,
            'partner_id': self.task_subcontract_id.assigned_to.id,
            'company_id': self.company_id.id,
            'project_id': self.project_id.id,
            'task_id': self.task_id.id,
            'task_subcontract_id': self.task_subcontract_id.id,
            'invoice_origin': self.sequence,
            'invoice_line_ids': invoice_line_ids,
        })

        return {
            'name': _('Vendor Bill'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': move.id,
        }


class TaskCostLine(models.Model):
    _inherit = 'task.cost.line'

    bill_line_ids = fields.One2many('account.move.line', 'task_cost_line_id', string='Bill Lines')


class TaskCostOverHead(models.Model):
    _inherit = 'task.cost.overhead'

    bill_line_ids = fields.One2many('account.move.line', 'task_cost_overhead_id', string='Bill Lines')
