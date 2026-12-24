import json
from odoo import fields, models, api
from odoo.exceptions import ValidationError


class UnitClassExt(models.Model):
    _inherit = 'unit.class'

    def _is_constructed_type(self):
        """True for House, Shop, ...; False for a plain Plot or no type.
        Same rule as file.is_constructed_unit."""
        return any(
            (uc.code or '').upper() != 'PT' and (uc.name or '').strip().lower() != 'plot'
            for uc in self
        )


class PlotInventoryExt(models.Model):
    _inherit = 'plot.inventory'

    has_approved_file = fields.Boolean(
        string='Has Approved File',
        compute='_compute_has_approved_file',
        search='_search_has_approved_file',
    )
    is_converted_unit = fields.Boolean(
        string='Is Converted Unit',
        compute='_compute_is_converted_unit',
        search='_search_is_converted_unit',
        help='The unit is no longer a plain Plot (House, Shop, ...).',
    )
    can_convert_type = fields.Boolean(
        string='Can Be Converted',
        compute='_compute_can_convert_type',
        search='_search_can_convert_type',
        help='Still a plain Plot with an approved file, and not on another open conversion.',
    )
    previous_unit_class_id = fields.Many2one(
        'unit.class',
        string='Previous Unit Type',
        readonly=True,
        copy=False,
        help='Stores the unit type before the last conversion (e.g. Plot when converted to House).',
    )

    def _compute_has_approved_file(self):
        for plot in self:
            file_rec = plot._get_maintenance_file()
            plot.has_approved_file = bool(file_rec and file_rec.file_status == 'approve')

    def _search_has_approved_file(self, operator, value):
        if operator in ('in', 'not in'):
            vals = set(value or ())
            if True in vals and False in vals:
                return [] if operator == 'in' else [('id', '=', 0)]
            want_true = (True in vals) if operator == 'in' else (True not in vals)
        elif operator in ('=', '!='):
            want_true = bool(value) if operator == '=' else not bool(value)
        else:
            return []
        approved_files = self.env['file'].sudo().search([('file_status', '=', 'approve')])
        plot_ids = set(approved_files.mapped('inventory_id').ids)
        unlinked = approved_files.filtered(lambda f: not f.inventory_id and f.unit_number and f.society_id)
        if unlinked:
            names = list(set(unlinked.mapped('unit_number')))
            soc_ids = list(set(unlinked.mapped('society_id').ids))
            pairs = {(f.unit_number, f.society_id.id) for f in unlinked}
            candidates = self.sudo().search([('name', 'in', names), ('society_id', 'in', soc_ids)])
            plot_ids.update(p.id for p in candidates if (p.name, p.society_id.id) in pairs)
        if not plot_ids:
            return [('id', '=', 0)] if want_true else []
        return [('id', 'in' if want_true else 'not in', list(plot_ids))]

    @api.model
    def _bool_search_domain(self, operator, value, domain):
        """Domain for `field operator value` on a boolean whose True records match `domain`."""
        values = set(value) if operator in ('in', 'not in') else {value}
        if operator not in ('in', 'not in', '=', '!='):
            return NotImplemented
        wanted = {bool(v) for v in values}
        if operator in ('not in', '!='):
            wanted = {True, False} - wanted
        if len(wanted) != 1:
            return [] if wanted else [('id', '=', 0)]
        ids = self.sudo().with_context(active_test=False).search(domain).ids
        return [('id', 'in' if True in wanted else 'not in', ids)]

    def _compute_is_converted_unit(self):
        for plot in self:
            unit_class = plot.unit_class_id or plot._get_maintenance_file().unit_class_id
            plot.is_converted_unit = unit_class._is_constructed_type()

    def _search_is_converted_unit(self, operator, value):
        classes = self.env['unit.class'].sudo().search([]).filtered(lambda c: c._is_constructed_type())
        # Plots without a type of their own take it from their file (also when
        # the file only carries the plot number as text).
        files = self.env['file'].sudo().search([
            ('unit_class_id', 'in', classes.ids), ('inventory_id', '=', False),
            ('unit_number', '!=', False), ('society_id', '!=', False),
        ])
        pairs = {(f.unit_number, f.society_id.id) for f in files}
        untyped = self.sudo().search([
            ('unit_class_id', '=', False), ('name', 'in', list({name for name, _soc in pairs})),
        ]).filtered(lambda p: (p.name, p.society_id.id) in pairs)
        return self._bool_search_domain(operator, value, [
            '|', ('unit_class_id', 'in', classes.ids), ('id', 'in', untyped.ids)])

    def _open_conversion_plots(self):
        requests = self.env['change.unit.type'].sudo().search([('state', 'in', ('draft', 'submit'))])
        return requests.inventory_id | requests.unit_change_typy_line_ids.inventory_id

    def _compute_can_convert_type(self):
        busy = self._open_conversion_plots()
        for plot in self:
            plot.can_convert_type = plot.has_approved_file and not plot.is_converted_unit and plot not in busy

    def _search_can_convert_type(self, operator, value):
        return self._bool_search_domain(operator, value, [
            ('has_approved_file', '=', True),
            ('is_converted_unit', '=', False),
            ('id', 'not in', self._open_conversion_plots().ids),
        ])

    def write(self, vals):
        old_classes = {}
        if 'unit_class_id' in vals:
            old_classes = {plot.id: plot.unit_class_id for plot in self}
        res = super().write(vals)
        if 'unit_class_id' in vals:
            new_uc_id = vals.get('unit_class_id')
            for plot in self:
                old_uc = old_classes.get(plot.id)
                if old_uc and old_uc.id != new_uc_id and 'previous_unit_class_id' not in vals:
                    super(PlotInventoryExt, plot).write({'previous_unit_class_id': old_uc.id})
                if not self.env.context.get('skip_file_unit_class_sync'):
                    file_rec = plot._get_maintenance_file()
                    if file_rec:
                        fvals = {}
                        if not file_rec.inventory_id:
                            fvals['inventory_id'] = plot.id
                        if file_rec.unit_class_id != plot.unit_class_id:
                            if file_rec.unit_class_id and file_rec.unit_class_id != plot.unit_class_id:
                                fvals['previous_unit_class_id'] = file_rec.unit_class_id.id
                            fvals['unit_class_id'] = plot.unit_class_id.id
                        if fvals:
                            file_rec.sudo().with_context(skip_file_unit_class_sync=True).write(fvals)
        return res

    def _get_maintenance_file(self):
        """Return the active file for this plot (falling back to unit_number + society)."""
        self.ensure_one()
        File = self.env['file'].sudo()
        # In an onchange the plot can be a virtual record: search with the real id.
        file = File.search([('inventory_id', '=', self._origin.id)], limit=1)
        if not file and self.name:
            file = File.search(
                [('inventory_id', '=', False), ('unit_number', '=', self.name), ('society_id', '=', self.society_id.id)],
                limit=1,
            )
        return file.with_env(self.env)

    @staticmethod
    def _current_month_payment_total(payments):
        today = fields.Date.today()
        return sum(
            payments.filtered(
                lambda p: p.date and p.date.month == today.month and p.date.year == today.year
            ).mapped('amount')
        )

    def _serialize_street_summary(self, street, other_data):
        plots = self.env['plot.inventory'].search([
            ('street_id', '=', street.id),
            ('unit_class_id.code', '=', 'HS' if 'True' in other_data else 'PLT'),
        ])
        file_count = 0
        if 'True' in other_data:
            files = self.env['file'].search([('inventory_id', 'in', plots.ids), ('state', '=', 'available')])
            for f in files:
                due = sum(self.env['account.move'].search([
                    ('file_ids', '=', f.id),
                    ('payment_state', '!=', 'paid'),
                    ('property_invoice_type', '=', 'maintenance_charges'),
                ]).mapped('amount_residual_signed'))
                if due > 0:
                    file_count += 1
        else:
            files = self.env['file'].search([('inventory_id', 'in', plots.ids)])
        amount = sum(self.env['account.move'].search([
            ('file_ids', 'in', files.ids),
            ('payment_state', '!=', 'paid'),
            ('property_invoice_type', '=', 'maintenance_charges'),
        ]).mapped('amount_residual_signed'))
        payments = self.env['multi.invoice.payment'].search([
            ('invoice_id.file_ids', 'in', files.ids),
            ('state', '=', 'posted'),
            ('invoice_id.property_invoice_type', '=', 'maintenance_charges'),
        ]).mapped('payment_id')
        return {
            'id': street.id,
            'name': street.name,
            'sector_id': street.sector_id.name,
            'total_street_receivable': amount,
            'total_street_amount_received': self._current_month_payment_total(payments),
            'total_plots': len(plots),
            'total_files': file_count if 'True' in other_data else len(files),
        }

    def _serialize_sector_summary(self, sector):
        plots = self.env['plot.inventory'].search([('sector_id', '=', sector.id), ('unit_class_id.code', '=', 'HS')])
        files = self.env['file'].search([('inventory_id', 'in', plots.ids), ('state', '=', 'available')])
        amount = sum(self.env['account.move'].search([
            ('file_ids', 'in', files.ids),
            ('payment_state', '!=', 'paid'),
            ('property_invoice_type', '=', 'maintenance_charges'),
        ]).mapped('amount_residual_signed'))
        payments = self.env['multi.invoice.payment'].search([
            ('invoice_id.file_ids', 'in', files.ids),
            ('state', '=', 'posted'),
            ('invoice_id.property_invoice_type', '=', 'maintenance_charges'),
        ]).mapped('payment_id')
        return {
            'sector_id': sector.id,
            'name': sector.name,
            'total_sector_receivable': amount,
            'total_sector_amount_received': self._current_month_payment_total(payments),
            'total_plots': len(plots),
            'total_files': len(files),
        }

    def _serialize_inventory_file(self, file):
        total_due = sum(self.env['account.move'].search([
            ('file_ids', '=', file.id),
            ('payment_state', '!=', 'paid'),
            ('property_invoice_type', '=', 'maintenance_charges'),
        ]).mapped('amount_residual_signed'))
        if total_due <= 0:
            return None
        return {
            'file_id': file.id,
            'street_id': file.street_id.display_name,
            'file_name': file.display_name,
            'plot_id': file.inventory_id.id,
            'inventory_id': file.inventory_id.name,
            'membership_id': file.membership_id.display_name,
            'sector_id': file.sector_id.display_name,
            'category_id': file.category_id.display_name,
            'unit_category_type_id': file.unit_category_type_id.display_name,
            'unit_class_id': file.unit_class_id.display_name,
            'size_id': file.size_id.display_name,
            'plot_status': (file.plot_state or '').replace('_', ' ').title(),
            'total_due_amount': total_due,
            'invoice_ids': self.env['account.move'].search_read(
                [
                    ('file_ids', '=', file.id),
                    ('payment_state', '!=', 'paid'),
                    ('property_invoice_type', '=', 'maintenance_charges'),
                ],
                ['id', 'name', 'invoice_date_due', 'amount_total_signed', 'amount_residual_signed', 'payment_state'],
            ),
        }

    @api.model
    def get_inventory_details(self, **kwargs):
        domain = kwargs['domain']
        limit = kwargs['limit']
        offset = kwargs['offset']
        records = self.env['plot.inventory'].search(domain, limit=limit, offset=offset)
        files = self.env['file'].search([('inventory_id', 'in', records.ids), ('state', '=', 'available')])
        data = []
        for file in files:
            item = self._serialize_inventory_file(file)
            if item:
                data.append(item)
        return data

    @api.model
    def get_invoices_and_files(self, **kwargs):
        user = kwargs['uid']
        invoices = self.env['account.move'].search([
            ('payment_state', '!=', 'paid'),
            ('file_ids.unit_class_id.name', '=', 'House'),
            ('file_ids.maintenance_recovery_agent_id', '=', user),
            ('property_invoice_type', '=', 'maintenance_charges'),
        ])
        data = []
        for rec in invoices:
            file = rec.file_ids[:1]
            total_due = sum(self.env['account.move'].search([
                ('file_ids', '=', file.id),
                ('file_ids.unit_class_id.name', '=', 'House'),
                ('file_ids.maintenance_recovery_agent_id', '=', user),
                ('payment_state', '!=', 'paid'),
                ('property_invoice_type', '=', 'maintenance_charges'),
            ]).mapped('amount_residual_signed'))
            if total_due > 0:
                data.append({
                    'file_id': file.id,
                    'street_id': file.street_id.display_name,
                    'street_db_id': file.street_id.id,
                    'file_name': file.display_name,
                    'plot_id': file.inventory_id.id,
                    'inventory_id': file.inventory_id.name,
                    'membership_id': file.membership_id.display_name,
                    'sector_id': file.sector_id.display_name,
                    'sector_db_id': file.sector_id.id,
                    'category_id': file.category_id.display_name,
                    'unit_category_type_id': file.unit_category_type_id.display_name,
                    'unit_class_id': file.unit_class_id.display_name,
                    'size_id': file.size_id.display_name,
                    'plot_status': (file.plot_state or '').replace('_', ' ').title(),
                    'total_due_amount': total_due,
                    'invoice_id': rec.id,
                    'invoice_number': rec.name,
                    'invoice_date_due': str(rec.invoice_date_due),
                    'amount_total_signed': rec.amount_total_signed,
                    'amount_residual_signed': rec.amount_residual_signed,
                    'payment_state': rec.payment_state,
                    'invoice_month': rec.invoice_date.strftime('%b-%Y') if rec.invoice_date else False,
                    'maintenance_agent': file.maintenance_recovery_agent_id.name,
                    'maintenance_agent_id': file.maintenance_recovery_agent_id.id,
                })
        return json.dumps(data) if data else json.dumps([])

    @api.model
    def get_invoice_query(self, **kwargs):
        user = int(kwargs['uid'])
        cr = self.env.cr
        cr.execute("""
            SELECT
                f.id AS file_id,
                st.name AS street_id,
                st.id AS street_db_id,
                f.name AS file_name,
                inv.id AS plot_id,
                inv.name AS inventory_id,
                rp.name AS membership_id,
                sec.name AS sector_id,
                sec.id AS sector_db_id,
                cat.name AS category_id,
                uct.name AS unit_category_type_id,
                uc.name AS unit_class_id,
                us.name AS size_id,
                am.id AS invoice_id,
                am.name AS invoice_number,
                CAST(am.invoice_date_due AS VARCHAR) AS invoice_date_due,
                am.amount_total_signed AS amount_total_signed,
                am.amount_residual_signed AS amount_residual_signed,
                am.payment_state AS payment_state,
                f.maintenance_recovery_agent_id AS maintenance_agent_id
            FROM file f
            INNER JOIN account_move am ON am.file_ids = f.id
            LEFT JOIN res_member rp ON f.membership_id = rp.id
            LEFT JOIN society s ON f.society_id = s.id
            LEFT JOIN society ph ON f.phase_id = ph.id
            LEFT JOIN sector sec ON f.sector_id = sec.id
            LEFT JOIN street st ON f.street_id = st.id
            LEFT JOIN plot_inventory inv ON f.inventory_id = inv.id
            LEFT JOIN plot_category cat ON f.category_id = cat.id
            LEFT JOIN unit_category_type uct ON f.unit_category_type_id = uct.id
            LEFT JOIN unit_size us ON inv.size_id = us.id
            LEFT JOIN unit_class uc ON f.unit_class_id = uc.id
            WHERE am.payment_state != 'paid'
              AND am.state = 'posted'
              AND am.property_invoice_type = 'maintenance_charges'
              AND (uc.code = 'HS' OR uc.name = 'House')
              AND f.maintenance_recovery_agent_id = %s
        """, (user,))
        return json.dumps(cr.dictfetchall())

    @api.model
    def search_inventory_details(self, **kwargs):
        name = kwargs['name']
        records = self.env['plot.inventory'].search([('name', '=', name)])
        file = self.env['file'].search([('inventory_id', 'in', records.ids), ('state', '=', 'available')], limit=1)
        if file:
            item = self._serialize_inventory_file(file)
            if item:
                return [item]
        return json.dumps({'error': 'No record found!'})

    @api.model
    def create_unit_type_request(self, **kwargs):
        record = self.env['unit.class'].browse(kwargs['data']['unit_class_id'])
        plot_id = kwargs['data'].get('plot_id') or self.id
        file = self.env['file'].search([('inventory_id', '=', plot_id)], limit=1)
        if not file:
            return json.dumps({'error': 'File not found for plot.', 'status': 400})
        if self.env['change.unit.type'].search([('file_id', '=', file.id), ('state', '!=', 'cancel')], limit=1):
            raise ValidationError('Record already exists against this plot.')
        unit_type_request = self.env['change.unit.type'].create({
            'from_app': True,
            'date': fields.Date.today(),
            'society_id': file.society_id.id,
            'phase_id': file.phase_id.id,
            'sector_id': file.sector_id.id,
            'file_id': file.id,
            'tracking_id': file.tracking_id,
            'street_id': file.street_id.id,
            'inventory_id': file.inventory_id.id,
            'membership_id': file.membership_id.id,
            'category_id': file.category_id.id,
            'unit_category_type_id': file.unit_category_type_id.id,
            'unit_class_id': file.unit_class_id.id,
            'new_unit_class_id': record.id,
            'size_id': file.size_id.id,
        })
        file.state = 'inprocess'
        if unit_type_request:
            return json.dumps({'Success': 'Unit Type Request created successfully', 'status': 200})
        return json.dumps({'error': 'No record created.', 'status': 400})

    @api.model
    def get_streets(self, **kwargs):
        records = self.env['street'].search(kwargs['domain'], limit=kwargs['limit'], offset=kwargs['offset'])
        return [self._serialize_street_summary(rec, kwargs['other_data']) for rec in records]

    @api.model
    def search_streets(self, **kwargs):
        street = self.env['street'].search([('name', '=', kwargs['name'])], limit=1)
        if street:
            return [self._serialize_street_summary(street, kwargs['other_data'])]
        return json.dumps({'error': 'No record found!'})

    @api.model
    def get_sector_data(self, **kwargs):
        limit = int(kwargs['limit']) if kwargs.get('limit') else 0
        offset = int(kwargs['offset']) if kwargs.get('offset') else 0
        records = self.env['sector'].search([('project_type', '=', 'housing_society')], limit=limit, offset=offset)
        return json.dumps([self._serialize_sector_summary(rec) for rec in records])

    @api.model
    def search_sector(self, **kwargs):
        sector = self.env['sector'].search(
            [('project_type', '=', 'housing_society'), ('name', '=', kwargs['name'])], limit=1
        )
        if sector:
            return self._serialize_sector_summary(sector)
        return json.dumps({'error': 'No record found!'})

    @api.model
    def get_unit_types(self):
        records = self.env['unit.class'].search([('project_type', '=', 'housing_society')])
        return json.dumps([{'id': r.id, 'name': r.name, 'code': r.code} for r in records])
