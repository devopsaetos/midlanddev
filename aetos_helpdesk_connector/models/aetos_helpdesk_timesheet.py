from odoo import fields, models


class AetosHelpdeskTimesheet(models.Model):
    """Time spent by Aetos on a ticket, as Aetos sends it. Read only here."""
    _name = 'aetos.helpdesk.timesheet'
    _description = 'Aetos Timesheet'
    _order = 'date desc, id desc'

    ticket_id = fields.Many2one('helpdesk.ticket', required=True, ondelete='cascade', index=True)
    aetos_ref = fields.Integer(readonly=True, index=True)
    date = fields.Date(readonly=True)
    job_title = fields.Char(string='Job Title', readonly=True)
    name = fields.Char(string='Description', readonly=True)
    unit_amount = fields.Float(string='Hours', readonly=True)
