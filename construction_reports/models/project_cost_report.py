from odoo import fields, models, tools

# SQL date filters: the report queries take %(date_from)s / %(date_to)s, NULL = no limit.
# The list views are built from the same queries with both NULL (all dates).
NO_DATES = {'date_from': None, 'date_to': None}


def date_filter(column):
    return (f"(%(date_from)s::date IS NULL OR {column} >= %(date_from)s::date) "
            f"AND (%(date_to)s::date IS NULL OR {column} <= %(date_to)s::date)")


class ConstructionCostFigures(models.AbstractModel):
    """Per-Cost-Sheet figures shared by the Project Cost Summary and the Task-wise Cost
    Report (list views, PDF and Excel):
      committed: confirmed PO lines raised against the cost sheet
      actual:    actual cost per category (Material / Labour / Overhead) and in total
      paid:      paid share of the posted vendor bills and journal entries booked on it
      budget:    the Cost Sheet's budget (its Task Budget, else its planned cost)
    """
    _name = 'construction.cost.figures'
    _description = 'Construction Cost Figures'

    def _actual_breakup_sql(self):
        """SELECT cost_sheet_id, material, labour, overhead, total: actual cost per Cost Sheet.
        Without Cost Categories only the total is known: the posted vendor bill lines.
        construction_cost_control splits it per category (and adds site consumption and
        Misc journal entries), the same way as the Cost Sheet's Actual."""
        return f"""
            SELECT aml.task_cost_sheet_id AS cost_sheet_id,
                   0.0 AS material, 0.0 AS labour, 0.0 AS overhead, SUM(aml.balance) AS total
              FROM account_move_line aml
              JOIN account_move am ON am.id = aml.move_id
             WHERE am.state = 'posted'
               AND am.move_type IN ('in_invoice', 'in_refund')
               AND aml.display_type = 'product'
               AND aml.task_cost_sheet_id IS NOT NULL
               AND {date_filter('COALESCE(am.invoice_date, am.date)')}
             GROUP BY aml.task_cost_sheet_id
        """

    def _paid_sql(self):
        """SELECT cost_sheet_id, amount: the paid part of the cost booked on each Cost Sheet.
        Vendor bills: each line on the sheet x the paid share of its bill.
        Journal entries: each line on the sheet x the paid share of the other side of the
        entry (the credit side of an expense entry, the debit side of its reversal): bank /
        cash lines are paid, payable (reconcilable) lines once they are settled."""
        return f"""
            WITH entry_cost AS (
                SELECT aml.move_id, SUM(aml.balance) AS cost
                  FROM account_move_line aml
                  JOIN account_move am ON am.id = aml.move_id
                 WHERE am.state = 'posted' AND am.move_type = 'entry'
                   AND am.cc_consumption_entry IS NOT TRUE
                   AND aml.display_type = 'product'
                   AND aml.task_cost_sheet_id IS NOT NULL
                 GROUP BY aml.move_id
            ),
            entry_paid AS (
                SELECT l.move_id,
                       SUM(CASE WHEN acc.account_type = 'asset_cash' THEN ABS(l.balance)
                                WHEN acc.reconcile THEN ABS(l.balance) - ABS(l.amount_residual)
                                ELSE 0 END) / NULLIF(SUM(ABS(l.balance)), 0) AS ratio
                  FROM account_move_line l
                  JOIN entry_cost ec ON ec.move_id = l.move_id
                  JOIN account_account acc ON acc.id = l.account_id
                 WHERE SIGN(l.balance) = -SIGN(ec.cost)
                 GROUP BY l.move_id
            )
            SELECT x.cost_sheet_id, SUM(x.amount) AS amount
              FROM (
                    SELECT aml.task_cost_sheet_id AS cost_sheet_id,
                           aml.balance * CASE WHEN am.amount_total = 0 THEN 0
                                              ELSE (am.amount_total - am.amount_residual) / am.amount_total
                                         END AS amount
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                     WHERE am.state = 'posted'
                       AND am.move_type IN ('in_invoice', 'in_refund')
                       AND aml.display_type = 'product'
                       AND aml.task_cost_sheet_id IS NOT NULL
                       AND {date_filter('COALESCE(am.invoice_date, am.date)')}
                    UNION ALL
                    SELECT aml.task_cost_sheet_id, aml.balance * COALESCE(ep.ratio, 0)
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                      JOIN entry_paid ep ON ep.move_id = am.id
                     WHERE am.state = 'posted'
                       AND am.move_type = 'entry'
                       AND am.cc_consumption_entry IS NOT TRUE
                       AND aml.display_type = 'product'
                       AND aml.task_cost_sheet_id IS NOT NULL
                       AND {date_filter('am.date')}
              ) x
             GROUP BY x.cost_sheet_id
        """

    def _budget_sql(self):
        """SELECT cost_sheet_id, project_id, task_budget_id, amount: each Cost Sheet's budget, as
        the Cost Sheet shows it - its task's Task Budget (not rejected, not empty), else the
        Cost Sheet's own planned Material + Labour + Overhead. task_budget_id is set when it
        comes from a Task Budget: several Cost Sheets of one task share it."""
        return """
            SELECT cs.id AS cost_sheet_id, cs.project_id, tb.id AS task_budget_id,
                   CASE WHEN tb.id IS NOT NULL
                        THEN COALESCE(tb.material_total, 0) + COALESCE(tb.labour_total, 0)
                             + COALESCE(tb.overhead_total, 0)
                        ELSE COALESCE(cs.total_material_cost, 0) + COALESCE(cs.total_labour_cost, 0)
                             + COALESCE(cs.total_overhead_cost, 0)
                   END AS amount
              FROM task_cost_sheet cs
              LEFT JOIN LATERAL (
                    SELECT b.id, b.material_total, b.labour_total, b.overhead_total
                      FROM task_budget b
                     WHERE cs.task_id IS NOT NULL
                       AND b.task_id = cs.task_id
                       AND b.state != 'rejected'
                       AND b.total != 0
                     ORDER BY b.sequence DESC, b.id DESC
                     LIMIT 1
              ) tb ON TRUE
        """

    def _due_sql(self):
        """SELECT cost_sheet_id, amount: Billed - Paid of the posted vendor bills on each Cost
        Sheet, the same as Due on the Cost Sheet: every bill line on it (any category, stock
        tracked or not), refunds taken off; the unpaid share of each bill. Actual is not used:
        it includes material consumed at site, which has no bill."""
        return f"""
            SELECT aml.task_cost_sheet_id AS cost_sheet_id,
                   SUM(COALESCE(aml.balance * aml.price_total / NULLIF(aml.price_subtotal, 0), aml.balance)
                       * CASE WHEN am.amount_total = 0 THEN 1
                                          ELSE am.amount_residual / am.amount_total END) AS amount
              FROM account_move_line aml
              JOIN account_move am ON am.id = aml.move_id
             WHERE am.state = 'posted'
               AND am.move_type IN ('in_invoice', 'in_refund')
               AND aml.display_type = 'product'
               AND aml.task_cost_sheet_id IS NOT NULL
               AND {date_filter('COALESCE(am.invoice_date, am.date)')}
             GROUP BY aml.task_cost_sheet_id
        """

    def _figures_ctes(self):
        """WITH-clause parts po / actual / paid / due / sheet_budget, keyed by cost_sheet_id."""
        return f"""
            sheet_budget AS ({self._budget_sql()}),
            po AS (
                SELECT pol.task_cost_sheet_id AS cost_sheet_id, SUM(pol.price_subtotal) AS amount
                  FROM purchase_order_line pol
                  JOIN purchase_order po ON po.id = pol.order_id
                 WHERE po.state = 'purchase'
                   AND pol.display_type IS NULL
                   AND pol.task_cost_sheet_id IS NOT NULL
                   AND {date_filter('po.date_order::date')}
                 GROUP BY pol.task_cost_sheet_id
            ),
            actual AS ({self._actual_breakup_sql()}),
            paid AS ({self._paid_sql()}),
            due AS ({self._due_sql()})
        """

    def _report_query(self):
        """The report's SELECT, with %(date_from)s / %(date_to)s parameters."""
        raise NotImplementedError()

    def init(self):
        if self._abstract:
            return
        tools.drop_view_if_exists(self.env.cr, self._table)
        # psycopg2 fills the parameters in client side: the view gets "NULL" (all dates)
        self.env.cr.execute(f"CREATE OR REPLACE VIEW {self._table} AS ({self._report_query()})", NO_DATES)

    def _read_dated(self, ids=None, date_from=None, date_to=None):
        """Rows of the report (dicts) for the given period, as the list view shows them
        for all dates."""
        query = f"SELECT * FROM ({self._report_query()}) r"
        params = {'date_from': date_from or None, 'date_to': date_to or None}
        if ids is not None:
            query += " WHERE r.id = ANY(%(ids)s)"
            params['ids'] = list(ids)
        self.env.cr.execute(query + " ORDER BY r.id", params)
        return self.env.cr.dictfetchall()


