import re
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

MARLA_SIZES = [
    ('2.8', '2.8 Marla'),
    ('3', '3 Marla'),
    ('3.5', '3.5 Marla'),
    ('4', '4 Marla'),
    ('4.5', '4.5 Marla'),
    ('5', '5 Marla'),
    ('5.33', '5.33 Marla'),
    ('6', '6 Marla'),
    ('7', '7 Marla'),
    ('10', '10 Marla'),
    ('17.6', '17.6 Marla'),
]
MARLA_VALUES = {k: float(k) for k, _label in MARLA_SIZES}


class ChangeUnitType(models.Model):
    _name = 'change.unit.type'
    _description = 'Change Unit Type'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']

    state = fields.Selection([
        ('draft', 'Draft'),
        ('submit', 'Submitted'),
        ('approve', 'Approved'),
        ('cancel', 'Cancelled'),
    ], default='draft', tracking=True)

    name = fields.Char(
        'Sequence Number', required=True, copy=False, index=True, readonly=True, default=lambda self: _('New')
    )
    date = fields.Date(default=fields.Date.context_today)
    tracking_id = fields.Char()
    file_id = fields.Many2one('file', string='File No')
    membership_id = fields.Many2one('res.member', string='Member No')
    society_id = fields.Many2one('society', 'Society', domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one(
        'society', 'Phase', domain="[('is_society', '!=', True), ('society_id', '=', society_id)]"
    )
    sector_id = fields.Many2one(
        'sector', readonly=False, domain="[('society_id', '=', society_id), ('phase_id', '=', phase_id)]"
    )
    street_id = fields.Many2one('street', readonly=False, domain="[('sector_id', '=', sector_id)]")

    inventory_id = fields.Many2one('plot.inventory', 'Plot No.')
    category_id = fields.Many2one(
        'plot.category', store=True, string='Category', related='inventory_id.category_id', readonly=False
    )
    size_id = fields.Many2one('unit.size', 'Size', related='inventory_id.size_id', store=True)
    unit_category_type_id = fields.Many2one(
        'unit.category.type', related='inventory_id.unit_category_type_id', store=True
    )
    unit_class_id = fields.Many2one('unit.class', related='inventory_id.unit_class_id', store=True, tracking=True)
    previous_unit_class_id = fields.Many2one(
        'unit.class', string='Previous Type', readonly=True, copy=False, tracking=True,
        help='Snapshot of the unit type before conversion (e.g. Plot before converting to House).',
    )
    new_unit_class_id = fields.Many2one('unit.class', string='Select Type', tracking=True)
    unit_change_typy_line_ids = fields.One2many(
        'change.unit.type.lines', 'unit_change_type_id', string='Change Type'
    )

    selected_inventory_ids = fields.Many2many(
        'plot.inventory', compute='_compute_selected_inventory_ids',
        help='Plots already on this request; the Plot No. list leaves them out.',
    )

    unit_numbers = fields.Char('Unit Nos', compute='_compute_line_summary', store=True)
    file_numbers = fields.Char('File Nos', compute='_compute_line_summary', store=True)
    member_names = fields.Char('Members', compute='_compute_line_summary', store=True)
    category_names = fields.Char('Categories', compute='_compute_line_summary', store=True)
    product_names = fields.Char('Products', compute='_compute_line_summary', store=True)
    size_names = fields.Char('Sizes', compute='_compute_line_summary', store=True)
    type_names = fields.Char('Types', compute='_compute_line_summary', store=True)
    new_type_names = fields.Char('New Types', compute='_compute_line_summary', store=True)

    from_app = fields.Boolean()
    submit_app = fields.Boolean(default=False)
    approved_app = fields.Boolean(default=False)

    @api.depends('unit_change_typy_line_ids.inventory_id')
    def _compute_selected_inventory_ids(self):
        for rec in self:
            rec.selected_inventory_ids = rec.unit_change_typy_line_ids.inventory_id

    def _available_plots_domain(self):
        self.ensure_one()
        domain = [('can_convert_type', '=', True), ('id', 'not in', self.selected_inventory_ids.ids)]
        for name in ('society_id', 'phase_id', 'sector_id', 'street_id'):
            if self[name]:
                domain.append((name, '=', self[name].id))
        return domain

    def action_select_plots(self):
        self.ensure_one()
        if self.state != 'draft':
            raise ValidationError(_('Plots can only be added while the conversion is in Draft.'))
        return self.env['select.conversion.plots']._open_for(self)

    def _check_conversion_lines(self):
        """Requests saved before the duplicate check existed are caught here."""
        for rec in self:
            rec.unit_change_typy_line_ids._check_plot_once()
            same = rec.unit_change_typy_line_ids.filtered(
                lambda l: l.new_unit_class_id and l.inventory_id.unit_class_id == l.new_unit_class_id)
            if same:
                raise ValidationError(_(
                    'Already converted to the selected type, remove from the list: %s',
                    ', '.join(same.mapped('inventory_id.name'))))

    @api.depends(
        'inventory_id', 'file_id', 'membership_id', 'category_id', 'unit_category_type_id', 'size_id',
        'unit_class_id', 'previous_unit_class_id', 'new_unit_class_id',
        'unit_change_typy_line_ids.inventory_id', 'unit_change_typy_line_ids.file_id',
        'unit_change_typy_line_ids.membership_id', 'unit_change_typy_line_ids.category_id',
        'unit_change_typy_line_ids.unit_category_type_id', 'unit_change_typy_line_ids.size_id',
        'unit_change_typy_line_ids.unit_class_id', 'unit_change_typy_line_ids.previous_unit_class_id',
        'unit_change_typy_line_ids.new_unit_class_id',
    )
    def _compute_line_summary(self):
        for rec in self:
            src = rec.unit_change_typy_line_ids or rec

            def names(field):
                return ', '.join(dict.fromkeys(n for n in src.mapped(lambda r: r[field].display_name) if n)) or False

            rec.unit_numbers = names('inventory_id')
            rec.file_numbers = names('file_id')
            rec.member_names = names('membership_id')
            rec.category_names = names('category_id')
            rec.product_names = names('unit_category_type_id')
            rec.size_names = names('size_id')
            prev_names = [
                (r.previous_unit_class_id or r.unit_class_id).display_name
                for r in src
                if (r.previous_unit_class_id or r.unit_class_id)
            ]
            rec.type_names = ', '.join(dict.fromkeys(prev_names)) or False
            rec.new_type_names = names('new_unit_class_id')

    @api.onchange('society_id', 'phase_id', 'sector_id', 'street_id')
    def _phase_domain(self):
        return {
            'domain': {
                'phase_id': [('is_society', '!=', True), ('society_id', '=', self.society_id.id)],
                'sector_id': [('society_id', '=', self.society_id.id), ('phase_id', '=', self.phase_id.id)],
                'street_id': [('sector_id', '=', self.sector_id.id)],
                'inventory_id': [('street_id', '=', self.street_id.id), ('has_approved_file', '=', True)],
            }
        }

    @api.onchange('society_id')
    def _onchange_society_id(self):
        if self.society_id and self.phase_id.society_id != self.society_id:
            self.phase_id = False
            self.sector_id = False
            self.street_id = False
        elif not self.society_id:
            self.phase_id = False
            self.sector_id = False
            self.street_id = False

    @api.onchange('phase_id')
    def _onchange_phase_id(self):
        if self.phase_id:
            if not self.society_id:
                self.society_id = self.phase_id.society_id
            if self.sector_id and self.sector_id.phase_id != self.phase_id:
                self.sector_id = False
                self.street_id = False
        else:
            self.sector_id = False
            self.street_id = False

    @api.onchange('sector_id')
    def _onchange_sector_id(self):
        if self.sector_id:
            if not self.society_id:
                self.society_id = self.sector_id.society_id
            if not self.phase_id:
                self.phase_id = self.sector_id.phase_id
            if self.street_id and self.street_id.sector_id != self.sector_id:
                self.street_id = False
        else:
            self.street_id = False

    @api.model
    def _sync_marla_areas(self):
        """Ensure standard Marla unit.category.type records carry numeric area_marla and backfill line files."""
        UCT = self.env['unit.category.type'].sudo()
        for key, val in MARLA_VALUES.items():
            label = f'{key} Marla'
            rec = UCT.search(['|', ('name', '=ilike', label), ('area_marla', '=', val)], limit=1)
            if rec:
                if rec.area_marla != val:
                    rec.area_marla = val
            else:
                # code is required on unit.category.type; same pattern as existing records (5M, 3.5M)
                UCT.create({'name': label, 'code': f'{key}M', 'area_marla': val, 'project_type': 'housing_society'})
        for line in self.env['change.unit.type.lines'].sudo().search([('inventory_id', '!=', False)]):
            vals = {}
            if not line.file_id:
                file_rec = line.inventory_id._get_maintenance_file()
                if file_rec:
                    vals.update({
                        'file_id': file_rec.id,
                        'membership_id': file_rec.membership_id.id,
                        'tracking_id': file_rec.tracking_id,
                    })
            if vals:
                line.write(vals)

    @api.onchange('inventory_id')
    def _onchange_inventory(self):
        if self.inventory_id:
            file = self.inventory_id._get_maintenance_file()
            self.file_id = file.id
            self.membership_id = file.membership_id.id
            self.tracking_id = file.tracking_id
            prev_uc = self.inventory_id.unit_class_id or file.unit_class_id
            if prev_uc:
                self.previous_unit_class_id = prev_uc.id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('change.unit.type') or _('New')
            if not vals.get('previous_unit_class_id'):
                if vals.get('inventory_id'):
                    plot = self.env['plot.inventory'].browse(vals['inventory_id'])
                    if plot.unit_class_id:
                        vals['previous_unit_class_id'] = plot.unit_class_id.id
                elif vals.get('file_id'):
                    file_rec = self.env['file'].browse(vals['file_id'])
                    if file_rec.unit_class_id:
                        vals['previous_unit_class_id'] = file_rec.unit_class_id.id
        return super().create(vals_list)

    def _snapshot_previous_types(self):
        for rec in self:
            if not rec.previous_unit_class_id:
                prev = (
                    (rec.inventory_id.unit_class_id if rec.inventory_id else False)
                    or (rec.file_id.unit_class_id if rec.file_id else False)
                    or rec.unit_class_id
                )
                if prev:
                    rec.previous_unit_class_id = prev.id
            for line in rec.unit_change_typy_line_ids:
                if not line.previous_unit_class_id:
                    target_file = line.file_id or (
                        line.inventory_id._get_maintenance_file() if line.inventory_id else self.env['file']
                    )
                    prev = (
                        (line.inventory_id.unit_class_id if line.inventory_id else False)
                        or (target_file.unit_class_id if target_file else False)
                        or line.unit_class_id
                    )
                    if prev:
                        line.previous_unit_class_id = prev.id

    def button_submit(self):
        self._check_conversion_lines()
        for rec in self:
            rec._snapshot_previous_types()
            rec.submit_app = True
            rec.state = 'submit'

    def button_approve(self):
        self._check_conversion_lines()
        for rec in self:
            rec._snapshot_previous_types()
            approved_notes = []
            if rec.unit_change_typy_line_ids:
                missing = rec.unit_change_typy_line_ids.filtered(lambda l: not l.new_unit_class_id)
                if missing:
                    raise ValidationError(
                        _('Choose the new type (Select Type) for: %s')
                        % ', '.join(missing.mapped('inventory_id.name'))
                    )
                for line in rec.unit_change_typy_line_ids:
                    target_file = line.file_id or (
                        line.inventory_id._get_maintenance_file() if line.inventory_id else self.env['file']
                    )
                    prev_uc = (
                        line.previous_unit_class_id
                        or (line.inventory_id.unit_class_id if line.inventory_id else False)
                        or (target_file.unit_class_id if target_file else False)
                        or line.unit_class_id
                    )
                    if prev_uc and line.previous_unit_class_id != prev_uc:
                        line.previous_unit_class_id = prev_uc.id
                    if target_file:
                        fvals = {'unit_class_id': line.new_unit_class_id.id, 'state': 'available'}
                        if prev_uc and prev_uc.id != line.new_unit_class_id.id:
                            fvals['previous_unit_class_id'] = prev_uc.id
                        if line.inventory_id and not target_file.inventory_id:
                            fvals['inventory_id'] = line.inventory_id.id
                        target_file.with_context(skip_file_unit_class_sync=True).write(fvals)
                    if line.inventory_id:
                        pvals = {'unit_class_id': line.new_unit_class_id.id}
                        if prev_uc and prev_uc.id != line.new_unit_class_id.id:
                            pvals['previous_unit_class_id'] = prev_uc.id
                        line.inventory_id.with_context(skip_file_unit_class_sync=True).write(pvals)
                    unit_label = line.inventory_id.name or (target_file.unit_number if target_file else '-')
                    approved_notes.append(
                        _('%(unit)s: %(old)s → %(new)s',
                          unit=unit_label,
                          old=prev_uc.name if prev_uc else '-',
                          new=line.new_unit_class_id.name)
                    )
            elif rec.from_app and rec.new_unit_class_id and (rec.file_id or rec.inventory_id):
                target_file = rec.file_id or (
                    rec.inventory_id._get_maintenance_file() if rec.inventory_id else self.env['file']
                )
                prev_uc = (
                    rec.previous_unit_class_id
                    or (rec.inventory_id.unit_class_id if rec.inventory_id else False)
                    or (target_file.unit_class_id if target_file else False)
                    or rec.unit_class_id
                )
                if prev_uc and rec.previous_unit_class_id != prev_uc:
                    rec.previous_unit_class_id = prev_uc.id
                if target_file:
                    fvals = {'unit_class_id': rec.new_unit_class_id.id, 'state': 'available'}
                    if prev_uc and prev_uc.id != rec.new_unit_class_id.id:
                        fvals['previous_unit_class_id'] = prev_uc.id
                    if rec.inventory_id and not target_file.inventory_id:
                        fvals['inventory_id'] = rec.inventory_id.id
                    target_file.with_context(skip_file_unit_class_sync=True).write(fvals)
                if rec.inventory_id:
                    pvals = {'unit_class_id': rec.new_unit_class_id.id}
                    if prev_uc and prev_uc.id != rec.new_unit_class_id.id:
                        pvals['previous_unit_class_id'] = prev_uc.id
                    rec.inventory_id.with_context(skip_file_unit_class_sync=True).write(pvals)
                unit_label = rec.inventory_id.name or (target_file.unit_number if target_file else '-')
                approved_notes.append(
                    _('%(unit)s: %(old)s → %(new)s',
                      unit=unit_label,
                      old=prev_uc.name if prev_uc else '-',
                      new=rec.new_unit_class_id.name)
                )
            else:
                raise ValidationError(_('Add at least one plot in File Details before approving.'))
            rec.approved_app = True
            rec.state = 'approve'
            if approved_notes:
                rec.message_post(body=_('Unit type conversion approved: %s', ', '.join(approved_notes)))

    def button_cancel(self):
        self.write({'state': 'cancel'})

    def unlink(self):
        for rec in self:
            if rec.state == 'approve':
                raise ValidationError(_('You cannot delete record when it is approved!'))
        return super().unlink()


class ChangeUnitTypeLines(models.Model):
    _name = 'change.unit.type.lines'
    _description = 'Change Unit Type Lines'

    inventory_id = fields.Many2one('plot.inventory', 'Plot No.')
    category_id = fields.Many2one(
        'plot.category', store=True, string='Category', related='inventory_id.category_id', readonly=False
    )
    size_id = fields.Many2one('unit.size', 'Dimensions', related='inventory_id.size_id', store=True)
    unit_category_type_id = fields.Many2one(
        'unit.category.type', related='inventory_id.unit_category_type_id', store=True, readonly=False
    )
    marla_size = fields.Selection(
        MARLA_SIZES, string='Size (Marla)', compute='_compute_marla_size', inverse='_inverse_marla_size', store=True
    )
    unit_class_id = fields.Many2one('unit.class', related='inventory_id.unit_class_id', store=True)
    previous_unit_class_id = fields.Many2one(
        'unit.class', string='Previous Type', readonly=True, copy=False,
        help='Snapshot of the unit type before conversion (e.g. Plot before converting to House).',
    )
    tracking_id = fields.Char()
    file_id = fields.Many2one('file', string='File No')
    membership_id = fields.Many2one('res.member', string='Member No')
    new_unit_class_id = fields.Many2one('unit.class', string='Select Type')
    unit_change_type_id = fields.Many2one('change.unit.type', string='Unit Change Type', ondelete='cascade')

    @api.constrains('inventory_id', 'unit_change_type_id')
    def _check_plot_once(self):
        for request in self.unit_change_type_id.filtered(lambda r: r.state in ('draft', 'submit')):
            plots = request.unit_change_typy_line_ids.inventory_id
            for plot in plots:
                if len(request.unit_change_typy_line_ids.filtered(lambda l: l.inventory_id == plot)) > 1:
                    raise ValidationError(_('Plot %s is added more than once. Keep only one line.', plot.name))
            other = self.sudo().search([
                ('inventory_id', 'in', plots.ids),
                ('unit_change_type_id', '!=', request.id),
                ('unit_change_type_id.state', 'in', ('draft', 'submit')),
            ], limit=1)
            if other:
                raise ValidationError(_(
                    'Plot %(plot)s is already on conversion %(request)s, which is not approved yet.',
                    plot=other.inventory_id.name, request=other.unit_change_type_id.name))

    @staticmethod
    def _marla_key_from_uct(uct):
        if not uct:
            return False
        if uct.area_marla:
            key = f'{uct.area_marla:g}'
            if key in MARLA_VALUES:
                return key
        m = re.search(r'(\d+(?:\.\d+)?)\s*marla', uct.name or '', re.IGNORECASE)
        if m:
            key = f'{float(m.group(1)):g}'
            if key in MARLA_VALUES:
                return key
        return False

    @api.depends('unit_category_type_id', 'inventory_id.unit_category_type_id', 'file_id.unit_category_type_id')
    def _compute_marla_size(self):
        for rec in self:
            rec.marla_size = (
                rec._marla_key_from_uct(rec.unit_category_type_id)
                or rec._marla_key_from_uct(rec.file_id.unit_category_type_id)
            )

    def _inverse_marla_size(self):
        UCT = self.env['unit.category.type'].sudo()
        for rec in self:
            if not rec.marla_size:
                continue
            val = MARLA_VALUES[rec.marla_size]
            uct = UCT.search(['|', ('area_marla', '=', val), ('name', '=ilike', f'{rec.marla_size} Marla')], limit=1)
            if uct:
                rec.unit_category_type_id = uct.id

    def _fill_file_vals(self, vals):
        if vals.get('inventory_id'):
            plot = self.env['plot.inventory'].browse(vals['inventory_id'])
            if not vals.get('previous_unit_class_id') and plot.unit_class_id:
                vals['previous_unit_class_id'] = plot.unit_class_id.id
            if not vals.get('file_id'):
                file_rec = plot._get_maintenance_file()
                if file_rec:
                    vals['file_id'] = file_rec.id
                    vals.setdefault('membership_id', file_rec.membership_id.id)
                    vals.setdefault('tracking_id', file_rec.tracking_id)
                    if not vals.get('previous_unit_class_id') and file_rec.unit_class_id:
                        vals['previous_unit_class_id'] = file_rec.unit_class_id.id
        elif vals.get('file_id') and not vals.get('previous_unit_class_id'):
            file_rec = self.env['file'].browse(vals['file_id'])
            if file_rec.unit_class_id:
                vals['previous_unit_class_id'] = file_rec.unit_class_id.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._fill_file_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('inventory_id') and 'file_id' not in vals:
            self._fill_file_vals(vals)
        return super().write(vals)

    @api.onchange('inventory_id', 'unit_change_type_id')
    def _check_domain(self):
        parent = self.unit_change_type_id
        inv_domain = [('has_approved_file', '=', True)]
        if parent.society_id:
            inv_domain.append(('society_id', '=', parent.society_id.id))
        if parent.phase_id:
            inv_domain.append(('phase_id', '=', parent.phase_id.id))
        if parent.sector_id:
            inv_domain.append(('sector_id', '=', parent.sector_id.id))
        if parent.street_id:
            inv_domain.append(('street_id', '=', parent.street_id.id))
        return {'domain': {'inventory_id': inv_domain}}

    @api.onchange('inventory_id')
    def _inventory_data(self):
        for record in self:
            if record.inventory_id:
                file = record.inventory_id._get_maintenance_file()
                record.file_id = file.id
                record.membership_id = file.membership_id.id
                record.tracking_id = file.tracking_id
                prev_uc = record.inventory_id.unit_class_id or file.unit_class_id
                if prev_uc:
                    record.previous_unit_class_id = prev_uc.id
                if not record.unit_category_type_id and file.unit_category_type_id:
                    record.unit_category_type_id = file.unit_category_type_id.id
