from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class MaintenanceAgentWizard(models.TransientModel):
    _name = 'maintenance.agent.wizard'
    _description = 'Assign Recovery Agent Wizard'

    maintenance_recovery_agent_id = fields.Many2one(
        'res.users', string='Recovery Agent', domain="[('maintenance_recovery_agent', '=', True)]"
    )
    society_id = fields.Many2one('society', string='Society', domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one('society', string='Phase', domain="[('is_society', '!=', True)]")
    sector_id = fields.Many2one('sector', string='Sector')
    street_id = fields.Many2one('street', string='Street')
    category_id = fields.Many2one('plot.category', string='Category')
    unit_category_type_id = fields.Many2one('unit.category.type', 'Product')
    size_id = fields.Many2one('unit.size', string='Size')
    unit_class_id = fields.Many2one('unit.class', string='Type')
    street_ids = fields.Many2many('street', string='Streets')

    @api.onchange(
        'society_id', 'phase_id', 'sector_id', 'street_id',
        'category_id', 'unit_category_type_id', 'size_id', 'unit_class_id',
    )
    def _phase_domain(self):
        return {
            'domain': {
                'phase_id': [('is_society', '!=', True), ('society_id', '=', self.society_id.id)],
                'sector_id': [('phase_id', '=', self.phase_id.id)],
                'street_id': [('sector_id', '=', self.sector_id.id)],
                'street_ids': [('sector_id', '=', self.sector_id.id)],
            }
        }

    def assign_agent(self):
        if not self.maintenance_recovery_agent_id:
            raise ValidationError(_('Select the recovery agent first.'))
        if not self.street_ids and not self.society_id:
            raise ValidationError(
                _('Select a Society (and optionally Phase / Sector), or add streets in the Streets tab.')
            )
        domain = [('maintenance_recovery_agent_id', '=', False)]
        if self.street_ids:
            domain.append(('street_id', 'in', self.street_ids.ids))
        for field_name in (
            'society_id', 'phase_id', 'sector_id', 'category_id',
            'unit_category_type_id', 'size_id', 'unit_class_id',
        ):
            if self[field_name]:
                domain.append((field_name, '=', self[field_name].id))

        files = self.env['file'].search(domain)
        if not files:
            raise ValidationError(_('No unassigned files match the selected filters.'))
        files.write({'maintenance_recovery_agent_id': self.maintenance_recovery_agent_id.id})

        return {
            'effect': {
                'fadeout': 'slow',
                'message': _('%s file(s) assigned to %s.') % (
                    len(files), self.maintenance_recovery_agent_id.name
                ),
                'img_url': (
                    '/web/image/%s/%s/image_1024' % ('res.users', self.maintenance_recovery_agent_id.id)
                    if self.maintenance_recovery_agent_id.image_1024
                    else '/web/static/src/img/smile.svg'
                ),
                'type': 'rainbow_man',
            }
        }