class ConstructionProjectCostReport(models.Model):
    _name = 'construction.project.cost.report'
    _inherit = 'construction.cost.figures'
    _description = 'Project Cost Summary'
    _auto = False
    _rec_name = 'project_id'
    _order = 'project_id'

    project_id = fields.Many2one('project.project', string='Project', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    budget_amount = fields.Monetary(string='Budget', readonly=True,
                                    help="The Cost Sheets' budgets: Task Budget, else the planned cost.")
    cost_sheet_amount = fields.Monetary(string='Cost Sheet Total', readonly=True,
                                        help='Planned cost of the Cost Sheets.')
    committed_amount = fields.Monetary(string='Committed (PO)', readonly=True)
    actual_material = fields.Monetary(string='Actual Material', readonly=True)
    actual_labour = fields.Monetary(string='Actual Labour', readonly=True)
    actual_overhead = fields.Monetary(string='Actual Overhead', readonly=True)
    actual_amount = fields.Monetary(string='Actual Total', readonly=True)
    paid_amount = fields.Monetary(string='Paid', readonly=True,
                                  help='Paid part of the posted vendor bills and journal entries.')
    balance_amount = fields.Monetary(string='Balance', readonly=True,
                                     help='Still payable to vendors: Billed - Paid on the posted vendor bills, '
                                          'the same as Due on the Cost Sheet.')
    variance = fields.Monetary(string='Variance', readonly=True,
                               help='Budget - Actual. Negative means over budget.')
    variance_pct = fields.Float(string='Variance %', readonly=True, aggregator='avg')
    used_pct = fields.Float(string='% Used', readonly=True, aggregator='avg', help='Actual / Budget.')
    over_budget = fields.Boolean(string='Over Budget', readonly=True)

    def _report_query(self):
        return f"""
            WITH {self._figures_ctes()},
            budget AS (
                -- a Task Budget shared by several Cost Sheets of one task counts once
                SELECT x.project_id, SUM(x.amount) AS amount
                  FROM (SELECT DISTINCT ON (COALESCE(task_budget_id, -cost_sheet_id)) project_id, amount
                          FROM sheet_budget
                         WHERE project_id IS NOT NULL
                         ORDER BY COALESCE(task_budget_id, -cost_sheet_id)) x
                 GROUP BY x.project_id
            ),
            sheets AS (
                SELECT cs.project_id,
                       SUM(cs.total_cost) AS total,
                       SUM(COALESCE(po.amount, 0)) AS committed,
                       SUM(COALESCE(actual.material, 0)) AS material,
                       SUM(COALESCE(actual.labour, 0)) AS labour,
                       SUM(COALESCE(actual.overhead, 0)) AS overhead,
                       SUM(COALESCE(actual.total, 0)) AS actual,
                       SUM(COALESCE(paid.amount, 0)) AS paid,
                       SUM(COALESCE(due.amount, 0)) AS due
                  FROM task_cost_sheet cs
                  LEFT JOIN po ON po.cost_sheet_id = cs.id
                  LEFT JOIN actual ON actual.cost_sheet_id = cs.id
                  LEFT JOIN paid ON paid.cost_sheet_id = cs.id
                  LEFT JOIN due ON due.cost_sheet_id = cs.id
                 WHERE cs.project_id IS NOT NULL
                 GROUP BY cs.project_id
            )
            SELECT p.id AS id,
                   p.id AS project_id,
                   p.company_id,
                   c.currency_id,
                   COALESCE(budget.amount, 0) AS budget_amount,
                   COALESCE(sheets.total, 0) AS cost_sheet_amount,
                   COALESCE(sheets.committed, 0) AS committed_amount,
                   COALESCE(sheets.material, 0) AS actual_material,
                   COALESCE(sheets.labour, 0) AS actual_labour,
                   COALESCE(sheets.overhead, 0) AS actual_overhead,
                   COALESCE(sheets.actual, 0) AS actual_amount,
                   COALESCE(sheets.paid, 0) AS paid_amount,
                   COALESCE(sheets.due, 0) AS balance_amount,
                   COALESCE(budget.amount, 0) - COALESCE(sheets.actual, 0) AS variance,
                   CASE WHEN COALESCE(budget.amount, 0) = 0 THEN 0
                        ELSE (COALESCE(budget.amount, 0) - COALESCE(sheets.actual, 0))
                             / budget.amount * 100 END AS variance_pct,
                   CASE WHEN COALESCE(budget.amount, 0) = 0 THEN 0
                        ELSE COALESCE(sheets.actual, 0) / budget.amount * 100 END AS used_pct,
                   COALESCE(sheets.actual, 0) > COALESCE(budget.amount, 0) AS over_budget
              FROM project_project p
              LEFT JOIN res_company c ON c.id = p.company_id
              LEFT JOIN budget ON budget.project_id = p.id
              LEFT JOIN sheets ON sheets.project_id = p.id
             WHERE budget.project_id IS NOT NULL OR sheets.project_id IS NOT NULL
        """
