from odoo import fields, models


class InspectionType(models.Model):
    _name = 'inspection.type'
    _description = 'Inspection Type'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Name', required=True, tracking=True)
    code = fields.Char(string='Code', tracking=True)
    active = fields.Boolean(default=True)


class InspectionResult(models.Model):
    _name = 'inspection.result'
    _description = 'Inspection Result'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Name', required=True, tracking=True)
    code = fields.Char(string='Code', tracking=True)
    active = fields.Boolean(default=True)

    def _report_color(self):
        """Badge colour on the Inspection PDF: passed = green, rework / failed = red, else amber."""
        name = (self[:1].name or '').lower()
        if any(k in name for k in ('pass', 'approv', 'accept', 'satisf', 'ok')):
            return '#1e7b45'
        if any(k in name for k in ('rework', 'fail', 'reject', 'not ')):
            return '#b42318'
        return '#b26b00'


class InspectionValue(models.Model):
    _name = 'inspection.value'
    _description = 'Inspection Value'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Name', required=True, tracking=True)
    code = fields.Char(string='Code', tracking=True)
    active = fields.Boolean(default=True)
