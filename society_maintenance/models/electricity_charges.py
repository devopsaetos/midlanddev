# -*- coding: utf-8 -*-

import re
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .file_ext import METER_PHASES


def _uct_marla_area(uct):
    if uct.area_marla:
        return uct.area_marla
    text = uct.name or ''
    m = re.search(r'(\d+(?:\.\d+)?)\s*marla', text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    dims = re.search(r'(\d+(?:\.\d+)?)\s*[*xX]\s*(\d+(?:\.\d+)?)', text)
    if dims:
        return round(float(dims.group(1)) * float(dims.group(2)) / 225.0, 2)
    return 0.0


def _uct_is_commercial(uct):
    code = (uct.code or '').upper()
    name = (uct.name or '').lower()
    return code.startswith('CM') or 'comm' in name


class ElectricityCharges(models.Model):
    _name = 'electricity.charges'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Electricity Tariff Rules'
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
        'electricity.charges.line', 'electricity_charges_id', string='Charges', copy=True,
        default=lambda self: self._default_line_commands(),
    )

    @api.model
    def _default_line_vals(self):
        """Build default Electricity Charges rows from Real Estate Products (housing_society)."""
        Bill = self.env['maintenance.bill']
        single_rate = Bill._default_rate_for_phase('single')
        double_rate = Bill._default_rate_for_phase('double')
        PlotCat = self.env['plot.category'].sudo()
        rs = PlotCat.search([('code', '=', 'RS')], order='id asc', limit=1)
        cm = PlotCat.search([('code', '=', 'CM')], order='id asc', limit=1)
        products = self.env['unit.category.type'].sudo().search(
            [('project_type', '=', 'housing_society')]
        )
        rows = []
        for uct in products:
            area = _uct_marla_area(uct)
            if _uct_is_commercial(uct):
                if not cm:
                    continue
                for phase, rate in (('single', single_rate), ('double', double_rate)):
                    rows.append((1, 0 if phase == 'single' else 1, area, uct.name or '', {
                        'unit_category_type_id': uct.id,
                        'category_id': cm.id,
                        'meter_phase': phase,
                        'unit_rate': rate,
                    }))
            else:
                if not rs:
                    continue
                name_l = (uct.name or '').lower()
                is_double = area > 7.0 or 'haveli' in name_l
                phase = 'double' if is_double else 'single'
                rows.append((0, 1 if is_double else 0, area, uct.name or '', {
                    'unit_category_type_id': uct.id,
                    'category_id': rs.id,
                    'meter_phase': phase,
                    'unit_rate': double_rate if is_double else single_rate,
                }))
        rows.sort(key=lambda r: (r[0], r[1], r[2], r[3]))
        return [r[4] for r in rows]

    @api.model
    def _default_line_commands(self):
        return [(0, 0, vals) for vals in self._default_line_vals()]

    def action_load_default_lines(self):
        """Add any missing housing_society product rows into Charges."""
        for rec in self:
            existing = {
                (l.unit_category_type_id.id, l.category_id.code or l.category_id.id, l.meter_phase)
                for l in rec.line_ids
                if l.unit_category_type_id
            }
            commands = []
            for vals in rec._default_line_vals():
                cat = self.env['plot.category'].browse(vals['category_id'])
                key = (vals['unit_category_type_id'], cat.code or cat.id, vals['meter_phase'])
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
    def _rule_for(self, file_rec, meter_phase=False):
        """Return matching electricity.charges.line for (file_rec, meter_phase) or empty recordset."""
        if not file_rec or not file_rec.society_id or not file_rec.phase_id:
            return self.env['electricity.charges.line']
        area = file_rec._marla_area()
        cat = file_rec.category_id or file_rec.inventory_id.category_id
        uct = file_rec.unit_category_type_id or file_rec.inventory_id.unit_category_type_id
        phase = meter_phase or file_rec.meter_phase or file_rec._default_meter_phase() or 'single'

        domain = [
            ('electricity_charges_id.society_id', '=', file_rec.society_id.id),
            ('electricity_charges_id.phase_id', '=', file_rec.phase_id.id),
            ('meter_phase', '=', phase),
        ]
        lines = self.env['electricity.charges.line'].search(domain)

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
            (not l.electricity_charges_id.sector_ids or file_rec.sector_id in l.electricity_charges_id.sector_ids)
            and _cat_matches(l)
            and _size_matches(l)
        ))
        return matching.sorted(
            lambda l: (
                0 if l.electricity_charges_id.sector_ids else 1,
                0 if (l.unit_category_type_id and uct and l.unit_category_type_id == uct) else 1,
                0 if l.unit_category_type_id else 1,
                0 if l.category_id else 1,
                -l.id,
            )
        )[:1]


class ElectricityChargesLine(models.Model):
    _name = 'electricity.charges.line'
    _description = 'Electricity Tariff Line'
    _order = 'category_id, meter_phase, id'

    electricity_charges_id = fields.Many2one('electricity.charges', required=True, ondelete='cascade')
    unit_category_type_id = fields.Many2one(
        'unit.category.type', string='Product / Size',
        domain="[('project_type', '=', 'housing_society')]",
    )
    category_id = fields.Many2one('plot.category', string='Residential / Commercial', required=True)
    meter_phase = fields.Selection(
        METER_PHASES, string='Single / Double', required=True, default='single',
    )
    unit_rate = fields.Float(string='Price', digits=(16, 2), required=True, default=0.0)

    @api.onchange('unit_category_type_id')
    def _onchange_unit_category_type_id(self):
        if not self.unit_category_type_id:
            return
        area = _uct_marla_area(self.unit_category_type_id)
        PlotCat = self.env['plot.category'].sudo()
        if _uct_is_commercial(self.unit_category_type_id):
            cm = PlotCat.search([('code', '=', 'CM')], order='id asc', limit=1)
            if cm:
                self.category_id = cm
        else:
            rs = PlotCat.search([('code', '=', 'RS')], order='id asc', limit=1)
            if rs:
                self.category_id = rs
            name_l = (self.unit_category_type_id.name or '').lower()
            self.meter_phase = 'double' if (area > 7.0 or 'haveli' in name_l) else 'single'

    @api.constrains('unit_rate')
    def _check_values(self):
        for rec in self:
            if rec.unit_rate < 0:
                raise ValidationError(_('Price cannot be negative.'))
