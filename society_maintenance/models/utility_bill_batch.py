from dateutil.relativedelta import relativedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .maintenance_bill import DEFAULT_BANK, DEFAULT_NOTE


class UtilityBillBatch(models.Model):
    """Phase/Sector-wise bulk utility bill entry & one-click bill generation."""
    _name = 'utility.bill.batch'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Phase Utility Bill Batch'
    _order = 'bill_month desc, id desc'

    name = fields.Char(default=lambda self: _('New'), readonly=True, copy=False, index=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('generated', 'Bills Generated'),
        ('posted', 'Posted'),
    ], default='draft', required=True, tracking=True, copy=False)

    society_id = fields.Many2one(
        'society', string='Society', required=True, tracking=True,
        domain="[('is_society', '=', True)]",
    )
    phase_id = fields.Many2one(
        'society', string='Phase', tracking=True,
        domain="[('is_society', '!=', True), ('society_id', '=', society_id)]",
        help='Select a Phase belonging to the chosen Society.',
    )
    sector_id = fields.Many2one(
        'sector', string='Sector', tracking=True,
        domain="[('society_id', '=', society_id), ('phase_id', '=', phase_id)]",
        help='Optional: filter houses by a Sector of the chosen Society & Phase.',
    )
    houses_only = fields.Boolean(
        string='Constructed Units Only',
        default=True,
        help='Enable to load only constructed units (House, Shop, Apartment, etc.). Plain Plots are excluded.',
    )
    bill_month = fields.Date(
        required=True, tracking=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    due_date = fields.Date(
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1) + relativedelta(days=9),
    )
    journal_id = fields.Many2one(
        'account.journal', domain="[('type', '=', 'sale')]",
        default=lambda self: self.env['maintenance.bill']._default_journal_id(),
    )
    company_id = fields.Many2one('res.company', related='journal_id.company_id', store=True)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')

    utility_product_id = fields.Many2one(
        'product.product', required=True,
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
        default=lambda self: self.env['maintenance.charges']._get_maintenance_charges_product_id(),
    )
    default_utility_amount = fields.Monetary(
        string='Default Utility Charges',
        help='Optional fallback amount when a house has no matching Tariff Rule.',
    )
    surcharge_percent = fields.Float(string='Late Surcharge %', default=10.0)
    bank_note = fields.Char(string='Bank Account Line', default=DEFAULT_BANK)
    payment_note = fields.Text(default=DEFAULT_NOTE)

    line_ids = fields.One2many(
        'utility.bill.batch.line', 'batch_id', string='Houses', copy=False,
    )
    bill_count = fields.Integer(compute='_compute_totals')
    total_houses = fields.Integer(compute='_compute_totals')
    total_utility = fields.Monetary(compute='_compute_totals')
    total_arrears = fields.Monetary(compute='_compute_totals')
    total_due = fields.Monetary(compute='_compute_totals')
    existing_bill_count = fields.Integer(compute='_compute_existing_bill_info')
    existing_bill_notice = fields.Char(compute='_compute_existing_bill_info')
    existing_batch_id = fields.Many2one('utility.bill.batch', compute='_compute_existing_bill_info')

    @api.depends(
        'line_ids.utility_amount', 'line_ids.arrears',
        'line_ids.due_amount', 'line_ids.bill_id',
    )
    def _compute_totals(self):
        for rec in self:
            lines = rec.line_ids
            rec.total_houses = len(lines)
            rec.bill_count = len(lines.mapped('bill_id'))
            rec.total_utility = sum(lines.mapped('utility_amount'))
            rec.total_arrears = sum(lines.mapped('arrears'))
            rec.total_due = sum(lines.mapped('due_amount'))

    @api.onchange('society_id')
    def _onchange_society_id(self):
        if self.society_id:
            _company, journal = self.env['maintenance.bill.generate']._society_journal(self.society_id)
            if journal:
                self.journal_id = journal
            if self.phase_id and self.phase_id.society_id != self.society_id:
                self.phase_id = False
            if self.sector_id and self.sector_id.society_id != self.society_id:
                self.sector_id = False
        else:
            self.phase_id = False
            self.sector_id = False

    @api.onchange('phase_id')
    def _onchange_phase_id(self):
        if self.phase_id:
            if not self.society_id:
                self.society_id = self.phase_id.society_id
            if self.sector_id and self.sector_id.phase_id != self.phase_id:
                self.sector_id = False
        else:
            self.sector_id = False

    @api.onchange('sector_id', 'bill_month')
    def _onchange_sector_or_month(self):
        if self.bill_month:
            self.bill_month = fields.Date.to_date(self.bill_month).replace(day=1)
        if self.sector_id:
            if not self.society_id:
                self.society_id = self.sector_id.society_id
            if not self.phase_id:
                self.phase_id = self.sector_id.phase_id

    @api.onchange('houses_only')
    def _onchange_houses_only(self):
        """Filter/append lines in-place without destructive clear (prevents OWL isInEdition crash)."""
        if self.state != 'draft' or not self.society_id or not self.phase_id:
            return
        if self.houses_only:
            to_drop = self.line_ids.filtered(lambda l: not l.file_id.is_constructed_unit)
            if to_drop:
                self.line_ids = self.line_ids - to_drop
            return
        month = fields.Date.to_date(self.bill_month or fields.Date.context_today(self)).replace(day=1)
        files = self.env['file'].search(self._house_domain(), order='unit_number, id')
        present_file_ids = set(self.line_ids.mapped('file_id').ids)
        missing_files = files.filtered(lambda f: f.id not in present_file_ids)
        if not missing_files:
            return
        billed_file_ids = set(
            self.env['maintenance.bill'].search([
                ('file_id', 'in', missing_files.ids),
                ('bill_month', '=', month),
                ('state', '!=', 'cancel'),
                ('bill_type', 'in', ('utility', 'combined')),
            ]).mapped('file_id').ids
        )
        helper = self._helper_wizard(month)
        rules = helper._utility_rules()
        commands = []
        for file_rec in missing_files:
            if file_rec.id in billed_file_ids:
                continue
            charge_type, product, amount = helper._utility_values_for(file_rec, rules=rules)
            commands.append((0, 0, {
                'file_id': file_rec.id,
                'maintenance_charges_type_id': charge_type.id,
                'utility_product_id': product.id or self.utility_product_id.id,
                'utility_amount': amount,
                'arrears': file_rec._maintenance_arrears('utility', month),
            }))
        if commands:
            self.line_ids = commands

    @api.onchange('default_utility_amount')
    def _onchange_default_utility_amount(self):
        if not self.default_utility_amount:
            return
        for line in self.line_ids.filtered(lambda l: l.bill_state != 'posted' and not l.utility_amount):
            line.utility_amount = self.default_utility_amount

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if (
            'line_ids' in fields_list
            and not res.get('line_ids')
            and res.get('society_id')
            and res.get('phase_id')
        ):
            month = fields.Date.to_date(
                res.get('bill_month') or fields.Date.context_today(self)
            ).replace(day=1)
            domain = [
                ('society_id', '=', res['society_id']),
                ('phase_id', '=', res['phase_id']),
                ('membership_id', '!=', False),
            ]
            if res.get('sector_id'):
                domain.append(('sector_id', '=', res['sector_id']))
            if res.get('houses_only'):
                domain.append(('is_constructed_unit', '=', True))
            files = self.env['file'].search(domain, order='unit_number, id')
            if files:
                billed_ids = set(
                    self.env['maintenance.bill'].search([
                        ('file_id', 'in', files.ids),
                        ('bill_month', '=', month),
                        ('state', '!=', 'cancel'),
                        ('bill_type', 'in', ('utility', 'combined')),
                    ]).mapped('file_id').ids
                )
                helper = self.env['maintenance.bill.generate'].new({
                    'bill_type': 'utility',
                    'society_id': res['society_id'],
                    'phase_id': res['phase_id'],
                    'bill_month': month,
                    'due_date': res.get('due_date'),
                    'journal_id': res.get('journal_id'),
                    'utility_product_id': res.get('utility_product_id'),
                    'default_utility_amount': res.get('default_utility_amount') or 0.0,
                })
                rules = helper._utility_rules()
                commands = []
                for file_rec in files:
                    if file_rec.id in billed_ids:
                        continue
                    charge_type, product, amount = helper._utility_values_for(file_rec, rules=rules)
                    commands.append((0, 0, {
                        'file_id': file_rec.id,
                        'maintenance_charges_type_id': charge_type.id,
                        'utility_product_id': product.id or res.get('utility_product_id'),
                        'utility_amount': amount,
                        'arrears': file_rec._maintenance_arrears('utility', month),
                    }))
                if commands:
                    res['line_ids'] = commands
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('bill_month'):
                vals['bill_month'] = fields.Date.to_date(vals['bill_month']).replace(day=1)
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('utility.bill.batch') or _('New')
        records = super().create(vals_list)
        if not self.env.context.get('skip_auto_load_houses'):
            for rec in records:
                if rec.society_id and rec.phase_id and not rec.line_ids:
                    rec.with_context(skip_auto_load_houses=True)._load_house_lines(
                        raise_if_empty=False, reset_lines=True
                    )
        return records

    def write(self, vals):
        if vals.get('bill_month'):
            vals['bill_month'] = fields.Date.to_date(vals['bill_month']).replace(day=1)
        reload_fields = {'society_id', 'phase_id', 'sector_id', 'bill_month', 'houses_only'}
        check_reload = (
            not self.env.context.get('skip_auto_load_houses')
            and 'line_ids' not in vals
            and bool(reload_fields.intersection(vals))
        )
        changed_fields = reload_fields.intersection(vals) if check_reload else set()
        before = {
            rec.id: {f: rec[f] for f in changed_fields}
            for rec in self
        } if check_reload else {}
        res = super().write(vals)
        if check_reload:
            for rec in self.filtered(lambda r: r.state == 'draft' and r.society_id and r.phase_id):
                if any(rec[f] != before[rec.id][f] for f in changed_fields):
                    rec.with_context(skip_auto_load_houses=True)._load_house_lines(
                        raise_if_empty=False, reset_lines=True
                    )
        return res

    def unlink(self):
        if self.filtered(lambda r: r.state == 'posted'):
            raise UserError(_('Posted utility batches cannot be deleted.'))
        return super().unlink()

    def _house_domain(self):
        self.ensure_one()
        domain = [
            ('society_id', '=', self.society_id.id),
            ('membership_id', '!=', False),
        ]
        if self.houses_only:
            domain.append(('is_constructed_unit', '=', True))
        if self.phase_id:
            domain.append(('phase_id', '=', self.phase_id.id))
        if self.sector_id:
            domain.append(('sector_id', '=', self.sector_id.id))
        return domain

    def _existing_month_bills(self):
        self.ensure_one()
        if not self.society_id or not self.bill_month:
            return self.env['file'], self.env['maintenance.bill']
        month = fields.Date.to_date(self.bill_month).replace(day=1)
        files = self.env['file'].search(self._house_domain(), order='unit_number, id')
        if not files:
            return files, self.env['maintenance.bill']
        own_bill_ids = set(self.line_ids.mapped('bill_id').ids)
        bills = self.env['maintenance.bill'].search([
            ('file_id', 'in', files.ids),
            ('bill_month', '=', month),
            ('state', '!=', 'cancel'),
            ('bill_type', 'in', ('utility', 'combined')),
            ('id', 'not in', list(own_bill_ids)),
        ])
        return files, bills

    @api.depends(
        'society_id', 'phase_id', 'sector_id',
        'bill_month', 'houses_only', 'line_ids.bill_id', 'state',
    )
    def _compute_existing_bill_info(self):
        BatchLine = self.env['utility.bill.batch.line']
        for rec in self:
            rec.existing_bill_count = 0
            rec.existing_bill_notice = False
            rec.existing_batch_id = False
            if rec.state == 'posted' or not rec.society_id or not rec.bill_month:
                continue
            files, bills = rec._existing_month_bills()
            if not bills:
                continue
            month = fields.Date.to_date(rec.bill_month).replace(day=1)
            draft_cnt = len(bills.filtered(lambda b: b.state == 'draft'))
            posted_cnt = len(bills.filtered(lambda b: b.state == 'posted'))
            batches = BatchLine.search([('bill_id', 'in', bills.ids)]).mapped('batch_id')
            sample = ', '.join(bills.mapped('name')[:3])
            label = _('constructed house(s)') if rec.houses_only else _('house(s)/file(s)')
            msg = _(
                '%(billed)s of %(total)s %(label)s already have a Utility bill for %(month)s '
                '(%(draft)s Draft, %(posted)s Posted; e.g. %(sample)s).',
                billed=len(bills), total=len(files), label=label,
                month=month.strftime('%b %Y'), draft=draft_cnt, posted=posted_cnt, sample=sample,
            )
            if batches:
                msg += ' ' + _('Batch: %s.') % ', '.join(batches.mapped('name')[:3])
            rec.existing_bill_count = len(bills)
            rec.existing_bill_notice = msg
            if len(batches) == 1:
                rec.existing_batch_id = batches[0]

    def _sync_draft_bills(self, recompute_arrears=False):
        """Ensure linked draft maintenance.bills match the batch line amounts & live arrears."""
        for rec in self:
            month = fields.Date.to_date(rec.bill_month or fields.Date.context_today(rec)).replace(day=1)
            for line in rec.line_ids.filtered(lambda l: l.bill_id and l.bill_id.state == 'draft'):
                if recompute_arrears:
                    live_arrears = line.file_id._maintenance_arrears('utility', month)
                    if line.arrears != live_arrears:
                        line.arrears = live_arrears
                line.bill_id.write({
                    'utility_amount': line.utility_amount,
                    'arrears_utility': line.arrears,
                    'utility_product_id': line.utility_product_id.id or rec.utility_product_id.id,
                    'maintenance_charges_type_id': line.maintenance_charges_type_id.id,
                    'due_date': rec.due_date,
                    'surcharge_percent': rec.surcharge_percent,
                    'bank_note': rec.bank_note,
                    'payment_note': rec.payment_note,
                })

    def action_view_existing_bills(self):
        self.ensure_one()
        _files, bills = self._existing_month_bills()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Existing Utility Bills (%s)', fields.Date.to_date(self.bill_month).strftime('%b %Y')),
            'res_model': 'maintenance.bill',
            'view_mode': 'list,form',
            'domain': [('id', 'in', bills.ids)],
            'views': [
                (self.env.ref('society_maintenance.maintenance_bill_list_utility').id, 'list'),
                (self.env.ref('society_maintenance.maintenance_bill_form').id, 'form'),
            ],
            'context': {'default_bill_type': 'utility'},
        }

    def action_open_existing_batch(self):
        self.ensure_one()
        if not self.existing_batch_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'utility.bill.batch',
            'res_id': self.existing_batch_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _helper_wizard(self, month):
        self.ensure_one()
        return self.env['maintenance.bill.generate'].new({
            'bill_type': 'utility',
            'society_id': self.society_id.id,
            'phase_id': self.phase_id.id,
            'bill_month': month,
            'due_date': self.due_date,
            'journal_id': self.journal_id.id,
            'utility_product_id': self.utility_product_id.id,
            'default_utility_amount': self.default_utility_amount,
        })

    def _load_house_lines(self, raise_if_empty=True, reset_lines=False):
        """Populate house lines for the selected Society/Phase/Sector with Tariff Rule amounts & arrears."""
        Bill = self.env['maintenance.bill']
        for rec in self:
            if not rec.society_id:
                if raise_if_empty:
                    raise UserError(_('Select a Society first.'))
                continue
            month = fields.Date.to_date(rec.bill_month or fields.Date.context_today(rec)).replace(day=1)
            if rec.bill_month != month:
                rec.with_context(skip_auto_load_houses=True).bill_month = month
            files = self.env['file'].search(rec._house_domain(), order='unit_number, id')
            if not files:
                if raise_if_empty:
                    raise UserError(_('No houses/files with a member found for the selected Society / Phase / Sector.'))
                rec.line_ids = [(5, 0, 0)]
                continue

            own_bill_ids = set(rec.line_ids.mapped('bill_id').ids)
            existing_bills = {
                b.file_id.id: b for b in Bill.search([
                    ('file_id', 'in', files.ids),
                    ('bill_month', '=', month),
                    ('state', '!=', 'cancel'),
                    ('bill_type', 'in', ('utility', 'combined')),
                ])
            }
            existing_lines = {} if reset_lines else {l.file_id.id: l for l in rec.line_ids}
            helper = rec._helper_wizard(month)
            rules = helper._utility_rules()

            commands = [(5, 0, 0)] if reset_lines else []
            loaded_count = 0
            for file_rec in files:
                bill = existing_bills.get(file_rec.id)
                line = existing_lines.get(file_rec.id)
                if bill and bill.id not in own_bill_ids:
                    if line and not reset_lines:
                        commands.append((2, line.id))
                    continue

                loaded_count += 1
                charge_type, product, amount = helper._utility_values_for(file_rec, rules=rules)
                arrears = file_rec._maintenance_arrears('utility', month)
                if line and not reset_lines and line.utility_amount:
                    final_amount = line.utility_amount
                elif bill and bill.utility_amount:
                    final_amount = bill.utility_amount
                else:
                    final_amount = amount
                vals = {
                    'file_id': file_rec.id,
                    'maintenance_charges_type_id': (
                        (line.maintenance_charges_type_id.id if line and line.maintenance_charges_type_id else False)
                        or (bill.maintenance_charges_type_id.id if bill and bill.maintenance_charges_type_id else False)
                        or charge_type.id
                    ),
                    'utility_product_id': product.id or rec.utility_product_id.id,
                    'utility_amount': final_amount,
                    'arrears': arrears,
                    'bill_id': bill.id if bill else False,
                }
                if bill and bill.state == 'draft' and bill.id in own_bill_ids:
                    bill.write({
                        'utility_amount': final_amount,
                        'arrears_utility': arrears,
                    })
                if line and not reset_lines:
                    commands.append((1, line.id, vals))
                else:
                    commands.append((0, 0, vals))

            if not loaded_count and raise_if_empty:
                skipped = len(existing_bills)
                if skipped:
                    draft_cnt = sum(1 for b in existing_bills.values() if b.state == 'draft')
                    posted_cnt = sum(1 for b in existing_bills.values() if b.state == 'posted')
                    batches = self.env['utility.bill.batch.line'].search([
                        ('bill_id', 'in', [b.id for b in existing_bills.values()]),
                    ]).mapped('batch_id')
                    batch_txt = _(' Batch: %s.') % ', '.join(batches.mapped('name')[:3]) if batches else ''
                    raise UserError(
                        _('All %(cnt)s house(s)/file(s) already have a utility bill for %(month)s '
                          '(%(draft)s Draft, %(posted)s Posted).%(batch)s') % {
                            'cnt': skipped,
                            'month': month.strftime('%b %Y'),
                            'draft': draft_cnt,
                            'posted': posted_cnt,
                            'batch': batch_txt,
                        }
                    )
                raise UserError(
                    _('All houses/files in this Society / Phase / Sector already have a utility bill for %s.')
                    % month.strftime('%b %Y')
                )

            if not reset_lines:
                stale = rec.line_ids.filtered(lambda l: l.file_id not in files)
                for line in stale:
                    commands.append((2, line.id))
            rec.line_ids = commands

    def action_load_houses(self):
        self._load_house_lines(raise_if_empty=True, reset_lines=False)
        return True

    def action_generate_bills(self):
        """Create/update Draft utility bills for all batch lines with Utility Charges > 0."""
        Bill = self.env['maintenance.bill']
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('Click "Load Houses" first to load the houses of this Society / Phase.'))
            if not rec.journal_id or rec.journal_id.type != 'sale':
                raise UserError(_('Pick a Sales journal first.'))
            if not rec.utility_product_id:
                raise UserError(_('Select the Utility Product first.'))

            month = fields.Date.to_date(rec.bill_month).replace(day=1)
            if rec.bill_month != month:
                rec.with_context(skip_auto_load_houses=True).bill_month = month

            target_lines = rec.line_ids.filtered(lambda l: l.utility_amount > 0 or l.bill_id)
            if not target_lines:
                raise UserError(
                    _('Enter Utility Charges (> 0) for at least one house (or configure Tariff Rules) before clicking Generate Bills.')
                )

            existing_bills = {
                b.file_id.id: b for b in Bill.search([
                    ('file_id', 'in', target_lines.mapped('file_id').ids),
                    ('bill_month', '=', month),
                    ('state', '!=', 'cancel'),
                    ('bill_type', 'in', ('utility', 'combined')),
                ])
            }

            to_create = []
            create_lines = []
            for line in target_lines:
                bill = line.bill_id or existing_bills.get(line.file_id.id)
                if bill and bill.state == 'posted':
                    line.bill_id = bill
                    continue

                vals = {
                    'bill_type': 'utility',
                    'file_id': line.file_id.id,
                    'society_id': line.file_id.society_id.id,
                    'phase_id': line.file_id.phase_id.id,
                    'sector_id': line.file_id.sector_id.id,
                    'bill_month': month,
                    'due_date': rec.due_date,
                    'journal_id': rec.journal_id.id,
                    'utility_product_id': line.utility_product_id.id or rec.utility_product_id.id,
                    'maintenance_charges_type_id': line.maintenance_charges_type_id.id,
                    'utility_amount': line.utility_amount,
                    'arrears_utility': line.arrears,
                    'surcharge_percent': rec.surcharge_percent,
                    'bank_note': rec.bank_note,
                    'payment_note': rec.payment_note,
                }
                if bill and bill.state == 'draft':
                    bill.write(vals)
                    line.bill_id = bill
                elif not bill and line.utility_amount > 0:
                    to_create.append(vals)
                    create_lines.append(line)

            if to_create:
                created = Bill.create(to_create)
                for line, bill in zip(create_lines, created):
                    line.bill_id = bill

            bills = rec.line_ids.mapped('bill_id')
            if bills and all(b.state == 'posted' for b in bills):
                rec.state = 'posted'
            elif bills:
                rec.state = 'generated'
        return True

    def action_post_bills(self):
        for rec in self:
            rec._sync_draft_bills(recompute_arrears=True)
            drafts = rec.line_ids.mapped('bill_id').filtered(lambda b: b.state == 'draft')
            if not drafts:
                raise UserError(_('No Draft bills in this batch to post. Click Generate Bills first.'))
            drafts.action_post()
            rec.state = 'posted'
        return True

    def action_reset_draft(self):
        self.write({'state': 'draft'})
        return True

    def action_print_bills(self):
        self.ensure_one()
        bills = self.line_ids.mapped('bill_id').filtered(lambda b: b.state != 'cancel')
        if not bills:
            raise UserError(_('Generate bills first before printing.'))
        return bills.action_print()

    def action_view_bills(self):
        self.ensure_one()
        bills = self.line_ids.mapped('bill_id')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Utility Bills (%s)', self.name),
            'res_model': 'maintenance.bill',
            'view_mode': 'list,form',
            'domain': [('id', 'in', bills.ids)],
            'views': [
                (self.env.ref('society_maintenance.maintenance_bill_list_utility').id, 'list'),
                (self.env.ref('society_maintenance.maintenance_bill_form').id, 'form'),
            ],
            'context': {'default_bill_type': 'utility'},
        }


