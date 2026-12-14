# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .account_move_line import BILL_TYPES, ENTRY_TYPE

HEADER_LINK_FIELDS = ('task_cost_sheet_id', 'project_id', 'construction_stage_id', 'task_id')
# bills and Misc journal entries carry the header Cost Sheet / Project / Stage / Task
LINKED_TYPES = BILL_TYPES + (ENTRY_TYPE,)
# header field -> invoice line field
HEADER_TO_LINE = {
    'task_cost_sheet_id': 'task_cost_sheet_id',
    'project_id': 'construction_project_id',
    'construction_stage_id': 'construction_stage_id',
    'task_id': 'construction_task_id',
}


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'construction.link.mixin']

    _cc_project_field = 'project_id'
    _cc_task_field = 'task_id'

    # header Cost Sheet can now be picked (still filled from the lines when left empty)
    task_cost_sheet_id = fields.Many2one(
        readonly=False,
        domain="[('project_id', '=?', project_id), ('task_id', '=?', task_id), "
               "('company_id', 'in', [company_id, False])]")
    project_id = fields.Many2one(check_company=True)
    task_id = fields.Many2one(check_company=True)
    # task stage (phase) of the project: limits the tasks and books a task-less bill on the stage
    construction_stage_id = fields.Many2one(
        'project.task.type', string='Stage', index='btree_not_null', copy=True,
        domain="[('project_ids', 'in', project_id)] if project_id else []")
    # "sheet,project,task" ids last copied to the lines, so a later header change knows
    # which lines still follow the header
    cc_pushed_links = fields.Char(copy=False)

    @api.depends('invoice_line_ids.task_cost_sheet_id')
    def _compute_task_cost_sheet_id(self):
        for move in self:
            move.task_cost_sheet_id = move.task_cost_sheet_id or move.invoice_line_ids.task_cost_sheet_id[:1]

    # ── header auto-fill + copy to the draft lines ─────────────────────────────

    @api.onchange('task_cost_sheet_id')
    def _onchange_cc_sheet(self):
        if self.move_type in BILL_TYPES:
            # bills: the Cost Sheet field drives "Is Cost Sheet" (the checkbox is hidden)
            self.is_cost_sheet = bool(self.task_cost_sheet_id)
            if not self.task_cost_sheet_id:
                self.project_id = False
                self.construction_stage_id = False
                self.task_id = False
        self._cc_apply_sheet()
        return self._cc_push_to_lines()

    @api.onchange('task_id')
    def _onchange_cc_task(self):
        self._cc_apply_task()
        return self._cc_push_to_lines()

    @api.onchange('project_id')
    def _onchange_cc_project(self):
        self._cc_apply_project()
        return self._cc_push_to_lines()

    @api.onchange('construction_stage_id')
    def _onchange_cc_stage(self):
        self._cc_apply_stage()
        return self._cc_push_to_lines()

    def _cc_links_key(self, *records):
        return ','.join(str(r.id or 0) for r in records)

    def _cc_push_to_lines(self):
        """Copy the header Cost Sheet / Project / Task to the draft product lines that are
        empty or still carry the previous header values; lines set to another task are
        left alone (one bill can cover several tasks)."""
        if self.move_type == ENTRY_TYPE and self.is_cost_sheet and self.state == 'draft':
            return self._cc_push_to_entry_lines()
        if self.move_type not in BILL_TYPES or self.state != 'draft':
            return
        new = tuple(self[f] for f in HEADER_LINK_FIELDS)
        new_key = self._cc_links_key(*new)
        empty_key = self._cc_links_key(*(r.browse() for r in new))
        old_keys = {self._cc_links_key(*(self._origin[f] for f in HEADER_LINK_FIELDS))}
        if self.cc_pushed_links:
            old_keys.add(self.cc_pushed_links)
        updated = 0
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            current = tuple(line[HEADER_TO_LINE[f]] for f in HEADER_LINK_FIELDS)
            key = self._cc_links_key(*current)
            if key == new_key or not (key == empty_key or key in old_keys):
                continue
            for fname, value in zip(HEADER_LINK_FIELDS, new):
                line[HEADER_TO_LINE[fname]] = value
            if line._cc_cost_item() and line._cc_cost_item() not in line.task_cost_sheet_id._cc_category_items(
                    line.construction_category):
                line.task_cost_line_id = line.task_cost_overhead_id = False
            updated += 1
        self.cc_pushed_links = new_key
        if updated and self._origin.id:
            return {'warning': {
                'title': _('Bill lines updated'),
                'message': _('%s draft line(s) that followed the header now use the new Cost Sheet / '
                             'Project / Task. Lines set to another task were not changed.', updated),
                'type': 'notification',
            }}

    # ── Misc journal entries: header links go to the expense (debit) lines only ──

    def _cc_push_to_entry_lines(self):
        """In the form: a header change is copied at once to every debit line, so the user sees the
        Cost Sheet on the lines and can fill the Cost Category before saving."""
        new = tuple(self[f] for f in HEADER_LINK_FIELDS)
        if not any(new):
            return
        for line in self.line_ids.filtered(lambda l: l.display_type == 'product' and l.balance > 0):
            for fname, value in zip(HEADER_LINK_FIELDS, new):
                line[HEADER_TO_LINE[fname]] = value

    def _cc_sync_entry_lines(self, overwrite=False):
        """Copy the header Cost Sheet / Project / Stage / Task of draft Misc entries to their
        debit lines that are empty or still carry the previous header values; with overwrite
        (entry created, or its header links changed) every debit line takes the header values.
        Credit lines
        (cash / bank / payable) never get them - a tagged credit line would take the amount
        off Actual again - and lose them if they still carry the header values.
        Done on save (not by onchange), so imports and the API get the same result.
        Lines set to another Cost Sheet are left alone (one entry can cover several tasks)."""
        Line = self.env['account.move.line']
        # a reversal mirrors its entry line by line (its cash line becomes a debit): left as copied
        for move in self.filtered(lambda m: m.move_type == ENTRY_TYPE and m.state == 'draft' and m.is_cost_sheet
                                  and not m.reversed_entry_id):
            new = tuple(move[f] for f in HEADER_LINK_FIELDS)
            new_key = move._cc_links_key(*new)
            empty_key = move._cc_links_key(*(r.browse() for r in new))
            old_key = move.cc_pushed_links
            if new_key == empty_key and not old_key:
                continue
            new_vals = {HEADER_TO_LINE[f]: r.id or False for f, r in zip(HEADER_LINK_FIELDS, new)}
            to_fill, to_clear = Line, Line
            for line in move.line_ids.filtered(lambda l: l.display_type == 'product'):
                key = move._cc_links_key(*(line[HEADER_TO_LINE[f]] for f in HEADER_LINK_FIELDS))
                if line.balance > 0 and key != new_key and (
                        (overwrite and new_key != empty_key) or key in (empty_key, old_key)):
                    to_fill |= line
                elif line.balance < 0 and key != empty_key and key in (new_key, old_key):
                    to_clear |= line
            if to_fill:
                to_fill.write(new_vals)
            if to_clear:
                for line in to_clear:
                    account = line.construction_project_id.account_id
                    if account:
                        line.analytic_distribution = line._cc_drop_project_analytic(account)
                to_clear.write(dict(dict.fromkeys(new_vals, False), construction_category=False))
            if old_key != new_key:
                super(AccountMove, move).write({'cc_pushed_links': new_key})

    # ── integrity ──────────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('task_cost_sheet_id') and vals.get('move_type', self.env.context.get('default_move_type')) in BILL_TYPES:
                vals['is_cost_sheet'] = True
            self._cc_complete_vals(vals)
        moves = super().create(vals_list)
        moves._cc_sync_entry_lines(overwrite=True)
        return moves


    def write(self, vals):
        if any(f in vals for f in HEADER_LINK_FIELDS):
            for move in self.filtered(lambda m: m.state == 'posted' and m.move_type in LINKED_TYPES):
                for fname in HEADER_LINK_FIELDS:
                    if fname in vals and (move[fname].id or False) != (vals[fname] or False):
                        raise UserError(_('Cost Sheet, Project and Task cannot be changed on the posted entry %s. '
                                          'Reset it to draft first.', move.display_name))
            vals = self._cc_complete_vals(dict(vals))
        res = super().write(vals)
        if any(f in vals for f in HEADER_LINK_FIELDS + ('line_ids', 'is_cost_sheet')):
            self._cc_sync_entry_lines(overwrite=any(f in vals for f in HEADER_LINK_FIELDS))
        return res

    def _cc_check_entry_categories(self):
        """A Misc entry line on a Cost Sheet needs a Cost Category, else it never reaches Actual."""
        lines = self.filtered(lambda m: m.move_type == ENTRY_TYPE).line_ids.filtered(
            lambda l: l.display_type == 'product' and l.task_cost_sheet_id and not l.construction_category)
        if lines:
            raise UserError(_('Set the Cost Category (Material / Labour / Overhead) on these journal items '
                              'before posting:\n\n%s', '\n'.join(
                                  '%s - %s (%s)' % (l.move_id.display_name, l.name or l.account_id.display_name,
                                                   l.task_cost_sheet_id.display_name) for l in lines)))

    @api.constrains('task_cost_sheet_id', 'project_id', 'construction_stage_id', 'task_id')
    def _check_construction_links(self):
        self._cc_check_links()

    # ── budget check on Confirm ────────────────────────────────────────────────

    def _cc_budget_issues(self):
        """Lines of these bills (per Cost Sheet + Category) that exceed what is left of the
        budget after the other posted bills."""
        issues = []
        for move in self.filtered(lambda m: m.move_type in BILL_TYPES):
            if move.company_id.construction_budget_check == 'none':
                continue
            totals = defaultdict(float)
            lines = move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.task_cost_sheet_id and l.construction_category)
            for line in lines:
                totals[line.task_cost_sheet_id, line.construction_category] += line.balance
            for (sheet, category), amount in totals.items():
                sample = lines.filtered(lambda l: l.task_cost_sheet_id == sheet and l.construction_category == category)[:1]
                remaining = sample.cc_available_amount
                if float_compare(amount, remaining, precision_rounding=move.company_currency_id.rounding) > 0:
                    issues.append({
                        'move_id': move.id,
                        'cost_sheet_id': sheet.id,
                        'task_id': sheet.sudo().task_id.id,
                        'category': category,
                        'budget': sample.cc_budget_amount,
                        'billed': sample.cc_billed_amount,
                        'remaining': remaining,
                        'amount': amount,
                        'excess': amount - remaining,
                    })
        return issues

    def _cc_issues_text(self, issues):
        labels = dict(self.env['account.move.line']._fields['construction_category']._description_selection(self.env))
        currency = self.env.company.currency_id
        return '\n'.join(
            _('%(bill)s - %(sheet)s / %(category)s: this bill %(amount)s, remaining %(remaining)s (over by %(excess)s)',
              bill=self.browse(i['move_id']).display_name,
              sheet=self.env['task.cost.sheet'].sudo().browse(i['cost_sheet_id']).display_name,
              category=labels[i['category']],
              amount=currency.format(i['amount']), remaining=currency.format(i['remaining']),
              excess=currency.format(i['excess']))
            for i in issues)

    def _cc_blocked_issues(self, issues):
        """Issues on bills of 'Block' companies, unless the user is a Project Budget Manager."""
        if self.env.user.has_group('construction_cost_control.group_construction_budget_manager'):
            return []
        return [i for i in issues if self.browse(i['move_id']).company_id.construction_budget_check == 'block']

    def action_post(self):
        if not self.env.context.get('cc_skip_budget_check'):
            issues = self._cc_budget_issues()
            blocked = self._cc_blocked_issues(issues)
            if blocked:
                raise UserError(_('These bill lines exceed the remaining budget. Only a Project Budget Manager '
                                  'can confirm them:\n\n%s', self._cc_issues_text(blocked)))
            if issues:
                wizard = self.env['construction.budget.warning'].create({
                    'move_ids': [(6, 0, self.ids)],
                    'line_ids': [(0, 0, vals) for vals in issues],
                })
                return {
                    'name': _('Over Budget'),
                    'type': 'ir.actions.act_window',
                    'res_model': 'construction.budget.warning',
                    'res_id': wizard.id,
                    'view_mode': 'form',
                    'target': 'new',
                    'context': {'dialog_size': 'extra-large'},
                }
        return super().action_post()

    def _post(self, soft=True):
        self._cc_check_entry_categories()
        # 'Block' also applies when posting without the Confirm button (mass confirm, crons)
        if not self.env.context.get('cc_skip_budget_check'):
            blocked = self._cc_blocked_issues(self._cc_budget_issues())
            if blocked:
                raise UserError(_('These bill lines exceed the remaining budget. Only a Project Budget Manager '
                                  'can confirm them:\n\n%s', self._cc_issues_text(blocked)))
        return super()._post(soft=soft)
