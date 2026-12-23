from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .electricity_charges import _uct_is_commercial, _uct_marla_area


class UtilityCharges(models.Model):
    _name = 'utility.charges'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Maintenance / Utility Charges Rules'
    _order = 'society_id, phase_id, id desc'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    society_id = fields.Many2one(
        'society', string='Society', required=True, tracking=True,
        domain="[('is_society', '=', True)]",
    )
    phase_id = fields.Many2one(
        'society', string='Phase', required=True, tracking=True,
        domain="[('is_society', '!=', True), ('society_id', '=', society_id)]",
    )
    sector_ids = fields.Many2many(
        'sector', string='Sector',
        domain="[('society_id', '=', society_id), ('phase_id', '=', phase_id)]",
        help='Leave empty to apply this rule to all sectors of the selected Phase.',
    )
    company_id = fields.Many2one(
        'res.company', related='society_id.company_id', store=True,
    )
    line_ids = fields.One2many(
        'utility.charges.line', 'utility_charges_id', string='Charges', copy=True,
        default=lambda self: self._default_line_commands(),
    )

    @api.model
    def _default_line_vals(self):
        """Build default Maintenance Charges rows from Real Estate Products (housing_society)."""
        PlotCat = self.env['plot.category'].sudo()
        rs = PlotCat.search([('code', '=', 'RS')], order='id asc', limit=1)
        cm = PlotCat.search([('code', '=', 'CM')], order='id asc', limit=1)
        products = self.env['unit.category.type'].sudo().search(
            [('project_type', '=', 'housing_society')]
        )
        rows = []
        for uct in products:
            area = _uct_marla_area(uct)
            is_cm = _uct_is_commercial(uct)
            cat = cm if is_cm else rs
            if not cat:
                continue
            rows.append((1 if is_cm else 0, area, uct.name or '', {
                'unit_category_type_id': uct.id,
                'category_id': cat.id,
                'amount': 0.0,
            }))
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        return [r[3] for r in rows]

    @api.model
    def _default_line_commands(self):
        return [(0, 0, vals) for vals in self._default_line_vals()]

    def action_load_default_lines(self):
        """Add any missing housing_society product rows into Charges."""
        for rec in self:
            existing = {
                (l.unit_category_type_id.id, l.category_id.code or l.category_id.id)
                for l in rec.line_ids
                if l.unit_category_type_id
            }
            commands = []
            for vals in rec._default_line_vals():
                cat = self.env['plot.category'].browse(vals['category_id'])
                key = (vals['unit_category_type_id'], cat.code or cat.id)
                if key not in existing:
                    commands.append((0, 0, vals))
            if commands:
                rec.line_ids = commands
        return True

    @api.depends('society_id', 'phase_id', 'sector_ids')
    def _compute_name(self):
        for rec in self:
            if rec.name and rec.name != _('New'):
                continue
            parts = [p for p in (rec.society_id.name, rec.phase_id.name) if p]
            if rec.sector_ids:
                parts.append(', '.join(rec.sector_ids.mapped('name')))
            rec.name = ' / '.join(parts) or _('New')

    @api.onchange('society_id')
    def _onchange_society_id(self):
        if self.society_id:
            if self.phase_id and self.phase_id.society_id != self.society_id:
                self.phase_id = False
            self.sector_ids = self.sector_ids.filtered(lambda s: s.society_id == self.society_id)
        else:
            self.phase_id = False
            self.sector_ids = False

    @api.onchange('phase_id')
    def _onchange_phase_id(self):
        if self.phase_id:
            if not self.society_id:
                self.society_id = self.phase_id.society_id
            self.sector_ids = self.sector_ids.filtered(lambda s: s.phase_id == self.phase_id)
        else:
            self.sector_ids = False

    @api.model
    def _rule_for(self, file_rec):
        """Return matching utility.charges.line for file_rec or empty recordset."""
        if not file_rec or not file_rec.society_id or not file_rec.phase_id:
            return self.env['utility.charges.line']
        area = file_rec._marla_area()
        cat = file_rec.category_id or file_rec.inventory_id.category_id
        uct = file_rec.unit_category_type_id or file_rec.inventory_id.unit_category_type_id

        domain = [
            ('utility_charges_id.society_id', '=', file_rec.society_id.id),
            ('utility_charges_id.phase_id', '=', file_rec.phase_id.id),
        ]
        lines = self.env['utility.charges.line'].search(domain)

        def _cat_matches(line):
            if not line.category_id:
                return True
            if line.category_id == cat:
                return True
            return bool(cat and line.category_id.code and line.category_id.code == cat.code)

        def _size_matches(line):
            if not line.unit_category_type_id:
                return True
            if uct and line.unit_category_type_id == uct:
                return True
            if area:
                return abs(_uct_marla_area(line.unit_category_type_id) - area) < 0.05
            return False

        matching = lines.filtered(lambda l: (
            (not l.utility_charges_id.sector_ids or file_rec.sector_id in l.utility_charges_id.sector_ids)
            and _cat_matches(l)
            and _size_matches(l)
        ))
        return matching.sorted(
            lambda l: (
                0 if l.utility_charges_id.sector_ids else 1,
                0 if (l.unit_category_type_id and uct and l.unit_category_type_id == uct) else 1,
                0 if l.unit_category_type_id else 1,
                0 if l.category_id else 1,
                -l.id,
            )
        )[:1]


class UtilityChargesLine(models.Model):
    _name = 'utility.charges.line'
    _description = 'Maintenance / Utility Charges Line'
    _order = 'category_id, id'

    utility_charges_id = fields.Many2one('utility.charges', required=True, ondelete='cascade')
    unit_category_type_id = fields.Many2one(
        'unit.category.type', string='Product / Size',
        domain="[('project_type', '=', 'housing_society')]",
    )
    category_id = fields.Many2one('plot.category', string='Residential / Commercial', required=True)
    amount = fields.Float(string='Price', digits=(16, 2), required=True, default=0.0)

    @api.onchange('unit_category_type_id')
    def _onchange_unit_category_type_id(self):
        if not self.unit_category_type_id:
            return
        PlotCat = self.env['plot.category'].sudo()
        code = 'CM' if _uct_is_commercial(self.unit_category_type_id) else 'RS'
        cat = PlotCat.search([('code', '=', code)], order='id asc', limit=1)
        if cat:
            self.category_id = cat

    @api.constrains('amount')
    def _check_values(self):
        for rec in self:
            if rec.amount < 0:
                raise ValidationError(_('Price cannot be negative.'))
