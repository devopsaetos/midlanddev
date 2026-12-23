from odoo import fields, models, api, _
from odoo.exceptions import ValidationError


class MaintenanceRequestExt(models.Model):
    _inherit = 'maintenance.request'

    def _get_default_society(self):
        return self.env['society'].search([], limit=1).id

    project_type = fields.Selection(related='society_id.project_type')
    helpdesk_ticket_id = fields.Many2one('helpdesk.ticket')
    file_id = fields.Many2one('file')
    partner_id = fields.Many2one('res.partner', string='Member')
    customer_name = fields.Char(string='Name', store=True, related='partner_id.name')
    contact_number = fields.Char(string='Contact Number', related='partner_id.phone', store=True)

    society_id = fields.Many2one(
        'society', 'Society', domain="[('is_society', '=', True)]", store=True, default=_get_default_society
    )
    phase_id = fields.Many2one('society', 'Phase', domain="[('is_society', '!=', True)]", store=True)
    sector_id = fields.Many2one('sector', 'Sector')
    inventory_id = fields.Many2one('plot.inventory', string='Unit No')
    plot_id = fields.Many2one('plot.inventory', string='Plot')

    project_id = fields.Many2one('society', 'Project', domain="[('is_society', '=', True)]", store=True)
    building_id = fields.Many2one('society', 'Building', domain="[('is_society', '!=', True)]", store=True)
    floor_id = fields.Many2one('sector', 'Floor')
    building_inventory_id = fields.Many2one('plot.inventory', string='Office No')

    source_type = fields.Selection([('customer', 'Customer'), ('internal', 'Internal')], default='customer')
    department_id = fields.Many2one('hr.department', string='Department', domain="[('company_id', '=', company_id)]")
    employee_id = fields.Many2one('hr.employee', string='Reported By')
    employee_contact = fields.Char(string='Contact', related='employee_id.mobile_phone')
    plot_name = fields.Char('Plot Number')
    street_id = fields.Many2one('street', string='Street', domain="[('sector_id', '=', sector_id)]")

    tools_allocation = fields.Integer(compute='_compute_tools_allocation')
    purchase_requisition = fields.Integer(compute='_compute_purchase_requisition')

    def _compute_tools_allocation(self):
        counts = dict(
            self.env['tools.allocation']._read_group(
                [('maintenance_request_id', 'in', self.ids)],
                ['maintenance_request_id'],
                ['__count'],
            )
        )
        for rec in self:
            rec.tools_allocation = counts.get(rec, 0)

    def _compute_purchase_requisition(self):
        counts = dict(
            self.env['material.purchase.requisition']._read_group(
                [('maintenance_request_id', 'in', self.ids)],
                ['maintenance_request_id'],
                ['__count'],
            )
        )
        for rec in self:
            rec.purchase_requisition = counts.get(rec, 0)

    @api.onchange('plot_name')
    def onchange_inventory_id(self):
        if self.plot_name:
            domain = [('name', '=', self.plot_name)]
            if self.society_id.project_type:
                domain.append(('project_type', '=', self.society_id.project_type))
            plot_obj = self.env['plot.inventory'].search(domain, limit=1)
            if not plot_obj:
                raise ValidationError(_('No plot found with number %s.') % self.plot_name)
            file_obj = plot_obj._get_maintenance_file()
            if file_obj:
                self.file_id = file_obj.id
                self.society_id = file_obj.society_id.id
                self.phase_id = file_obj.phase_id.id
                self.sector_id = file_obj.sector_id.id
                self.street_id = file_obj.street_id.id
                self.partner_id = file_obj.membership_id.partner_id.id
                self.inventory_id = file_obj.inventory_id.id or plot_obj.id
                self.plot_id = self.inventory_id.id
            else:
                raise ValidationError(_('No File found for plot %s.') % self.plot_name)

    @api.onchange('sector_id', 'phase_id')
    def _onchange_sector_id(self):
        return {
            'domain': {
                'phase_id': [('society_id', '=', self.society_id.id)],
                'sector_id': [('phase_id', '=', self.phase_id.id), ('society_id', '=', self.society_id.id)],
                'inventory_id': [
                    ('sector_id', '=', self.sector_id.id),
                    ('phase_id', '=', self.phase_id.id),
                    ('society_id', '=', self.society_id.id),
                ],
            }
        }

    def on_tool_allocation(self):
        self.ensure_one()
        form_id = self.env.ref('society_maintenance.tools_allocation_view_form').id
        res_ids = self.env['tools.allocation'].search([('maintenance_request_id', '=', self.id)]).ids
        result = {
            'name': _('Tools Allocation'),
            'res_model': 'tools.allocation',
            'type': 'ir.actions.act_window',
            'context': {'default_maintenance_request_id': self.id},
            'target': 'current',
        }
        if len(res_ids) < 2:
            result.update({
                'view_mode': 'form',
                'views': [(form_id, 'form')],
                'res_id': res_ids[0] if res_ids else False,
            })
        else:
            result.update({
                'domain': [('maintenance_request_id', '=', self.id)],
                'view_mode': 'list,form',
            })
        return result

    def on_purchase_requisition(self):
        self.ensure_one()
        form_id = self.env.ref('purchase_requisitions.material_purchase_requisition_form_view').id
        res_ids = self.env['material.purchase.requisition'].search([('maintenance_request_id', '=', self.id)]).ids
        result = {
            'name': _('Purchase Requisition'),
            'res_model': 'material.purchase.requisition',
            'type': 'ir.actions.act_window',
            'context': {'default_maintenance_request_id': self.id},
            'target': 'current',
        }
        if len(res_ids) < 2:
            result.update({
                'view_mode': 'form',
                'views': [(form_id, 'form')],
                'res_id': res_ids[0] if res_ids else False,
            })
        else:
            result.update({
                'domain': [('maintenance_request_id', '=', self.id)],
                'view_mode': 'list,form',
            })
        return result

    @api.onchange('stage_id')
    def onchange_maintenance_stages(self):
        if not self.helpdesk_ticket_id or not self.stage_id:
            return
        mapping = {
            'maintenance.stage_1': 'helpdesk.stage_in_progress',
            'maintenance.stage_3': 'helpdesk.stage_solved',
            'maintenance.stage_4': 'helpdesk.stage_cancelled',
        }
        for maint_ref, help_ref in mapping.items():
            maint_stage = self.env.ref(maint_ref, raise_if_not_found=False)
            help_stage = self.env.ref(help_ref, raise_if_not_found=False)
            if maint_stage and help_stage and self.stage_id == maint_stage:
                self.helpdesk_ticket_id.stage_id = help_stage.id
                break
