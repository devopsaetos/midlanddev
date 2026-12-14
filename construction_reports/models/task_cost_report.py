from odoo import fields, models


class ConstructionTaskCostReport(models.Model):
    _name = 'construction.task.cost.report'
    _inherit = 'construction.cost.figures'
    _description = 'Task-wise Cost Report'
    _auto = False
    _rec_name = 'cost_sheet_id'
    _order = 'project_id, task_id'

    cost_sheet_id = fields.Many2one('task.cost.sheet', string='Cost Sheet', readonly=True)
    project_id = fields.Many2one('project.project', string='Project', readonly=True)
    task_id = fields.Many2one('project.task', string='Task', readonly=True)
    stage = fields.Selection([
        ('draft', 'Draft'), ('confirm', 'Confirmed'), ('approve', 'Approved'), ('done', 'Done'),
    ], string='Stage', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    # planned cost of the Cost Sheet
    material_cost = fields.Monetary(string='Planned Material', readonly=True)
    labour_cost = fields.Monetary(string='Planned Labour', readonly=True)
    overhead_cost = fields.Monetary(string='Planned Overhead', readonly=True)
    total_cost = fields.Monetary(string='Planned Cost', readonly=True)
    budget_amount = fields.Monetary(string='Budget', readonly=True,
                                    help="The Cost Sheet's budget: its task's Task Budget, else its planned cost.")
    task_budget_id = fields.Many2one('task.budget', string='Task Budget', readonly=True)
    committed_amount = fields.Monetary(string='Committed (PO)', readonly=True)
    actual_material = fields.Monetary(string='Actual Material', readonly=True)
    actual_labour = fields.Monetary(string='Actual Labour', readonly=True)
    actual_overhead = fields.Monetary(string='Actual Overhead', readonly=True)
    actual_amount = fields.Monetary(string='Actual Total', readonly=True)
    paid_amount = fields.Monetary(string='Paid', readonly=True,
                                  help='Paid part of the posted vendor bills and journal entries.')
    balance_amount = fields.Monetary(string='Balance', readonly=True, help='Still payable to vendors: Billed - Paid on the posted vendor bills, '
                                          'the same as Due on the Cost Sheet.')
    variance = fields.Monetary(string='Variance', readonly=True,
                               help='Budget - Actual. Negative means over budget.')
    variance_pct = fields.Float(string='Variance %', readonly=True, aggregator='avg')
    used_pct = fields.Float(string='% Used', readonly=True, aggregator='avg', help='Actual / Budget.')
    over_budget = fields.Boolean(string='Over Budget', readonly=True)

    def _report_query(self):
        return f"""
            WITH {self._figures_ctes()}
            SELECT cs.id AS id,
                   cs.id AS cost_sheet_id,
                   cs.project_id,
                   cs.task_id,
                   cs.stage,
                   cs.company_id,
                   c.currency_id,
                   COALESCE(cs.total_material_cost, 0) AS material_cost,
                   COALESCE(cs.total_labour_cost, 0) AS labour_cost,
                   COALESCE(cs.total_overhead_cost, 0) AS overhead_cost,
                   COALESCE(cs.total_cost, 0) AS total_cost,
                   COALESCE(budget.amount, 0) AS budget_amount,
                   budget.task_budget_id,
                   COALESCE(po.amount, 0) AS committed_amount,
                   COALESCE(actual.material, 0) AS actual_material,
                   COALESCE(actual.labour, 0) AS actual_labour,
                   COALESCE(actual.overhead, 0) AS actual_overhead,
                   COALESCE(actual.total, 0) AS actual_amount,
                   COALESCE(paid.amount, 0) AS paid_amount,
                   COALESCE(due.amount, 0) AS balance_amount,
                   COALESCE(budget.amount, 0) - COALESCE(actual.total, 0) AS variance,
                   CASE WHEN COALESCE(budget.amount, 0) = 0 THEN 0
                        ELSE (COALESCE(budget.amount, 0) - COALESCE(actual.total, 0))
                             / budget.amount * 100 END AS variance_pct,
                   CASE WHEN COALESCE(budget.amount, 0) = 0 THEN 0
                        ELSE COALESCE(actual.total, 0) / budget.amount * 100 END AS used_pct,
                   COALESCE(actual.total, 0) > COALESCE(budget.amount, 0) AS over_budget
              FROM task_cost_sheet cs
              LEFT JOIN res_company c ON c.id = cs.company_id
              LEFT JOIN po ON po.cost_sheet_id = cs.id
              LEFT JOIN actual ON actual.cost_sheet_id = cs.id
              LEFT JOIN paid ON paid.cost_sheet_id = cs.id
              LEFT JOIN due ON due.cost_sheet_id = cs.id
              LEFT JOIN sheet_budget budget ON budget.cost_sheet_id = cs.id
        """
