from odoo import fields, models, api, _


class ToolsAllocation(models.Model):
    _name = 'tools.allocation'
    _description = 'Tools Allocation'
    _rec_name = 'asset_id'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(
        'Serial Number', required=True, copy=False, readonly=True, index=True, default=lambda self: _('New')
    )
    maintenance_request_id = fields.Many2one('maintenance.request', readonly=True)
    asset_id = fields.Many2one('account.asset', string='Tool / Asset', required=True)
    to_location = fields.Char(required=True)
    employee_id = fields.Many2one('hr.employee', string='To Employee', required=True, tracking=True)
    issue_date = fields.Datetime(readonly=True)
    return_date = fields.Datetime(readonly=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('issued', 'Issued'),
        ('returned', 'Returned'),
    ], default='draft', tracking=True)
    is_issued = fields.Boolean(default=False)
    is_returned = fields.Boolean(default=False)

    def on_issued(self):
        self.write({
            'state': 'issued',
            'issue_date': fields.Datetime.now(),
            'is_issued': True,
        })

    def on_return(self):
        self.write({
            'state': 'returned',
            'return_date': fields.Datetime.now(),
            'is_returned': True,
        })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('tools.allocation') or _('New')
        return super().create(vals_list)
