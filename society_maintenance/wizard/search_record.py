from odoo import Command, fields, models, api, _
from odoo.exceptions import ValidationError


class SearchRecord(models.TransientModel):
    _name = 'search.record'
    _description = 'Search House / Member Record'

    project_type = fields.Selection([
        ('skyscraper', 'Skyscraper'),
        ('housing_society', 'Housing Society'),
    ], required=True, default='housing_society')
    contact_number = fields.Char(string='Contact Number')
    partner_id = fields.Many2one('res.partner', string='Customer')
    search_record_line_ids = fields.One2many('search.record.line', 'search_record_id', string='Matching Houses')

    def search_record(self):
        self.ensure_one()
        if self.contact_number:
            partners = self.env['res.partner'].search([('phone', 'ilike', self.contact_number.strip())])
            if partners:
                self.partner_id = partners[0].id
        self.insert_rec_in_lines()
        return {
            'context': self.env.context,
            'view_mode': 'form',
            'res_model': self._name,
            'res_id': self.id,
            'type': 'ir.actions.act_window',
            'target': 'new',
        }

    def insert_rec_in_lines(self):
        self.search_record_line_ids = [Command.clear()]
        if not self.partner_id:
            return
        files = self.env['file'].search([
            ('membership_id.partner_id', '=', self.partner_id.id),
            ('project_type', '=', self.project_type),
        ])
        self.search_record_line_ids = [
            Command.create({
                'project_type': f.project_type,
                'file_id': f.id,
                'society_id': f.society_id.id,
                'phase_id': f.phase_id.id,
                'sector_id': f.sector_id.id,
                'inventory_id': f.inventory_id.id,
            })
            for f in files
        ]

    def assign_record(self):
        self.ensure_one()
        lines = self.search_record_line_ids.filtered(lambda l: l.is_selected)
        if len(lines) != 1:
            raise ValidationError(_('Select exactly one house line to assign.'))
        if self.env.context.get('active_model') == 'helpdesk.ticket' and self.env.context.get('active_id'):
            ticket = self.env['helpdesk.ticket'].browse(self.env.context['active_id'])
            f = lines.file_id
            vals = {
                'partner_id': f.membership_id.partner_id.id,
                'file_id': f.id,
                'society_id': f.society_id.id,
                'phase_id': f.phase_id.id,
                'sector_id': f.sector_id.id,
                'inventory_id': f.inventory_id.id,
                'plot_id': f.inventory_id.id,
                'plot_name': f.inventory_id.name,
            }
            if self.project_type == 'housing_society':
                vals['street_id'] = f.street_id.id
            ticket.write(vals)
        return {'type': 'ir.actions.act_window_close'}


class SearchRecordLine(models.TransientModel):
    _name = 'search.record.line'
    _description = 'Search Record Line'

    project_type = fields.Selection([
        ('skyscraper', 'Skyscraper'),
        ('housing_society', 'Housing Society'),
    ])
    is_selected = fields.Boolean(string='Select')
    search_record_id = fields.Many2one('search.record', ondelete='cascade')
    file_id = fields.Many2one('file', readonly=True)
    society_id = fields.Many2one('society', domain=[('is_society', '=', True)], readonly=True)
    phase_id = fields.Many2one('society', domain=[('is_society', '!=', True)], readonly=True)
    sector_id = fields.Many2one('sector', readonly=True)
    inventory_id = fields.Many2one('plot.inventory', readonly=True)
