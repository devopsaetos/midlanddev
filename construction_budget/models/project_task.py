from odoo import api, fields, models, _


class ProjectTaskBudgetExt(models.Model):
    _inherit = 'project.task'

    include_budget = fields.Boolean(string='Include For Budgets')
    task_budget_ids = fields.One2many('task.budget', 'task_id', string='Task Budgets')
    budget_count = fields.Integer(string='# Task Budgets', compute='_compute_budget_count')
    # this task's non-rejected Task Budget(s) plus its sub-tasks', rolled up
    budget_material_total = fields.Float(string='Budget: Material', compute='_compute_budget_rollup')
    budget_labour_total = fields.Float(string='Budget: Labour', compute='_compute_budget_rollup')
    budget_overhead_total = fields.Float(string='Budget: Overhead', compute='_compute_budget_rollup')
    budget_total = fields.Float(string='Budget: Total', compute='_compute_budget_rollup')

    def _task_budgets_rolled_up(self):
        """Non-rejected Task Budgets of this task and all its sub-tasks."""
        self.ensure_one()
        if not self.id:
            return self.env['task.budget']
        return self.env['task.budget'].search([
            ('task_id', 'child_of', self.id), ('state', '!=', 'rejected')])

    def _compute_budget_rollup(self):
        for rec in self:
            budgets = rec._task_budgets_rolled_up()
            rec.budget_material_total = sum(budgets.mapped('material_total'))
            rec.budget_labour_total = sum(budgets.mapped('labour_total'))
            rec.budget_overhead_total = sum(budgets.mapped('overhead_total'))
            rec.budget_total = sum(budgets.mapped('total'))

    def _compute_budget_count(self):
        data = self.env['task.budget']._read_group(
            [('task_id', 'in', self.ids)], ['task_id'], ['__count'],
        )
        counts = {task.id: count for task, count in data}
        for rec in self:
            rec.budget_count = counts.get(rec.id, 0)

    def button_view_task_budget(self):
        self.ensure_one()
        return {
            'name': _('Task Budget'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'task.budget',
            'domain': [('task_id', '=', self.id)],
            'context': {
                'default_project_id': self.project_id.id,
                'default_task_id': self.id,
                'default_project_budget_id': self.env['project.budget.tasks'].search(
                    [('task_id', '=', self.id)], order='id desc', limit=1).project_budget_id.id,
                'active_model': 'project.task',
                'active_id': self.id,
            },
        }
