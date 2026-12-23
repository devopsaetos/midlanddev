from odoo import Command, fields, models, api, _
from odoo.exceptions import ValidationError


class MaintenanceExemptionWithdrawal(models.Model):
    _name = 'maintenance.exemption.withdrawal'
    _description = 'Maintenance Exemption Withdrawal'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _rec_name = 'withdrawal_batch_no'

    withdrawal_batch_no = fields.Char(default='New', readonly=True, copy=False, index=True)
    product_id = fields.Many2one(
        'product.product', string='Charge Type', domain=lambda self: self._product_domain(), required=True
    )
    withdrawal_line_ids = fields.One2many(
        'maintenance.exemption.withdrawal.line', 'maintenance_exemption_withdrawal_id', string='Withdrawal Lines'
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
            if vals.get('withdrawal_batch_no', 'New') == 'New':
                vals['withdrawal_batch_no'] = (
                    self.env['ir.sequence'].next_by_code('maintenance.exemption.withdrawal') or 'New'
                )
        return super().create(vals_list)

    def button_submit(self):
        for rec in self:
            if not rec.withdrawal_line_ids:
                raise ValidationError(_('Add at least one plot in the Lines tab.'))
            missing = rec.withdrawal_line_ids.filtered(lambda l: not l.maintenance_exemption_id)
            if missing:
                raise ValidationError(
                    _('Choose the exemption to withdraw on: %s')
                    % ', '.join(missing.mapped('inventory_id.display_name'))
                )
            rec.write({'state': 'submit_approve'})

    def button_approve(self):
        for rec in self:
            rec.write({'state': 'approved'})
            for line in rec.withdrawal_line_ids:
                if line.file_id:
                    line.file_id.exemption_withdrawal_history_ids = [Command.create({
                        'maintenance_exemption_withdrawal_id': line.id,
                        'withdrawal_batch_id': rec.id,
                    })]
                if line.maintenance_exemption_id:
                    line.maintenance_exemption_id.write({'exemption_state': 'inactive'})

    def button_cancel(self):
        self.write({'state': 'cancel'})


class MaintenanceExemptionWithdrawalLine(models.Model):
    _name = 'maintenance.exemption.withdrawal.line'
    _description = 'Maintenance Exemption Withdrawal Line'
    _rec_name = 'exemption_withdrawal_no'

    maintenance_exemption_withdrawal_id = fields.Many2one('maintenance.exemption.withdrawal', ondelete='cascade')
    exemption_withdrawal_no = fields.Char(default='New', readonly=True, copy=False)
    society_id = fields.Many2one('society', string='Society')
    phase_id = fields.Many2one('society', string='Phase')
    sector_id = fields.Many2one('sector', string='Sector')
    street_id = fields.Many2one('street', string='Street')
    category_id = fields.Many2one('plot.category', string='Category')
    unit_category_type_id = fields.Many2one('unit.category.type', string='Product')
    size_id = fields.Many2one('unit.size', string='Size')
    inventory_id = fields.Many2one('plot.inventory', string='Plot No', required=True)
    file_id = fields.Many2one('file')
    maintenance_exemption_id = fields.Many2one(
        'maintenance.exemption.line',
        string='Active Exemption',
        domain="['|', ('inventory_id', '=', inventory_id), ('file_id', '=', file_id), ('exemption_state', '=', 'active')]",
    )
    from_date = fields.Date(related='maintenance_exemption_id.from_date')
    to_date = fields.Date(related='maintenance_exemption_id.to_date')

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
            if vals.get('exemption_withdrawal_no', 'New') == 'New':
                vals['exemption_withdrawal_no'] = (
                    self.env['ir.sequence'].next_by_code('maintenance.exemption.withdrawal.line') or 'New'
                )
            if vals.get('inventory_id') and not vals.get('file_id'):
                plot = self.env['plot.inventory'].browse(vals['inventory_id'])
                file_rec = plot._get_maintenance_file()
                if file_rec:
                    vals['file_id'] = file_rec.id
        return super().create(vals_list)

    def unlink(self):
        for rec in self:
            if rec.maintenance_exemption_withdrawal_id.state != 'draft':
                raise ValidationError(_('You cannot delete record that is not in draft state!'))
        return super().unlink()


class MaintenanceExemptionWithdrawalHistory(models.Model):
    _name = 'maintenance.exemption.withdrawal.history'
    _description = 'Maintenance Exemption Withdrawal History'

    file_id = fields.Many2one('file', index=True)
    maintenance_exemption_withdrawal_id = fields.Many2one('maintenance.exemption.withdrawal.line')
    withdrawal_batch_id = fields.Many2one('maintenance.exemption.withdrawal')
    product_id = fields.Many2one(
        'product.product', string='Charge Type', related='withdrawal_batch_id.product_id'
    )
    from_date = fields.Date(related='maintenance_exemption_withdrawal_id.from_date')
    to_date = fields.Date(related='maintenance_exemption_withdrawal_id.to_date')
