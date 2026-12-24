from odoo import Command, fields, models, api, _
from odoo.exceptions import ValidationError


class MaintenanceExemption(models.Model):
    _name = 'maintenance.exemption'
    _description = 'Maintenance Exemption'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _rec_name = 'exemption_batch_no'

    exemption_batch_no = fields.Char(default='New', readonly=True, copy=False, index=True)
    product_id = fields.Many2one(
        'product.product', string='Charge Type', domain=lambda self: self._product_domain(), required=True
    )
    exemption_line_ids = fields.One2many(
        'maintenance.exemption.line', 'maintenance_exemption_id', string='Exemption Lines'
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submit_approve', 'Submitted for Approval'),
        ('approved', 'Approved'),
        ('cancel', 'Cancelled'),
    ], default='draft', tracking=True)

    def unlink(self):
        for rec in self:
            if rec.state == 'approved':
                raise ValidationError(_('You cannot delete an approved record!'))
        return super().unlink()

    @api.model
    def _product_domain(self):
        return [('type', '=', 'service'), ('is_maintenance_product', '=', True)]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('exemption_batch_no', 'New') == 'New':
                vals['exemption_batch_no'] = self.env['ir.sequence'].next_by_code('maintenance.exemption') or 'New'
        return super().create(vals_list)

    def button_submit(self):
        for rec in self:
            if not rec.product_id:
                raise ValidationError(_('Select the Charge Type first.'))
            if not rec.exemption_line_ids:
                raise ValidationError(_('Add at least one plot in the Lines tab.'))
            for line in rec.exemption_line_ids:
                if not line.file_id:
                    raise ValidationError(_('No file is linked to plot %s.') % line.inventory_id.display_name)
                if not line.inventory_id.is_converted_unit:
                    raise ValidationError(
                        _('%s is still a plain Plot. Exemptions are only for converted units (House, Shop, ...).')
                        % line.inventory_id.display_name
                    )
                if not line.exemption_type or not line.from_date or not line.to_date:
                    raise ValidationError(
                        _('Fill Exemption Type, From Date and To Date on line %s.') % line.inventory_id.display_name
                    )
                if line.from_date > line.to_date:
                    raise ValidationError(
                        _('From Date is after To Date on line %s.') % line.inventory_id.display_name
                    )
                existing_active = self.env['maintenance.exemption.history'].search([
                    ('file_id', '=', line.file_id.id),
                    ('exemption_state', '=', 'active'),
                    ('product_id', '=', rec.product_id.id),
                ], limit=1)
                if existing_active:
                    raise ValidationError(
                        _('You cannot add more than one active exemption on file %s!') % line.file_id.name
                    )
            rec.write({'state': 'submit_approve'})

    def button_approve(self):
        for rec in self:
            rec.write({'state': 'approved'})
            for line in rec.exemption_line_ids:
                if line.exemption_state == 'active' and line.file_id:
                    line.file_id.maintenance_exemption_history_ids = [Command.create({
                        'maintenance_exemption_id': line.id,
                        'maintenance_exemption_batch_id': rec.id,
                    })]

    def button_cancel(self):
        self.write({'state': 'cancel'})


class MaintenanceExemptionLine(models.Model):
    _name = 'maintenance.exemption.line'
    _description = 'Maintenance Exemption Line'
    _rec_name = 'exemption_no'

    maintenance_exemption_id = fields.Many2one('maintenance.exemption', ondelete='cascade')
    exemption_no = fields.Char(default='New', readonly=True, copy=False)
    society_id = fields.Many2one('society', string='Society')
    phase_id = fields.Many2one('society', string='Phase')
    sector_id = fields.Many2one('sector', string='Sector')
    street_id = fields.Many2one('street', string='Street')
    category_id = fields.Many2one('plot.category', string='Category')
    unit_category_type_id = fields.Many2one('unit.category.type', string='Product')
    size_id = fields.Many2one('unit.size', string='Size')
    inventory_id = fields.Many2one('plot.inventory', string='Plot No', required=True)
    file_id = fields.Many2one('file')
    exemption_type = fields.Selection([
        ('percentage', 'Percentage'),
        ('fixed_amount', 'Fixed Amount'),
    ])
    exemption_nature = fields.Selection([
        ('partial', 'Partial'),
        ('full', 'Full'),
    ])
    exemption_percent = fields.Float()
    exemption_amount = fields.Float()
    from_date = fields.Date()
    to_date = fields.Date()
    exemption_state = fields.Selection([
        ('active', 'Active'),
        ('inactive', 'Inactive'),
    ], default='active')

    @api.constrains('exemption_type', 'exemption_percent')
    def _check_exemption_percent(self):
        for rec in self:
            if rec.exemption_type == 'percentage' and not (0 < rec.exemption_percent <= 100):
                raise ValidationError(_('Exemption Percentage must be between 0 and 100.'))

    @api.onchange('file_id', 'inventory_id')
    def fetch_details(self):
        for rec in self:
            if rec.file_id:
                rec.society_id = rec.file_id.society_id
                rec.phase_id = rec.file_id.phase_id
                rec.sector_id = rec.file_id.sector_id
                rec.street_id = rec.file_id.street_id
                rec.category_id = rec.file_id.category_id
                rec.unit_category_type_id = rec.file_id.unit_category_type_id
                rec.size_id = rec.file_id.size_id
                if rec.file_id.inventory_id:
                    rec.inventory_id = rec.file_id.inventory_id
            elif rec.inventory_id:
                rec.society_id = rec.inventory_id.society_id
                rec.phase_id = rec.inventory_id.phase_id
                rec.sector_id = rec.inventory_id.sector_id
                rec.street_id = rec.inventory_id.street_id
                rec.category_id = rec.inventory_id.category_id
                rec.unit_category_type_id = rec.inventory_id.unit_category_type_id
                rec.size_id = rec.inventory_id.size_id
                rec.file_id = rec.inventory_id._get_maintenance_file()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('exemption_no', 'New') == 'New':
                vals['exemption_no'] = self.env['ir.sequence'].next_by_code('maintenance.exemption.line') or 'New'
            if vals.get('inventory_id') and not vals.get('file_id'):
                plot = self.env['plot.inventory'].browse(vals['inventory_id'])
                file_rec = plot._get_maintenance_file()
                if file_rec:
                    vals['file_id'] = file_rec.id
        return super().create(vals_list)

    def unlink(self):
        for rec in self:
            if rec.exemption_state != 'inactive' and rec.maintenance_exemption_id.state != 'draft':
                raise ValidationError(_('You cannot delete record that is in active state!'))
        return super().unlink()


class MaintenanceExemptionHistory(models.Model):
    _name = 'maintenance.exemption.history'
    _description = 'Maintenance Exemption History'

    file_id = fields.Many2one('file', index=True)
    maintenance_exemption_id = fields.Many2one('maintenance.exemption.line')
    maintenance_exemption_batch_id = fields.Many2one('maintenance.exemption')
    product_id = fields.Many2one(
        'product.product', string='Charge Type', related='maintenance_exemption_batch_id.product_id'
    )
    exemption_type = fields.Selection(related='maintenance_exemption_id.exemption_type')
    exemption_nature = fields.Selection(related='maintenance_exemption_id.exemption_nature')
    exemption_percent = fields.Float(related='maintenance_exemption_id.exemption_percent')
    exemption_amount = fields.Float(related='maintenance_exemption_id.exemption_amount')
    from_date = fields.Date(related='maintenance_exemption_id.from_date')
    to_date = fields.Date(related='maintenance_exemption_id.to_date')
    exemption_state = fields.Selection(related='maintenance_exemption_id.exemption_state')
