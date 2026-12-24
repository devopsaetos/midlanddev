import re
from odoo import api, fields, models, _
from odoo.fields import Domain

METER_PHASES = [
    ('single', 'Single Phase'),
    ('double', 'Double Phase'),
]


class FileExt(models.Model):
    _inherit = 'file'

    maintenance_history_ids = fields.One2many('maintenance.charges.history', 'file_id')
    maintenance_recovery_agent_id = fields.Many2one(
        'res.users', string='Recovery Agent', domain="[('maintenance_recovery_agent', '=', True)]"
    )
    service_charge = fields.Boolean(string='Service charge', default=False)
    assumption = fields.Boolean(string='Assumption', default=False)
    exemption = fields.Boolean(string='Exemption', default=False)

    meter_no = fields.Char('Meter No')
    opening_meter_reading = fields.Float('Opening Meter Reading', digits=(16, 0))
    meter_phase = fields.Selection(
        METER_PHASES, string='Meter Phase',
        compute='_compute_meter_phase', store=True, readonly=False,
        help='Residential 1-7 Marla: Single Phase; 8+ Marla: Double Phase. Commercial 1-10 Marla: Single or Double.',
    )
    is_house = fields.Boolean(
        string='Is Constructed House',
        compute='_compute_is_house',
        store=True,
    )
    is_constructed_unit = fields.Boolean(
        string='Is Constructed Unit',
        compute='_compute_is_house',
        store=True,
        help='True when unit type is House, Shop, Apartment, or any non-Plot constructed type.',
    )
    previous_unit_class_id = fields.Many2one(
        'unit.class',
        string='Previous Unit Type',
        readonly=True,
        copy=False,
        tracking=True,
        help='Stores the unit type before the last Plot/Unit conversion (e.g. Plot when converted to House).',
    )

    maintenance_exemption_history_ids = fields.One2many('maintenance.exemption.history', 'file_id')
    exemption_withdrawal_history_ids = fields.One2many('maintenance.exemption.withdrawal.history', 'file_id')

    maintenance_bill_count = fields.Integer(compute='_compute_maintenance_bill_count')

    def _marla_area(self):
        self.ensure_one()
        uct = self.unit_category_type_id or self.inventory_id.unit_category_type_id
        if uct.area_marla:
            return uct.area_marla
        for text in (uct.name, self.inventory_id.sudo().size_id.name):
            if not text:
                continue
            m = re.search(r'(\d+(?:\.\d+)?)\s*marla', text, re.IGNORECASE)
            if m:
                return float(m.group(1))
            dims = re.search(r'(\d+(?:\.\d+)?)\s*[*xX]\s*(\d+(?:\.\d+)?)', text)
            if dims:
                return round(float(dims.group(1)) * float(dims.group(2)) / 225.0, 2)
        return 0.0

    def _is_commercial_category(self):
        self.ensure_one()
        cat = self.category_id or self.inventory_id.category_id
        return bool(cat and (cat.code == 'CM' or 'comm' in (cat.name or '').lower()))

    def _default_meter_phase(self):
        self.ensure_one()
        marla = self._marla_area()
        if not marla:
            return False
        if self._is_commercial_category():
            return 'single' if marla <= 10.0 else False
        return 'single' if marla <= 7.0 else 'double'

    @api.depends(
        'category_id', 'category_id.code', 'category_id.name',
        'unit_category_type_id', 'unit_category_type_id.area_marla', 'unit_category_type_id.name',
        'inventory_id.category_id', 'inventory_id.unit_category_type_id', 'inventory_id.size_id',
    )
    def _compute_meter_phase(self):
        for rec in self:
            rec.meter_phase = rec._default_meter_phase()

    @api.depends(
        'unit_class_id', 'unit_class_id.code', 'unit_class_id.name',
        'inventory_id', 'inventory_id.unit_class_id',
        'inventory_id.unit_class_id.code', 'inventory_id.unit_class_id.name',
    )
    def _compute_is_house(self):
        for rec in self:
            classes = rec.unit_class_id | rec.inventory_id.unit_class_id
            rec.is_house = any(uc.code == 'HS' or uc.name == 'House' for uc in classes)
            rec.is_constructed_unit = any(
                (uc.code or '').upper() != 'PT' and (uc.name or '').strip().lower() != 'plot'
                for uc in classes
            )

    @api.model
    def _sync_house_flags_from_plots(self):
        """Ensure maintenance files linked to House plots carry matching inventory_id & unit_class_id."""
        house_plots = self.env['plot.inventory'].sudo().search([
            '|', ('unit_class_id.code', '=', 'HS'), ('unit_class_id.name', '=', 'House'),
        ])
        for plot in house_plots:
            file_rec = plot._get_maintenance_file()
            if not file_rec:
                continue
            vals = {}
            if not file_rec.inventory_id:
                vals['inventory_id'] = plot.id
            if file_rec.unit_class_id != plot.unit_class_id:
                vals['unit_class_id'] = plot.unit_class_id.id
            if vals:
                file_rec.sudo().with_context(skip_file_unit_class_sync=True).write(vals)

    def _compute_maintenance_bill_count(self):
        counts = dict(
            self.env['maintenance.bill']._read_group(
                [('file_id', 'in', self.ids), ('state', '=', 'posted')],
                ['file_id'],
                ['__count'],
            )
        )
        for rec in self:
            rec.maintenance_bill_count = counts.get(rec, 0)

    def action_view_maintenance_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Monthly Bills'),
            'res_model': 'maintenance.bill',
            'view_mode': 'list,form',
            'domain': [('file_id', '=', self.id), ('state', '=', 'posted')],
            'context': {'default_file_id': self.id},
        }

    @api.depends_context('show_unit_number')
    def _marla_area(self):
        self.ensure_one()
        uct = self.unit_category_type_id or self.inventory_id.unit_category_type_id
        if uct.area_marla:
            return uct.area_marla
        for text in (uct.name, self.inventory_id.sudo().size_id.name):
            if not text:
                continue
            m = re.search(r'(\d+(?:\.\d+)?)\s*marla', text, re.IGNORECASE)
            if m:
                return float(m.group(1))
            dims = re.search(r'(\d+(?:\.\d+)?)\s*[*xX]\s*(\d+(?:\.\d+)?)', text)
            if dims:
                return round(float(dims.group(1)) * float(dims.group(2)) / 225.0, 2)
        return 0.0

    def _is_commercial_category(self):
        self.ensure_one()
        cat = self.category_id or self.inventory_id.category_id
        return bool(cat and (cat.code == 'CM' or 'comm' in (cat.name or '').lower()))

    def _default_meter_phase(self):
        self.ensure_one()
        marla = self._marla_area()
        if not marla:
            return False
        if self._is_commercial_category():
            return 'single' if marla <= 10.0 else False
        return 'single' if marla <= 7.0 else 'double'

    @api.depends(
        'category_id', 'category_id.code', 'category_id.name',
        'unit_category_type_id', 'unit_category_type_id.area_marla', 'unit_category_type_id.name',
        'inventory_id.category_id', 'inventory_id.unit_category_type_id', 'inventory_id.size_id',
    )
    def _compute_meter_phase(self):
        for rec in self:
            rec.meter_phase = rec._default_meter_phase()

    @api.depends('unit_number', 'membership_id')
    def _compute_display_name(self):
        if not self.env.context.get('show_unit_number'):
            return super()._compute_display_name()
        for rec in self:
            rec.display_name = ' - '.join(filter(None, [rec.unit_number, rec.membership_id.name]))

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if self.env.context.get('show_unit_number') and value and operator in ('ilike', 'like', '=ilike', '='):
            domain = Domain.OR([domain, Domain('unit_number', operator, value)])
        return domain

    def _maintenance_arrears(self, charge_type, before_date):
        """Outstanding amount of one charge type ('utility' / 'electricity') before a date.

        Imported Excel history stores a running balance (only the latest imported row counts);
        posted invoice rows count via their live residual."""
        self.ensure_one()
        history = self.maintenance_history_ids.filtered(
            lambda h: h.charge_type == charge_type and h.date and h.date < before_date
        )
        imported = history.filtered(lambda h: not h.invoice_id).sorted(lambda h: (h.date, h.id))
        opening = imported[-1].residual if imported else 0.0
        billed = history.filtered(lambda h: h.invoice_id and h.invoice_id.state == 'posted')
        return opening + sum(billed.mapped('residual'))
