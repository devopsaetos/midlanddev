from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Link bill lines created before task_cost_line_id/task_cost_overhead_id existed
    to their Cost Sheet line (same sheet + product, in order), then fill the lines'
    Reference from the bill's Bill Reference."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    AML = env['account.move.line']
    bill_lines = AML.search([
        ('task_cost_sheet_id', '!=', False),
        ('task_cost_line_id', '=', False),
        ('task_cost_overhead_id', '=', False),
        ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
        ('display_type', '=', 'product'),
    ], order='id')
    # Match within each bill: a Cost Sheet can be billed more than once.
    for move in bill_lines.move_id:
        used = set()
        for aml in bill_lines.filtered(lambda l: l.move_id == move):
            sheet = aml.task_cost_sheet_id
            candidates = [
                c for c in list(sheet.bills_line_ids) + list(sheet.overhead_task_cost_line_ids)
                + list(sheet.material_task_cost_line_ids)
                if c.product_id == aml.product_id and (c._name, c.id) not in used
            ]
            if not candidates:
                continue
            match = candidates[0]
            used.add((match._name, match.id))
            field = 'task_cost_line_id' if match._name == 'task.cost.line' else 'task_cost_overhead_id'
            aml[field] = match.id
    AML.search(['|', ('task_cost_line_id', '!=', False), ('task_cost_overhead_id', '!=', False)]) \
        ._sync_cost_line_reference()
