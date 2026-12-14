# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.construction_budget.models.budget_sync import SYNC_KEY, line_key


class TaskBudget(models.Model):
    _inherit = 'task.budget'

    cost_sheet_id = fields.Many2one('task.cost.sheet', string='Cost Sheet', compute='_compute_cost_sheet_id')

    def _compute_cost_sheet_id(self):
        for rec in self:
            rec.cost_sheet_id = self.env['task.cost.sheet']._sheet_for(rec.task_id.project_id, rec.task_id) \
                if rec.task_id else False

    def _cc_line_product(self, line):
        """The product a budget line is carried by on the Cost Sheet / PO / Bill: its own,
        else the default one (category's, else the company's Budget Product of its cost type)."""
        product = line.product_id or line._cc_default_product()
        if not product:
            labels = {'material': _('Material'), 'labour': _('Labour'), 'overhead': _('Overhead')}
            raise UserError(_(
                'Task Budget "%(budget)s": line "%(line)s" has no product. Set the Budget %(type)s Product '
                'in Accounting > Configuration > Settings > Construction Costing.',
                budget=self.name, line=line.name or '', type=labels[line._cc_budget_cost_type()]))
        return product

    def _cost_sheet_line_commands(self):
        """Cost Sheet planned lines built from this Task Budget's lines: the line's
        Description and Rate, carried by its (category's) product."""
        self.ensure_one()
        material = [(0, 0, {
            'product_id': self._cc_line_product(l).id,
            'description': l.name or self._cc_line_product(l).name,
            'quantity': l.quantity,
            'uom_id': l.uom_id.id or self._cc_line_product(l).uom_id.id,
            'unit_price': l.rate,
            'job_type': 'material',
        }) for l in self.material_ids]
        labour = [(0, 0, {
            'product_id': self._cc_line_product(l).id,
            'description': l.name or self._cc_line_product(l).name,
            'quantity': l.quantity,
            'hours': l.hours,
            'uom_id': l.uom_id.id or self._cc_line_product(l).uom_id.id,
            'unit_price': l.rate,
            'job_type': 'labour',
        }) for l in self.service_ids.filtered(lambda l: l.cost_type == 'labour')]
        overhead = [(0, 0, {
            'product_id': self._cc_line_product(l).id,
            'description': l.name or self._cc_line_product(l).name,
            'quantity': l.quantity,
            'uom_id': l.uom_id.id or self._cc_line_product(l).uom_id.id,
            'unit_price': l.rate,
            'subtotal': l.value,
            'over_head_value': l.value,
            'job_type': 'overhead',
        }) for l in self.service_ids.filtered(lambda l: l.cost_type == 'overhead')]
        return material, labour, overhead

    @staticmethod
    def _sync_sheet_lines(lines, commands):
        """Bring existing Cost Sheet lines in line with the budget's line commands.
        Lines are paired by description (in order); a paired line gets the budget's figures
        (only those that differ), a budget line with no pair is added, and a sheet line the
        budget no longer has is removed unless a bill already points to it."""
        pool = defaultdict(list)
        for line in lines.sorted('id'):
            pool[line_key(line, 'description')].append(line)
        result = []
        for _c, _i, vals in commands:
            match = pool[(vals.get('description') or '').strip()]
            if match:
                line = match.pop(0)
                upd = {}
                for f, v in vals.items():
                    if f not in line._fields or (f in ('product_id', 'uom_id') and not v):
                        continue
                    cur = line[f]
                    cur = cur.id if line._fields[f].type == 'many2one' else cur
                    if isinstance(v, float) or isinstance(cur, float):
                        if abs((cur or 0.0) - (v or 0.0)) > 1e-6:
                            upd[f] = v
                    elif (cur or False) != (v or False):
                        upd[f] = v
                if upd:
                    result.append((1, line.id, upd))
            else:
                result.append((0, 0, vals))
        for left in pool.values():
            for line in left:
                if not line.bill_line_ids:
                    result.append((2, line.id))
        return result

    def action_generate_cost_sheet(self, sync=False):
        """Create the task's Cost Sheet from this Task Budget (one Cost Sheet per task).
        An existing sheet with no lines yet gets the lines; one already filled is left alone,
        unless sync is set (the budget was approved again): its planned lines then follow
        the budget (rate, quantity, hours ...). A Done sheet is never changed."""
        sheets = self.env['task.cost.sheet']
        for rec in self:
            if not rec.task_id.project_id:
                raise UserError(_('Task Budget "%s" has no task with a project.') % rec.name)
            material, labour, overhead = rec._cost_sheet_line_commands()
            sheet = rec.cost_sheet_id
            if not sheet:
                sheet = sheets.create({
                    'name': '%s - Cost Sheet' % rec.task_id.name,
                    'project_id': rec.task_id.project_id.id,
                    'task_id': rec.task_id.id,
                    'company_id': rec.company_id.id or rec.task_id.company_id.id,
                    'material_task_cost_line_ids': material,
                    'bills_line_ids': labour,
                    'overhead_task_cost_line_ids': overhead,
                })
            elif not (sheet.material_task_cost_line_ids or sheet.bills_line_ids or sheet.overhead_task_cost_line_ids):
                sheet.write({
                    'material_task_cost_line_ids': material,
                    'bills_line_ids': labour,
                    'overhead_task_cost_line_ids': overhead,
                })
            elif sync and sheet.stage != 'done':
                sheet.write({
                    'material_task_cost_line_ids': self._sync_sheet_lines(sheet.material_task_cost_line_ids, material),
                    'bills_line_ids': self._sync_sheet_lines(sheet.bills_line_ids, labour),
                    'overhead_task_cost_line_ids': self._sync_sheet_lines(
                        sheet.overhead_task_cost_line_ids, overhead),
                })
            sheets |= sheet
        self.invalidate_recordset(['cost_sheet_id'])
        return sheets

    def action_approved(self):
        res = super().action_approved()
        # an approved Task Budget always has its Cost Sheet, carrying the approved figures
        self.with_context(**{SYNC_KEY: True}).action_generate_cost_sheet(sync=True)
        self.project_budget_id._generate_project_cost_sheet(always=True)
        return res

    def _sync_cost_sheet(self):
        """A saved Task Budget's lines go to its task's Cost Sheet (when it has one)."""
        with_sheet = self.filtered(lambda b: b.state != 'rejected' and b.cost_sheet_id)
        if with_sheet:
            with_sheet.with_context(**{SYNC_KEY: True}).action_generate_cost_sheet(sync=True)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get(SYNC_KEY):
            records._sync_cost_sheet()
        return records

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get(SYNC_KEY) and any(
                f in vals for f in ('material_ids', 'service_ids', 'labour_ids', 'overhead_ids')):
            self._sync_cost_sheet()
        return res

    def action_open_cost_sheet(self):
        self.ensure_one()
        sheet = self.cost_sheet_id or self.action_generate_cost_sheet()
        return {
            'name': _('Cost Sheet'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'form',
            'res_id': sheet.id,
        }


class ProjectBudget(models.Model):
    _inherit = 'project.budget'

    def _generate_project_cost_sheet(self, always=False, sync=False):
        """Create / fill the Project Cost Sheet from the budget lines that have no task.
        With always set the sheet is created even with no task-less lines: it is the project's
        roll-up of every Task Budget / Task Cost Sheet. With sync set, a sheet that already has
        lines follows the budget's task-less lines (lines with bills are kept)."""
        Sheet = self.env['task.cost.sheet'].with_context(**{SYNC_KEY: True})
        TaskBudget = self.env['task.budget']
        sheets = Sheet
        for rec in self.filtered(lambda b: b.state != 'rejected'):
            lines = rec.material_ids.filtered(lambda l: not l.task_id)
            sheet = Sheet._project_sheet(rec.project_id).with_context(**{SYNC_KEY: True})
            if not lines and not sheet and not always:
                continue
            material, labour, overhead = Sheet._budget_line_commands(lines)
            if not sheet:
                sheet = Sheet.create({
                    'sheet_type': 'project',
                    'name': '%s - Project Cost Sheet' % rec.project_id.name,
                    'project_id': rec.project_id.id,
                    'company_id': rec.company_id.id or rec.project_id.company_id.id or self.env.company.id,
                    'material_task_cost_line_ids': material,
                    'bills_line_ids': labour,
                    'overhead_task_cost_line_ids': overhead,
                })
            elif not (sheet.material_task_cost_line_ids or sheet.bills_line_ids or sheet.overhead_task_cost_line_ids):
                if material or labour or overhead:
                    sheet.write({
                        'material_task_cost_line_ids': material,
                        'bills_line_ids': labour,
                        'overhead_task_cost_line_ids': overhead,
                    })
            elif sync and sheet.stage != 'done':
                upd = {
                    'material_task_cost_line_ids': TaskBudget._sync_sheet_lines(
                        sheet.material_task_cost_line_ids, material),
                    'bills_line_ids': TaskBudget._sync_sheet_lines(sheet.bills_line_ids, labour),
                    'overhead_task_cost_line_ids': TaskBudget._sync_sheet_lines(
                        sheet.overhead_task_cost_line_ids, overhead),
                }
                upd = {k: v for k, v in upd.items() if v}
                if upd:
                    sheet.write(upd)
            sheets |= sheet
        return sheets.with_context(**{SYNC_KEY: False})

    def write(self, vals):
        res = super().write(vals)
        # the Project Budget's own (task-less) lines are the Project Cost Sheet's lines
        if 'material_ids' in vals and not self.env.context.get(SYNC_KEY):
            self._generate_project_cost_sheet(sync=True)
        return res

    def action_confirm(self):
        res = super().action_confirm()
        self._generate_project_cost_sheet(always=True)
        return res

    def action_approved(self):
        res = super().action_approved()
        self._generate_project_cost_sheet(always=True)
        return res

    def action_open_project_cost_sheet(self):
        self.ensure_one()
        sheet = self.env['task.cost.sheet']._project_sheet(self.project_id) \
            or self._generate_project_cost_sheet(always=True)
        return {
            'name': _('Project Cost Sheet'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'form',
            'res_id': sheet.id,
        }

    def action_generate_cost_sheets(self):
        """Cost Sheets for every non-rejected Task Budget of this Project Budget, and the
        Project Cost Sheet for its lines that belong to no task."""
        budgets = self.task_budget_ids.filtered(lambda b: b.state != 'rejected')
        sheets = budgets.action_generate_cost_sheet() | self._generate_project_cost_sheet()
        return {
            'name': _('Cost Sheets'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'list,form',
            'domain': [('id', 'in', sheets.ids)],
        }
