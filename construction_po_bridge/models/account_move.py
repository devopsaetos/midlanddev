from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    # Cost Sheet this bill was raised from (Create Bill, or a PO for its materials);
    # taken from the lines so bills created before this field existed show it too.
    task_cost_sheet_id = fields.Many2one(
        'task.cost.sheet', string='Cost Sheet', compute='_compute_task_cost_sheet_id',
        store=True, readonly=True,
    )
    cost_sheet_project_id = fields.Many2one(related='task_cost_sheet_id.project_id', string='Cost Sheet Project')
    cost_sheet_task_id = fields.Many2one(related='task_cost_sheet_id.task_id', string='Cost Sheet Task')
    cost_sheet_analytic_account_id = fields.Many2one(
        related='task_cost_sheet_id.analytic_account_id', string='Cost Sheet Analytic Account')
    cost_sheet_stage = fields.Selection(related='task_cost_sheet_id.stage', string='Cost Sheet Stage')
    is_cost_sheet = fields.Boolean(string='Is Cost Sheet', default=False)

    @api.depends('invoice_line_ids.task_cost_sheet_id')
    def _compute_task_cost_sheet_id(self):
        for move in self:
            move.task_cost_sheet_id = move.invoice_line_ids.task_cost_sheet_id[:1]

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        # PO bills get the vendor reference as Bill Reference at creation
        moves.filtered('ref').invoice_line_ids._sync_cost_line_reference()
        return moves

    def write(self, vals):
        res = super().write(vals)
        if 'ref' in vals or 'state' in vals:
            self.invoice_line_ids._sync_cost_line_reference()
        return res


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    task_cost_sheet_id = fields.Many2one(
        'task.cost.sheet',
        string='Cost Sheet',
        store=True,
        domain="[('task_id', '=', parent.task_id)]",
    )
    # Exact Cost Sheet line this bill line was created from (Create Bill), so the
    # bill's Bill Reference can be shown back on that line.
    task_cost_line_id = fields.Many2one(
        'task.cost.line', string='Cost Sheet Line', index='btree_not_null', copy=False,
        ondelete='set null',
    )
    task_cost_overhead_id = fields.Many2one(
        'task.cost.overhead', string='Cost Sheet Overhead Line', index='btree_not_null', copy=False,
        ondelete='set null',
    )

    def _sync_cost_line_reference(self):
        """Copy the Bill Reference of the (non-cancelled) bills onto the Cost Sheet
        lines they were created from - the bill number once the bill is confirmed and
        has no Bill Reference of its own. Lines without a billed reference keep theirs."""
        for cost_line in list(self.task_cost_line_id) + list(self.task_cost_overhead_id):
            bills = cost_line.bill_line_ids.move_id.filtered(lambda m: m.state != 'cancel')
            refs = [m.ref or (m.name if m.state == 'posted' else False) for m in bills]
            ref = ', '.join(dict.fromkeys(r for r in refs if r))
            if ref and ref != cost_line.reference:
                cost_line.reference = ref
