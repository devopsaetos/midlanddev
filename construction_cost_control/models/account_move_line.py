# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .task_cost_sheet import CATEGORIES

BILL_TYPES = ('in_invoice', 'in_refund')
# Misc journal entries (move_type 'entry') whose lines carry a Cost Sheet + Cost Category
# also count as Actual Cost - every category, material included (old site material that
# never went through stock). Only the expense (debit) lines are meant to carry the links.
ENTRY_TYPE = 'entry'
# locked once the bill is posted (Reset to Draft unlocks them again)
LINE_LINK_FIELDS = ('task_cost_sheet_id', 'construction_project_id', 'construction_stage_id', 'construction_task_id',
                    'construction_category')


class AccountMoveLine(models.Model):
    _name = 'account.move.line'
    _inherit = ['account.move.line', 'construction.link.mixin']

    # payment status of the bill, shown on the Project Cost Sheet's Labour / Overhead tabs
    cc_payment_state = fields.Selection(related='move_id.payment_state', string='Payment')

    # Cost category a bill line posts to on its Cost Sheet. Labour / Overhead always count
    # as Actual Cost; Material counts when the company takes material actuals from bills
    # (otherwise it reaches the Cost Sheet when it is consumed at site).
    construction_category = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Cost Category', compute='_compute_construction_category', store=True, readonly=False,
        precompute=True)
    task_cost_sheet_id = fields.Many2one(
        domain="[('project_id', '=?', construction_project_id), ('task_id', '=?', construction_task_id), "
               "('company_id', 'in', [company_id, False])]")
    construction_project_id = fields.Many2one(
        'project.project', string='Construction Project', index='btree_not_null', check_company=True)
    construction_task_id = fields.Many2one(
        'project.task', string='Construction Task', index='btree_not_null', check_company=True)
    construction_stage_id = fields.Many2one(
        'project.task.type', string='Stage', index='btree_not_null',
        domain="[('project_ids', 'in', construction_project_id)] if construction_project_id else []")
    # categories the line's Cost Sheet uses (has lines or a budget for); empty = all
    cc_allowed_categories = fields.Char(compute='_compute_cc_allowed_categories')
    # ── budget info for the line's Cost Sheet + Category (company currency) ──
    cc_budget_amount = fields.Monetary(
        string='Budget', compute='_compute_cc_budget_info', currency_field='company_currency_id')
    cc_billed_amount = fields.Monetary(
        string='Already Billed', compute='_compute_cc_budget_info', currency_field='company_currency_id',
        help='Posted vendor bills (less refunds) and Misc journal entries on this Cost Sheet and Category, '
             'other than this bill.')
    # what was left before this bill (the Confirm budget check compares the bill against it)
    cc_available_amount = fields.Monetary(
        string='Available', compute='_compute_cc_budget_info', currency_field='company_currency_id',
        help='Budget less the posted vendor bills and Misc journal entries on this Cost Sheet and Category, '
             'other than this bill.')
    cc_remaining_amount = fields.Monetary(
        string='Remaining', compute='_compute_cc_budget_info', currency_field='company_currency_id',
        help='Budget left on this Cost Sheet and Category after this bill: Budget - Already Billed - '
             'this bill\'s lines of the same Cost Sheet and Category.')

    @api.model
    def _cc_not_landed_cost_domain(self):
        """Lines that are not Landed Cost: a bill line with "Landed Cost" ticked goes into the stock
        value of the material through the Landed Cost and reaches the Cost Sheet when that material
        is consumed - so it never counts again from the bill. Only the tick decides: a landed cost
        product (e.g. Transportation of Material) billed straight to CWIP without the tick is a
        real project cost and stays on the Cost Sheet."""
        return [('is_landed_costs_line', '=', False)]

    def _cc_is_landed_cost(self):
        self.ensure_one()
        return bool(self.is_landed_costs_line)

    def _cc_is_bill_line(self):
        self.ensure_one()
        return self.display_type == 'product' and self.move_id.move_type in BILL_TYPES

    def _cc_material_via_stock(self):
        """A Material bill line whose product is tracked in stock: it reaches the Cost Sheet
        when consumed at site (unless the company takes material from bills). Other material
        (sand, sirki ... never received into stock) only ever counts from the bill."""
        self.ensure_one()
        return bool(self.product_id.is_storable)

    def _cc_cost_item(self):
        """The Cost Sheet line (material / labour) or overhead line this bill line bills."""
        self.ensure_one()
        return self.task_cost_overhead_id or self.task_cost_line_id

    # ── computes ───────────────────────────────────────────────────────────────

    @api.depends('task_cost_sheet_id', 'task_cost_line_id', 'task_cost_overhead_id', 'product_id')
    def _compute_construction_category(self):
        for line in self:
            if not line.task_cost_sheet_id:
                line.construction_category = False
            elif line.product_id:
                # from the product type: goods = Material, services = Labour
                line.construction_category = line.product_id._cc_guess_category(line.company_id)
            elif line.task_cost_overhead_id:
                line.construction_category = 'overhead'
            elif line.task_cost_line_id:
                line.construction_category = 'labour' if line.task_cost_line_id.labour_task_cost_sheet_id else 'material'
            else:
                line.construction_category = line.construction_category

    @api.depends('task_cost_sheet_id')
    def _compute_cc_allowed_categories(self):
        for line in self:
            line.cc_allowed_categories = ','.join(line.task_cost_sheet_id.sudo()._cc_used_categories())

    @api.depends('task_cost_sheet_id', 'construction_category', 'move_id',
                 'move_id.invoice_line_ids.balance', 'move_id.invoice_line_ids.task_cost_sheet_id',
                 'move_id.invoice_line_ids.construction_category')
    def _compute_cc_budget_info(self):
        lines = self.filtered(lambda l: l.task_cost_sheet_id and l.construction_category)
        billed = defaultdict(float)
        if lines:
            groups = self.env['account.move.line'].sudo()._read_group([
                ('task_cost_sheet_id', 'in', lines.task_cost_sheet_id.ids),
                ('parent_state', '=', 'posted'),
                # Misc journal entries on the Cost Sheet use up the budget too
                ('move_id.move_type', 'in', BILL_TYPES + (ENTRY_TYPE,)),
                ('move_id.cc_consumption_entry', '=', False),
                ('display_type', '=', 'product'),
            ] + self._cc_not_landed_cost_domain(),
                ['task_cost_sheet_id', 'construction_category', 'move_id'], ['balance:sum'])
            for sheet, category, move, balance in groups:
                billed[sheet.id, category] += balance
                billed[sheet.id, category, move.id] += balance
        for line in self:
            if line not in lines:
                line.cc_budget_amount = line.cc_billed_amount = 0.0
                line.cc_available_amount = line.cc_remaining_amount = 0.0
                continue
            # bill users need not have access to Cost Sheets / Task Budgets to see the figures
            sheet, category = line.task_cost_sheet_id.sudo(), line.construction_category
            budget = sheet['budget_%s' % category]
            # this bill's own posted lines are not "already billed" for it
            done = billed[sheet.id, category] - billed[sheet.id, category, line.move_id._origin.id]
            # this bill's lines of the same Cost Sheet + Category, saved or still being edited
            this_bill = sum(line.move_id.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.task_cost_sheet_id == line.task_cost_sheet_id
                and l.construction_category == category and not l._cc_is_landed_cost()).mapped('balance'))
            line.cc_budget_amount = budget
            line.cc_billed_amount = done
            line.cc_available_amount = budget - done
            line.cc_remaining_amount = budget - done - this_bill

    # Fill Label / Unit / Price / Account from the picked Cost Sheet line. Done in the
    # computes (not only onchange) so imports and the API get the same values.

    def _cc_draft_bill_lines_with_item(self):
        return self.filtered(lambda l: l.parent_state == 'draft' and l._cc_is_bill_line() and l._cc_cost_item())

    @api.depends('task_cost_line_id', 'task_cost_overhead_id')
    def _compute_name(self):
        super()._compute_name()
        for line in self._cc_draft_bill_lines_with_item():
            item = line._cc_cost_item()
            if item.description or item.product_id:
                line.name = item.description or item.product_id.display_name

    @api.depends('task_cost_line_id', 'task_cost_overhead_id')
    def _compute_product_uom_id(self):
        super()._compute_product_uom_id()
        for line in self._cc_draft_bill_lines_with_item():
            item = line._cc_cost_item()
            if item.uom_id and (not line.product_id or item.product_id == line.product_id):
                line.product_uom_id = item.uom_id

    @api.depends('task_cost_line_id', 'task_cost_overhead_id')
    def _compute_price_unit(self):
        super()._compute_price_unit()
        for line in self._cc_draft_bill_lines_with_item():
            if line.is_imported:
                continue
            item = line._cc_cost_item()
            # budget rate: material/labour unit price, overhead value per unit
            if item._name == 'task.cost.overhead':
                rate = item.over_head_value / (item.quantity or 1.0)
            else:
                rate = item.unit_price
            company = line.move_id.company_id
            line.price_unit = company.currency_id._convert(
                rate, line.move_id.currency_id or company.currency_id, company,
                line.move_id.invoice_date or line.move_id.date or fields.Date.context_today(line))

    def _compute_account_id(self):
        super()._compute_account_id()
        for line in self.filtered(lambda l: l.construction_category and l.parent_state == 'draft'
                                  and l._cc_is_bill_line()):
            account = line._cc_category_account()
            if account:
                line.account_id = account

    def _cc_category_account(self):
        self.ensure_one()
        if not self.construction_category:
            return self.env['account.account']
        return self.company_id['construction_%s_account_id' % self.construction_category]

    @api.depends('construction_project_id')
    def _compute_analytic_distribution(self):
        if self.env.context.get('cc_link_consumption_entry'):
            # linking a posted consumption entry changes only its construction links
            for line in self:
                line.analytic_distribution = line.analytic_distribution
            return
        super()._compute_analytic_distribution()
        # a construction line is booked 100% on its project's analytic account
        for line in self:
            account = line.construction_project_id.account_id
            if not account or line.display_type != 'product':
                continue
            keys = {int(a) for key in (line.analytic_distribution or {}) for a in key.split(',') if a.strip()}
            if account.id not in keys:
                line.analytic_distribution = {str(account.id): 100}

    # ── onchanges (header-independent, so one bill can cover several tasks) ──

    def _cc_is_header_entry_line(self):
        move = self.move_id
        return (move.move_type == ENTRY_TYPE and move.is_cost_sheet and move.state == 'draft'
                and self.display_type == 'product')

    def _cc_drop_project_analytic(self, account):
        """Analytic distribution without the 100% share of the given project account."""
        dist = dict(self.analytic_distribution or {})
        dist.pop(str(account.id), None)
        return dist or False

    @api.onchange('account_id', 'debit')
    def _onchange_cc_from_header(self):
        """A new expense line of a Cost Sheet journal entry starts with the header's Cost Sheet / Project /
        Stage / Task (editable). A line that already has a credit amount is a payment line: it gets none."""
        move = self.move_id
        if (not self._cc_is_header_entry_line() or self.credit > 0
                or self.construction_project_id or self.task_cost_sheet_id):
            return
        self.construction_project_id = move.project_id
        self.construction_stage_id = move.construction_stage_id
        self.construction_task_id = move.task_id
        self.task_cost_sheet_id = move.task_cost_sheet_id

    @api.onchange('credit')
    def _onchange_cc_credit_clear(self):
        """Typing a credit amount on a line that still carries the header values makes it a payment line:
        the header values (and the project's analytic) go off it - they would take the cost off Actual."""
        move = self.move_id
        if (not self._cc_is_header_entry_line() or self.credit <= 0
                or self.construction_project_id != move.project_id
                or self.task_cost_sheet_id != move.task_cost_sheet_id):
            return
        account = self.construction_project_id.account_id
        if account:
            self.analytic_distribution = self._cc_drop_project_analytic(account)
        self.construction_project_id = self.construction_stage_id = False
        self.construction_task_id = self.task_cost_sheet_id = self.construction_category = False

    @api.onchange('task_cost_sheet_id')
    def _onchange_cc_sheet(self):
        self._cc_apply_sheet()
        self._cc_pick_cost_item()

    @api.onchange('construction_task_id')
    def _onchange_cc_task(self):
        self._cc_apply_task()

    @api.onchange('construction_project_id')
    def _onchange_cc_project(self):
        self._cc_apply_project()

    @api.onchange('construction_stage_id')
    def _onchange_cc_stage(self):
        self._cc_apply_stage()

    @api.onchange('construction_category')
    def _onchange_cc_category(self):
        allowed = self.task_cost_sheet_id.sudo()._cc_used_categories()
        # the category of the product itself is applied as it is; the check is for hand-picked ones
        if (self.construction_category and allowed and self.construction_category not in allowed
                and not (self.product_id
                         and self.construction_category == self.product_id._cc_guess_category(self.company_id))):
            labels = dict(self._fields['construction_category']._description_selection(self.env))
            category = labels[self.construction_category]
            self.construction_category = False
            return {'warning': {
                'title': _('Cost Category not used'),
                'message': _('Cost Sheet "%(sheet)s" has no %(category)s lines or budget. Use one of: %(allowed)s.',
                             sheet=self.task_cost_sheet_id.display_name, category=category,
                             allowed=', '.join(labels[c] for c in allowed)),
            }}
        self._cc_pick_cost_item()
        account = self._cc_category_account()
        if account and self._cc_is_bill_line():
            self.account_id = account

    @api.onchange('task_cost_line_id', 'task_cost_overhead_id')
    def _onchange_cc_cost_item(self):
        item = self._cc_cost_item()
        if item.product_id and item.product_id != self.product_id:
            self.product_id = item.product_id

    def _cc_pick_cost_item(self):
        """Pick the Cost Sheet line this bill line bills: the one of the line's category
        with the same product, or the only one of that category."""
        if self.move_id.move_type == ENTRY_TYPE:
            # Misc entries book a cost on the sheet, they don't bill one of its items
            self.task_cost_line_id = self.task_cost_overhead_id = False
            return
        sheet, category = self.task_cost_sheet_id, self.construction_category
        # no Cost Sheet yet (Project / Task picked first): empty set of the right model,
        # an overhead line must never get a task.cost.line recordset
        empty = self.env['task.cost.overhead' if category == 'overhead' else 'task.cost.line']
        items = sheet.sudo()._cc_category_items(category).with_env(self.env) if sheet and category \
            else empty
        current = self.task_cost_overhead_id if category == 'overhead' else self.task_cost_line_id
        if current and current in items:
            pick = current
        else:
            by_product = items.filtered(lambda i: self.product_id and i.product_id == self.product_id)
            pick = by_product[:1] or (items if len(items) == 1 else items.browse())
        if category == 'overhead':
            self.task_cost_overhead_id = pick
            self.task_cost_line_id = False
        else:
            self.task_cost_line_id = pick
            self.task_cost_overhead_id = False

    # ── integrity: imports / API can't save wrong links or change posted ones ──

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._cc_complete_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        if any(f in vals for f in LINE_LINK_FIELDS):
            posted = self.filtered(lambda l: l.parent_state == 'posted' and l.display_type == 'product')
            if self.env.context.get('cc_link_consumption_entry'):
                # Stock Transaction linking its own posted consumption entry (stock.py)
                posted = posted.filtered(lambda l: not l.move_id.cc_consumption_entry)
            for line in posted:
                for fname in LINE_LINK_FIELDS:
                    if fname in vals and line._fields[fname].convert_to_write(line[fname], line) != vals[fname]:
                        raise UserError(_('Cost Sheet, Project, Task and Cost Category cannot be changed on '
                                          'the posted entry %s. Reset it to draft first.', line.move_id.display_name))
            vals = self._cc_complete_vals(dict(vals))
        return super().write(vals)

    @api.constrains('task_cost_sheet_id', 'construction_project_id', 'construction_stage_id', 'construction_task_id')
    def _check_construction_links(self):
        self._cc_check_links()

    @api.constrains('construction_project_id', 'task_cost_sheet_id', 'construction_category')
    def _check_entry_line_cost_sheet(self):
        """An expense (debit) line of a Cost Sheet journal entry that has a Project needs its
        Cost Sheet and Cost Category, else the cost reaches no Cost Sheet."""
        for line in self.filtered(lambda l: l.move_id.move_type == ENTRY_TYPE and l.move_id.is_cost_sheet
                                  and l.display_type == 'product' and l.balance > 0
                                  and l.construction_project_id):
            if not line.task_cost_sheet_id or not line.construction_category:
                raise ValidationError(_(
                    'Cost Sheet and Cost Category are required on the expense line "%(line)s" '
                    'of Project "%(project)s".',
                    line=line.name or line.account_id.display_name,
                    project=line.construction_project_id.display_name))

    @api.constrains('task_cost_sheet_id', 'company_id')
    def _check_cost_sheet_company(self):
        for line in self.filtered('task_cost_sheet_id'):
            sheet_company = line.task_cost_sheet_id.company_id
            if sheet_company and line.company_id and sheet_company != line.company_id:
                raise ValidationError(_('Bill line "%(line)s" and Cost Sheet "%(sheet)s" belong to different companies.',
                                        line=line.name or line.product_id.display_name,
                                        sheet=line.task_cost_sheet_id.display_name))
