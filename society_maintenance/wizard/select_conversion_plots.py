import re

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError


class SelectConversionPlots(models.TransientModel):
    """Tick many plots at once and add them to a Unit Type Conversion."""
    _name = 'select.conversion.plots'
    _description = 'Select Plots for Unit Type Conversion'

    conversion_id = fields.Many2one('change.unit.type', required=True, ondelete='cascade')
    new_unit_class_id = fields.Many2one(
        'unit.class', string='New Type (for all)', help='Sets the New Type of every plot in the list below.')
    line_ids = fields.One2many('select.conversion.plots.line', 'wizard_id', string='Plots')

    @api.model
    def _open_for(self, conversion):
        plots = self.env['plot.inventory'].search(conversion._available_plots_domain())
        if not plots:
            raise UserError(_('No plot is left to convert for the selected Society / Phase / Sector / Street.'))
        house = self.env['unit.class'].search([('code', '=', 'HS')], limit=1)
        wizard = self.create({
            'conversion_id': conversion.id,
            'new_unit_class_id': house.id,
            'line_ids': [
                Command.create({
                    'inventory_id': plot.id,
                    'file_id': plot._get_maintenance_file().id,
                    'new_unit_class_id': house.id,
                })
                for plot in plots.sorted(lambda p: self._natural_key(p.name))
            ],
        })
        return wizard._reopen()

    @staticmethod
    def _natural_key(value):
        """'9' before '10': plot numbers are text."""
        return [(0, int(p), '') if p.isdigit() else (1, 0, p.lower()) for p in re.split(r'(\d+)', value or '') if p]

    @api.onchange('new_unit_class_id')
    def _onchange_new_unit_class_id(self):
        if self.new_unit_class_id:
            self.line_ids.new_unit_class_id = self.new_unit_class_id

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Select Plots'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def action_select_all(self):
        self.line_ids.write({'is_select': True})
        return self._reopen()

    def action_deselect_all(self):
        self.line_ids.write({'is_select': False})
        return self._reopen()

    def action_add_plots(self):
        self.ensure_one()
        if self.conversion_id.state != 'draft':
            raise UserError(_('Plots can only be added while the conversion is in Draft.'))
        selected = self.line_ids.filtered('is_select')
        if not selected:
            raise UserError(_('Tick at least one plot first.'))
        missing = selected.filtered(lambda l: not l.new_unit_class_id)
        if missing:
            raise UserError(_('Choose the New Type for: %s', ', '.join(missing.mapped('inventory_id.name'))))
        # file, member and previous type are filled by the line's own create()
        self.env['change.unit.type.lines'].create([{
            'unit_change_type_id': self.conversion_id.id,
            'inventory_id': line.inventory_id.id,
            'new_unit_class_id': line.new_unit_class_id.id,
        } for line in selected])
        return {'type': 'ir.actions.act_window_close'}


class SelectConversionPlotsLine(models.TransientModel):
    _name = 'select.conversion.plots.line'
    _description = 'Select Plots for Unit Type Conversion Line'

    wizard_id = fields.Many2one('select.conversion.plots', required=True, ondelete='cascade')
    is_select = fields.Boolean(string='Select')
    inventory_id = fields.Many2one('plot.inventory', string='Plot No.', required=True, readonly=True)
    file_id = fields.Many2one('file', string='File No', readonly=True)
    membership_id = fields.Many2one(related='file_id.membership_id', string='Member')
    phase_id = fields.Many2one(related='inventory_id.phase_id')
    sector_id = fields.Many2one(related='inventory_id.sector_id')
    category_id = fields.Many2one(related='inventory_id.category_id')
    unit_category_type_id = fields.Many2one(related='inventory_id.unit_category_type_id', string='Product')
    size_id = fields.Many2one(related='inventory_id.size_id')
    unit_class_id = fields.Many2one(related='inventory_id.unit_class_id', string='Type')
    new_unit_class_id = fields.Many2one('unit.class', string='New Type')
