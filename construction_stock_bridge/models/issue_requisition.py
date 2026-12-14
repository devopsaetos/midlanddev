from odoo import _, api, fields, models


class IssueRequistion(models.Model):
    _inherit = 'issue.requistion'

    project_id = fields.Many2one('project.project', string='Project')
    task_id = fields.Many2one('project.task', string='Task')

    def _form_missing(self):
        missing = super()._form_missing()
        if self.project_id and not self.task_id:
            missing.append(_('Task (the Project is set)'))
        return missing

    @api.onchange('project_id')
    def _onchange_project_id(self):
        # keep the task (e.g. opened from the task's "Create" button) unless it belongs to another project
        if self.task_id and self.task_id.project_id != self.project_id:
            self.task_id = False
        return {'domain': {'task_id': [('project_id', '=', self.project_id.id)]}}

    def _get_stock_transaction_lines(self):
        # This used to fully rebuild the line dicts instead of extending the base result,
        # so it silently dropped whatever the base method added later (e.g. source_location_id)
        # - matching the base method one field at a time here is a bug waiting to happen again.
        lines = super()._get_stock_transaction_lines()
        # Same order/length as self.line_ids - both are built by iterating it once, in order.
        for command, line in zip(lines, self.line_ids):
            command[2]['task_cost_sheet_id'] = line.task_cost_sheet_id.id or False
        return lines

    def _get_stock_transaction(self):
        res = super()._get_stock_transaction()
        res['project_id'] = self.project_id.id or False
        res['task_id'] = self.task_id.id or False
        return res


class IssueRequistionLine(models.Model):
    _inherit = 'issue.requistion.line'

    task_cost_sheet_id = fields.Many2one(
        'task.cost.sheet',
        string='Cost Sheet',
        store=True,
        domain="[('project_id', '=?', parent.project_id), ('task_id', '=', parent.task_id)]",
    )

    @api.onchange('task_cost_sheet_id')
    def _onchange_task_cost_sheet_id(self):
        if self.task_cost_sheet_id:
            self.analytic_account_id = self.task_cost_sheet_id.analytic_account_id
        if self.issue_requistion_id.task_id:
            return {'domain': {'task_cost_sheet_id': [('task_id', '=', self.issue_requistion_id.task_id.id)]}}
        return {'domain': {'task_cost_sheet_id': []}}
