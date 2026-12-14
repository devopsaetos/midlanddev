# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class ConstructionCostAnalysis(models.Model):
    """Budget vs Actual, one row per budget figure or actual cost posting:

    * budget      - a Task Budget's Material / Labour / Overhead total
    * plan        - a Cost Sheet's planned totals, for tasks with no (non-empty) Task Budget
    * bill        - a posted labour/overhead vendor bill (or refund) line on a Cost Sheet, and
                    material ones when the company takes material actuals from bills
    * consumption - material consumed at site (done Stock Transaction line) on a Cost Sheet,
                    when the company takes material actuals from consumption
    * entry       - a posted Misc journal entry line on a Cost Sheet with a Cost Category,
                    any category (old material never went through stock, so it can't double count)

    Grouping by Project / Task / Category gives Budget, Actual and Variance side by side;
    a cancelled bill or consumption drops out, reversing its impact."""
    _name = 'construction.cost.analysis'
    _description = 'Construction Budget vs Actual'
    _auto = False
    _order = 'date desc'
    _rec_name = 'reference'

    date = fields.Date(readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    project_id = fields.Many2one('project.project', string='Project', readonly=True)
    task_id = fields.Many2one('project.task', string='Task', readonly=True)
    cost_sheet_id = fields.Many2one('task.cost.sheet', string='Cost Sheet', readonly=True)
    category = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], readonly=True)
    source = fields.Selection([
        ('budget', 'Task Budget'),
        ('plan', 'Cost Sheet Plan'),
        ('bill', 'Vendor Bill'),
        ('consumption', 'Consumption'),
        ('entry', 'Journal Entry'),
    ], readonly=True)
    reference = fields.Char(readonly=True)
    budget = fields.Float(readonly=True, aggregator='sum')
    actual = fields.Float(readonly=True, aggregator='sum')
    variance = fields.Float(readonly=True, aggregator='sum', help='Budget - Actual; negative means over budget.')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT row_number() OVER () AS id, u.*, u.budget - u.actual AS variance FROM (
                    -- budget: each non-rejected Task Budget, one row per category
                    SELECT COALESCE(tb.date_from, tb.create_date::date) AS date,
                           tb.company_id, t.project_id, tb.task_id,
                           (SELECT s.id FROM task_cost_sheet s WHERE s.task_id = tb.task_id LIMIT 1) AS cost_sheet_id,
                           c.category, 'budget' AS source, tb.sequence AS reference,
                           CASE c.category WHEN 'material' THEN tb.material_total
                                           WHEN 'labour' THEN tb.labour_total
                                           ELSE tb.overhead_total END AS budget,
                           0.0 AS actual
                      FROM task_budget tb
                      JOIN project_task t ON t.id = tb.task_id
                     CROSS JOIN (VALUES ('material'), ('labour'), ('overhead')) AS c(category)
                     WHERE tb.state != 'rejected'
                    UNION ALL
                    -- budget: a task without a (non-empty) Task Budget is budgeted by its
                    -- Cost Sheets' planned totals
                    SELECT s.create_date::date, s.company_id, s.project_id, s.task_id, s.id,
                           c.category, 'plan', s.name,
                           CASE c.category WHEN 'material' THEN s.total_material_cost
                                           WHEN 'labour' THEN s.total_labour_cost
                                           ELSE s.total_overhead_cost END,
                           0.0
                      FROM task_cost_sheet s
                     CROSS JOIN (VALUES ('material'), ('labour'), ('overhead')) AS c(category)
                     WHERE NOT EXISTS (SELECT 1 FROM task_budget tb
                                        WHERE tb.task_id = s.task_id AND tb.state != 'rejected'
                                          AND tb.total != 0)
                    UNION ALL
                    -- actual: posted labour / overhead vendor bill lines, and material ones
                    -- when the company takes material actuals from bills or the product is
                    -- not tracked in stock (never consumed at site: sand, sirki ...)
                    SELECT COALESCE(am.invoice_date, am.date), aml.company_id, s.project_id, s.task_id, s.id,
                           aml.construction_category, 'bill', am.name,
                           0.0, aml.balance
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                      JOIN task_cost_sheet s ON s.id = aml.task_cost_sheet_id
                      JOIN res_company rc ON rc.id = COALESCE(s.company_id, aml.company_id)
                      LEFT JOIN product_product pp ON pp.id = aml.product_id
                      LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
                     WHERE am.state = 'posted'
                       AND am.move_type IN ('in_invoice', 'in_refund')
                       AND aml.display_type = 'product'
                       -- Landed Cost lines reach Actual through the consumed material's value
                       AND aml.is_landed_costs_line IS NOT TRUE
                       AND (aml.construction_category IN ('labour', 'overhead')
                            OR (aml.construction_category = 'material'
                                AND (rc.construction_material_actual_source = 'bill'
                                     OR pt.is_storable IS NOT TRUE)))
                    UNION ALL
                    -- actual: material consumed at site (unless material comes from bills)
                    SELECT st.date::date, st.company_id, s.project_id, s.task_id, s.id,
                           'material', 'consumption', st.name,
                           0.0, l.consumed_value
                      FROM stock_transaction_line l
                      JOIN stock_transaction st ON st.id = l.transaction_id
                      JOIN task_cost_sheet s ON s.id = l.task_cost_sheet_id
                      JOIN res_company rc ON rc.id = COALESCE(s.company_id, st.company_id)
                     WHERE st.state = 'confirm' AND l.state = 'confirm'
                       AND rc.construction_material_actual_source IS DISTINCT FROM 'bill'
                    UNION ALL
                    -- actual: posted Misc journal entry lines (any category)
                    SELECT am.date, aml.company_id, s.project_id, s.task_id, s.id,
                           aml.construction_category, 'entry', am.name,
                           0.0, aml.balance
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                      JOIN task_cost_sheet s ON s.id = aml.task_cost_sheet_id
                     WHERE am.state = 'posted'
                       AND am.move_type = 'entry'
                       AND am.cc_consumption_entry IS NOT TRUE
                       AND aml.display_type = 'product'
                       AND aml.construction_category IS NOT NULL
                ) u
            )
        """ % self._table)
