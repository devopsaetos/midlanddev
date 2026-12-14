# -*- coding: utf-8 -*-
from odoo import _, fields, models

from .task_cost_sheet import CATEGORIES


class CostSummaryMixin(models.AbstractModel):
    _name = 'construction.cost.summary.mixin'
    _description = 'Construction Budget vs Actual summary'

    cc_budget_material = fields.Monetary(string='Budget Material', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_budget_labour = fields.Monetary(string='Budget Labour', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_budget_overhead = fields.Monetary(string='Budget Overhead', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_budget_total = fields.Monetary(string='Budget Total', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_actual_material = fields.Monetary(string='Actual Material', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_actual_labour = fields.Monetary(string='Actual Labour', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_actual_overhead = fields.Monetary(string='Actual Overhead', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_actual_total = fields.Monetary(string='Actual Total', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_variance_material = fields.Monetary(string='Variance Material', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_variance_labour = fields.Monetary(string='Variance Labour', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_variance_overhead = fields.Monetary(string='Variance Overhead', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_variance_total = fields.Monetary(string='Variance Total', compute='_compute_cost_summary', currency_field='cc_currency_id')
    cc_pct_material = fields.Float(string='% Material', compute='_compute_cost_summary')
    cc_pct_labour = fields.Float(string='% Labour', compute='_compute_cost_summary')
    cc_pct_overhead = fields.Float(string='% Overhead', compute='_compute_cost_summary')
    cc_pct_total = fields.Float(string='% Consumed', compute='_compute_cost_summary')
    cc_currency_id = fields.Many2one('res.currency', compute='_compute_cost_summary')
    cc_vendor_bill_count = fields.Integer(string='Vendor Bills', compute='_compute_cc_vendor_bill_count')

    def _cost_sheets_for_summary(self):
        raise NotImplementedError

    def _task_budgets_for_summary(self):
        raise NotImplementedError

    def _compute_cost_summary(self):
        for rec in self:
            if not rec.id:
                sheets, budgets = self.env['task.cost.sheet'], self.env['task.budget']
            else:
                sheets, budgets = rec._cost_sheets_for_summary(), rec._task_budgets_for_summary()
            rec.cc_currency_id = sheets[:1].currency_id or rec.env.company.currency_id
            # a task without a Task Budget (or with an empty one) is budgeted by its Cost
            # Sheets' planned totals - same rule as the Cost Sheet's own Budget column
            budgets = budgets.filtered('total')
            planned_sheets = sheets.filtered(lambda s: s.task_id not in budgets.task_id)
            for cat in CATEGORIES:
                budget = sum(budgets.mapped('%s_total' % cat)) + planned_sheets._cc_planned(cat)
                actual = sum(sheets.mapped('actual_%s' % cat))
                rec['cc_budget_%s' % cat] = budget
                rec['cc_actual_%s' % cat] = actual
                rec['cc_variance_%s' % cat] = budget - actual
                rec['cc_pct_%s' % cat] = (actual / budget * 100.0) if budget else 0.0
            for kind in ('budget', 'actual', 'variance'):
                rec['cc_%s_total' % kind] = sum(rec['cc_%s_%s' % (kind, c)] for c in CATEGORIES)
            rec.cc_pct_total = (rec.cc_actual_total / rec.cc_budget_total * 100.0) if rec.cc_budget_total else 0.0

    def _cc_vendor_bill_line_domain(self):
        raise NotImplementedError

    def _cc_vendor_bills(self):
        return self.env['account.move.line'].search(self._cc_vendor_bill_line_domain() + [
            ('parent_state', '!=', 'cancel'),
            ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
            ('display_type', '=', 'product'),
        ]).move_id

    def _compute_cc_vendor_bill_count(self):
        for rec in self:
            rec.cc_vendor_bill_count = len(rec._cc_vendor_bills()) if rec.id else 0

    def action_view_cc_vendor_bills(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('account.action_move_in_invoice_type')
        action.update({
            'name': _('Vendor Bills'),
            'domain': [('id', 'in', self._cc_vendor_bills().ids)],
            'context': dict(self._cc_vendor_bill_defaults(), default_move_type='in_invoice'),
        })
        return action

    def action_open_cost_analysis(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('construction_cost_control.action_cost_analysis')
        action['domain'] = self._cost_analysis_domain()
        action['context'] = {'search_default_group_task': 1, 'search_default_group_category': 1}
        return action


class ProjectProject(models.Model):
    _name = 'project.project'
    _inherit = ['project.project', 'construction.cost.summary.mixin']

    def _cost_sheets_for_summary(self):
        return self.env['task.cost.sheet'].search([('project_id', '=', self.id)])

    def _task_budgets_for_summary(self):
        return self.env['task.budget'].search([('project_id', '=', self.id), ('state', '!=', 'rejected')])

    def _cost_analysis_domain(self):
        return [('project_id', '=', self.id)]

    def _cc_vendor_bill_line_domain(self):
        return [('construction_project_id', '=', self.id)]

    def _cc_vendor_bill_defaults(self):
        return {'default_project_id': self.id}


class ProjectTask(models.Model):
    _name = 'project.task'
    _inherit = ['project.task', 'construction.cost.summary.mixin']

    def _cost_sheets_for_summary(self):
        # the task and its sub-tasks, like the Task Budget rollup
        return self.env['task.cost.sheet'].search([('task_id', 'child_of', self.id)])

    def _task_budgets_for_summary(self):
        return self._task_budgets_rolled_up()

    def _cost_analysis_domain(self):
        return [('task_id', 'child_of', self.id)]

    def _cc_vendor_bill_line_domain(self):
        return [('construction_task_id', 'child_of', self.id)]

    def _cc_vendor_bill_defaults(self):
        return {'default_project_id': self.project_id.id, 'default_task_id': self.id}
