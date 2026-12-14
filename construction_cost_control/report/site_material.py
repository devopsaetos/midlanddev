# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class ConstructionSiteMaterial(models.Model):
    """Material at project sites per Project / Task / Site Location / Product:
    Issued (done Material Issue moves warehouse -> site), Consumed (done consumption
    Stock Transactions from that site, returns netted off) and what Remains there."""
    _name = 'construction.site.material'
    _description = 'Construction Site Material'
    _auto = False
    _order = 'project_id, task_id, product_id'

    company_id = fields.Many2one('res.company', readonly=True)
    project_id = fields.Many2one('project.project', string='Project', readonly=True)
    task_id = fields.Many2one('project.task', string='Task', readonly=True)
    location_id = fields.Many2one('stock.location', string='Site Location', readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', string='Warehouse', readonly=True)
    product_id = fields.Many2one('product.product', string='Product', readonly=True)
    uom_id = fields.Many2one('uom.uom', string='UoM', readonly=True)
    issued_qty = fields.Float(string='Issued', readonly=True, aggregator='sum')
    consumed_qty = fields.Float(string='Consumed', readonly=True, aggregator='sum')
    remaining_qty = fields.Float(string='Remaining at Site', readonly=True, aggregator='sum')
    consumed_value = fields.Float(string='Consumed Value', readonly=True, aggregator='sum')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT row_number() OVER () AS id,
                       x.company_id, x.project_id, x.task_id, x.location_id,
                       loc.warehouse_id, x.product_id, tmpl.uom_id,
                       SUM(x.issued) AS issued_qty,
                       SUM(x.consumed) AS consumed_qty,
                       SUM(x.issued) - SUM(x.consumed) AS remaining_qty,
                       SUM(x.value) AS consumed_value
                  FROM (
                    -- Material Issue: done moves into the site location, net of returns out of it
                    SELECT sm.company_id, sm.construction_project_id AS project_id,
                           sm.construction_task_id AS task_id, sm.location_dest_id AS location_id,
                           sm.product_id, sm.product_qty AS issued, 0.0 AS consumed, 0.0 AS value
                      FROM stock_move sm
                     WHERE sm.state = 'done' AND sm.construction_task_id IS NOT NULL
                    UNION ALL
                    -- Consumption at the site
                    SELECT st.company_id, st.project_id, st.task_id, l.source_location_id,
                           l.product_id, 0.0,
                           CASE WHEN st.type IN ('issue', 'transfer_out') THEN l.scrap_qty ELSE -l.scrap_qty END,
                           COALESCE(l.consumed_value, 0.0)
                      FROM stock_transaction_line l
                      JOIN stock_transaction st ON st.id = l.transaction_id
                     WHERE st.state = 'confirm' AND l.state = 'confirm' AND st.task_id IS NOT NULL
                  ) x
                  JOIN product_product pp ON pp.id = x.product_id
                  JOIN product_template tmpl ON tmpl.id = pp.product_tmpl_id
                  LEFT JOIN stock_location loc ON loc.id = x.location_id
                 GROUP BY x.company_id, x.project_id, x.task_id, x.location_id, loc.warehouse_id,
                          x.product_id, tmpl.uom_id
            )
        """ % self._table)
