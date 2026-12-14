# -*- coding: utf-8 -*-
from odoo import fields, models


class ConstructionBudgetWarning(models.TransientModel):
    """Shown on Confirm when bill lines exceed the remaining Cost Sheet budget."""
    _name = 'construction.budget.warning'
    _description = 'Vendor Bill Over Budget Warning'

    move_ids = fields.Many2many('account.move', string='Bills')
    line_ids = fields.One2many('construction.budget.warning.line', 'wizard_id', string='Over Budget Lines')

    def action_confirm(self):
        self.ensure_one()
        return self.move_ids.with_context(cc_skip_budget_check=True).action_post() \
            or {'type': 'ir.actions.act_window_close'}


class ConstructionBudgetWarningLine(models.TransientModel):
    _name = 'construction.budget.warning.line'
    _description = 'Vendor Bill Over Budget Line'

    wizard_id = fields.Many2one('construction.budget.warning', required=True, ondelete='cascade')
    move_id = fields.Many2one('account.move', string='Bill')
    cost_sheet_id = fields.Many2one('task.cost.sheet', string='Cost Sheet')
    task_id = fields.Many2one('project.task', string='Task')
    category = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Cost Category')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    budget = fields.Monetary(string='Budget')
    billed = fields.Monetary(string='Already Billed')
    remaining = fields.Monetary(string='Remaining')
    amount = fields.Monetary(string='This Bill')
    excess = fields.Monetary(string='Over By')
