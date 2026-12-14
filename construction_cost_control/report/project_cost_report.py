# -*- coding: utf-8 -*-
from odoo import models

from odoo.addons.construction_reports.models.project_cost_report import date_filter


class ConstructionCostFigures(models.AbstractModel):
    _inherit = 'construction.cost.figures'

    def _actual_breakup_sql(self):
        """Actual per Cost Sheet and category, as on the Cost Sheet (task.cost.sheet._actuals):
        * vendor bill lines: Labour / Overhead always; Material when the company takes material
          from bills, or the product is not tracked in stock (never consumed at site)
        * Material consumed at site (unless the company takes material from bills)
        * Misc journal entry lines with a Cost Category, every category"""
        return f"""
            SELECT a.cost_sheet_id,
                   SUM(CASE WHEN a.category = 'material' THEN a.amount ELSE 0 END) AS material,
                   SUM(CASE WHEN a.category = 'labour' THEN a.amount ELSE 0 END) AS labour,
                   SUM(CASE WHEN a.category = 'overhead' THEN a.amount ELSE 0 END) AS overhead,
                   SUM(a.amount) AS total
              FROM (
                    SELECT aml.task_cost_sheet_id AS cost_sheet_id, aml.construction_category AS category,
                           aml.balance AS amount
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
                       AND {date_filter('COALESCE(am.invoice_date, am.date)')}
                    UNION ALL
                    SELECT l.task_cost_sheet_id, 'material', l.consumed_value
                      FROM stock_transaction_line l
                      JOIN stock_transaction st ON st.id = l.transaction_id
                      JOIN task_cost_sheet s ON s.id = l.task_cost_sheet_id
                      JOIN res_company rc ON rc.id = COALESCE(s.company_id, st.company_id)
                     WHERE st.state = 'confirm' AND l.state = 'confirm'
                       AND rc.construction_material_actual_source IS DISTINCT FROM 'bill'
                       AND {date_filter('st.date::date')}
                    UNION ALL
                    SELECT aml.task_cost_sheet_id, aml.construction_category, aml.balance
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                     WHERE am.state = 'posted'
                       AND am.move_type = 'entry'
                       AND am.cc_consumption_entry IS NOT TRUE
                       AND aml.display_type = 'product'
                       AND aml.task_cost_sheet_id IS NOT NULL
                       AND aml.construction_category IS NOT NULL
                       AND {date_filter('am.date')}
              ) a
             GROUP BY a.cost_sheet_id
        """


# extended here so that installing / upgrading this module rebuilds their SQL views
class ConstructionProjectCostReport(models.Model):
    _inherit = 'construction.project.cost.report'


class ConstructionTaskCostReport(models.Model):
    _inherit = 'construction.task.cost.report'
