from odoo import fields, models, tools


class ConstructionContractorLedger(models.Model):
    _name = 'construction.contractor.ledger'
    _description = 'Contractor Ledger'
    _auto = False
    _rec_name = 'subcontract_id'
    _order = 'partner_id, subcontract_id'

    subcontract_id = fields.Many2one('task.subcontract', string='Subcontract', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Contractor', readonly=True)
    project_id = fields.Many2one('project.project', string='Project', readonly=True)
    task_id = fields.Many2one('project.task', string='Task', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    po_amount = fields.Monetary(string='PO Amount', readonly=True)
    billed_amount = fields.Monetary(string='Billed', readonly=True)
    paid_amount = fields.Monetary(string='Paid', readonly=True)
    balance = fields.Monetary(string='Balance', readonly=True, help='Billed - Paid')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH po AS (
                    SELECT po.task_subcontract_id, SUM(po.amount_total) AS amount
                      FROM purchase_order po
                     WHERE po.state = 'purchase' AND po.task_subcontract_id IS NOT NULL
                     GROUP BY po.task_subcontract_id
                ),
                bill AS (
                    SELECT am.task_subcontract_id,
                           SUM(CASE WHEN am.move_type = 'in_refund' THEN -1 ELSE 1 END * am.amount_total) AS billed,
                           SUM(CASE WHEN am.move_type = 'in_refund' THEN -1 ELSE 1 END
                               * (am.amount_total - am.amount_residual)) AS paid
                      FROM account_move am
                     WHERE am.state = 'posted'
                       AND am.move_type IN ('in_invoice', 'in_refund')
                       AND am.task_subcontract_id IS NOT NULL
                     GROUP BY am.task_subcontract_id
                )
                SELECT s.id AS id,
                       s.id AS subcontract_id,
                       s.assigned_to AS partner_id,
                       s.project_id,
                       s.task_id,
                       s.company_id,
                       c.currency_id,
                       COALESCE(po.amount, 0) AS po_amount,
                       COALESCE(bill.billed, 0) AS billed_amount,
                       COALESCE(bill.paid, 0) AS paid_amount,
                       COALESCE(bill.billed, 0) - COALESCE(bill.paid, 0) AS balance
                  FROM task_subcontract s
                  LEFT JOIN res_company c ON c.id = s.company_id
                  LEFT JOIN po ON po.task_subcontract_id = s.id
                  LEFT JOIN bill ON bill.task_subcontract_id = s.id
                 WHERE s.active
            )
        """)
