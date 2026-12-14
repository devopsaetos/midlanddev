# -*- coding: utf-8 -*-
"""Material Actual from the vendor bills.

Material received into stock reached the Cost Sheet Actual only when consumed at site, but
site consumption is not recorded: material bills (Rope, Flood Light ...) were missing from
Actual. Companies with no site consumption on any Cost Sheet now take Material Actual from
the posted vendor bills (Settings > Construction Costing > Material Actual From); a company
that does record consumption keeps its setting, so nothing is counted twice."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE res_company rc
           SET construction_material_actual_source = 'bill'
         WHERE rc.construction_material_actual_source IS DISTINCT FROM 'bill'
           AND NOT EXISTS (
                SELECT 1
                  FROM stock_transaction_line l
                  JOIN stock_transaction st ON st.id = l.transaction_id
                  JOIN task_cost_sheet s ON s.id = l.task_cost_sheet_id
                 WHERE l.state = 'confirm' AND st.state = 'confirm'
                   AND COALESCE(s.company_id, st.company_id) = rc.id)
     RETURNING rc.name""")
    names = [r[0] for r in cr.fetchall()]
    if names:
        _logger.info('Material Actual From = Vendor Bill for: %s', ', '.join(names))
