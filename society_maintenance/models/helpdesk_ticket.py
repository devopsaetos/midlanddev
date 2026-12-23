from odoo import fields, models, api, _
from odoo.exceptions import ValidationError


class HelpdeskTicketExt(models.Model):
    _inherit = 'helpdesk.ticket'

    def _default_society(self):
        return self.env['society'].search([], limit=1).id

    project_type = fields.Selection(related='society_id.project_type', store=True)
    file_id = fields.Many2one('file')
    partner_id = fields.Many2one('res.partner', string='Member', store=True)
    customer_name = fields.Char(string='Name', store=True, related='partner_id.name')
    contact_number = fields.Char(string='Contact Number', related='partner_id.phone', store=True)
    employee_id = fields.Many2one('hr.employee', string='Reported By')
    employee_contact = fields.Char(string='Contact', related='employee_id.mobile_phone')

    society_id = fields.Many2one(
        'society', 'Society', domain="[('is_society', '=', True)]", store=True, default=_default_society
    )
    phase_id = fields.Many2one('society', 'Phase', domain="[('is_society', '!=', True)]", store=True)
    sector_id = fields.Many2one('sector', 'Sector')
    inventory_id = fields.Many2one('plot.inventory', string='Unit No')
    plot_id = fields.Many2one('plot.inventory', string='Plot')
    street_id = fields.Many2one('street', string='Street')

    project_id = fields.Many2one('society', 'Project', domain="[('is_society', '=', True)]", store=True)
    building_id = fields.Many2one('society', 'Building', domain="[('is_society', '!=', True)]", store=True)
    floor_id = fields.Many2one('sector', 'Floor')
    building_inventory_id = fields.Many2one('plot.inventory', string='Office No')

    source_type = fields.Selection([('customer', 'Customer'), ('internal', 'Internal')], default='customer')
    department_id = fields.Many2one('hr.department', string='Department', domain="[('company_id', '=', company_id)]")
    is_contact_no = fields.Boolean(string='is_contact', default=False)
    plot_name = fields.Char('Plot Number')
    helpdesk_ticket_count = fields.Integer(string='Maintenance Requests', compute='_get_helpdesk_ticket_count')
    maintenance_team_id = fields.Many2one('maintenance.team', string='Maintenance Team')

    def _get_helpdesk_ticket_count(self):
        counts = dict(
            self.env['maintenance.request']._read_group(
                [('helpdesk_ticket_id', 'in', self.ids)],
                ['helpdesk_ticket_id'],
                ['__count'],
            )
        )
        for rec in self:
            rec.helpdesk_ticket_count = counts.get(rec, 0)

    @api.onchange('sector_id', 'phase_id')
    def _onchange_sector_id(self):
        if self.source_type != 'customer':
            return {
                'domain': {
                    'phase_id': [('society_id', '=', self.society_id.id)],
                    'sector_id': [('society_id', '=', self.society_id.id), ('phase_id', '=', self.phase_id.id)],
                    'inventory_id': ['|', ('street_id', '=', self.street_id.id), ('sector_id', '=', self.sector_id.id)],
                }
            }

    @api.onchange('inventory_id')
    def onchange_inventory_id(self):
        if self.inventory_id:
            self.plot_id = self.inventory_id.id
            domain = [('inventory_id', '=', self.inventory_id.id)]
            if self.project_type:
                domain.append(('project_type', '=', self.project_type))
            file_obj = self.env['file'].search(domain, limit=1) or self.inventory_id._get_maintenance_file()
            if file_obj:
                self.file_id = file_obj.id
                self.society_id = file_obj.society_id.id
                self.phase_id = file_obj.phase_id.id
                self.sector_id = file_obj.sector_id.id
                self.street_id = file_obj.street_id.id
                self.partner_id = file_obj.membership_id.partner_id.id
                self.plot_name = self.inventory_id.name

    def search_contact_number(self):
        view_xmlid = (
            'society_maintenance.search_record_form_housing_society'
            if self.project_type == 'housing_society'
            else 'society_maintenance.search_record_form_skyscraper'
        )
        return {
            'name': _('Search Record'),
            'view_mode': 'form',
            'res_model': 'search.record',
            'view_id': self.env.ref(view_xmlid).id,
            'type': 'ir.actions.act_window',
            'context': {'default_project_type': self.project_type or 'housing_society'},
            'target': 'new',
        }

    def action_view_maintenance_requests(self):
        self.ensure_one()
        requests = self.env['maintenance.request'].search([('helpdesk_ticket_id', '=', self.id)])
        action = {
            'name': _('Maintenance Requests'),
            'type': 'ir.actions.act_window',
            'res_model': 'maintenance.request',
            'domain': [('helpdesk_ticket_id', '=', self.id)],
        }
        if len(requests) == 1:
            action.update({'view_mode': 'form', 'res_id': requests.id})
        else:
            action['view_mode'] = 'list,form'
        return action

    def send_to_maintenance(self):
        self.ensure_one()
        if not self.maintenance_team_id:
            raise ValidationError(_('Please select maintenance team before assigning.'))
        existing = self.env['maintenance.request'].search([('helpdesk_ticket_id', '=', self.id)], limit=1)
        if existing:
            raise ValidationError(_('A Maintenance Request is already generated for this ticket.'))
        plot = self.inventory_id or self.plot_id
        maintenance_req = self.env['maintenance.request'].create({
            'helpdesk_ticket_id': self.id,
            'name': self.name,
            'file_id': self.file_id.id,
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'maintenance_team_id': self.maintenance_team_id.id,
            'contact_number': self.contact_number,
            'source_type': self.source_type,
            'project_type': self.project_type,
            'department_id': self.department_id.id,
            'society_id': self.society_id.id or False,
            'phase_id': self.phase_id.id or False,
            'sector_id': self.sector_id.id or False,
            'inventory_id': plot.id or False,
            'plot_id': plot.id or False,
            'plot_name': self.plot_name,
            'street_id': self.street_id.id or False,
            'employee_id': self.employee_id.id or False,
            'description': self.description,
        })
        return {
            'name': _('Maintenance Request'),
            'type': 'ir.actions.act_window',
            'res_model': 'maintenance.request',
            'view_mode': 'form',
            'res_id': maintenance_req.id,
            'target': 'current',
        }