class UtilityBillBatchLine(models.Model):
    _name = 'utility.bill.batch.line'
    _description = 'Utility Bill Batch Line'
    _order = 'unit_number, id'

    batch_id = fields.Many2one('utility.bill.batch', required=True, ondelete='cascade', index=True)
    currency_id = fields.Many2one('res.currency', related='batch_id.currency_id')
    file_id = fields.Many2one('file', string='House / File', required=True, index=True)
    unit_number = fields.Char(related='file_id.unit_number', store=True, string='Plot / House')
    member_name = fields.Char(related='file_id.membership_id.name', string='Member')
    unit_category_type_id = fields.Many2one(
        'unit.category.type', related='file_id.unit_category_type_id', string='Product', readonly=True,
    )
    phase_id = fields.Many2one('society', related='file_id.phase_id', string='Phase')
    sector_id = fields.Many2one('sector', related='file_id.sector_id', string='Sector')
    maintenance_charges_type_id = fields.Many2one('maintenance.charges.type', string='Charge Type')
    utility_product_id = fields.Many2one(
        'product.product',
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
    )
    utility_amount = fields.Monetary(string='Utility Charges')
    arrears = fields.Monetary(string='Arrears')
    due_amount = fields.Monetary(compute='_compute_line_amounts', store=True, string='Due Amount')

    bill_id = fields.Many2one('maintenance.bill', string='Bill', readonly=True, copy=False)
    bill_state = fields.Selection(related='bill_id.state', string='Bill Status')

    @api.onchange('maintenance_charges_type_id')
    def _onchange_charge_type(self):
        if not self.maintenance_charges_type_id:
            return
        lines = self.maintenance_charges_type_id.maintenance_charges_type_line_ids
        product = self.utility_product_id or self.batch_id.utility_product_id
        charge = lines.filtered(lambda l: l.product_id == product)[:1] or lines[:1]
        if charge:
            self.utility_product_id = charge.product_id
            self.utility_amount = charge.amount

    @api.depends('utility_amount', 'arrears')
    def _compute_line_amounts(self):
        for rec in self:
            rec.due_amount = rec.utility_amount + rec.arrears
