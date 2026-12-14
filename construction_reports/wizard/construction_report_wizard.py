import base64
import io

import xlsxwriter

from types import SimpleNamespace

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

REPORT_TYPES = [
    ('project', 'Project Cost Summary'),
    ('task', 'Task-wise Cost Report'),
    ('contractor', 'Contractor Ledger'),
    ('po', 'PO Register'),
    ('bill', 'Vendor Bills'),
]


class ConstructionReportWizard(models.TransientModel):
    _name = 'construction.report.wizard'
    _description = 'Construction Report Print / Export'

    report_type = fields.Selection(REPORT_TYPES, string='Report', required=True, default='project')
    project_ids = fields.Many2many('project.project', string='Projects',
                                   help='Leave empty for all projects.')
    task_ids = fields.Many2many('project.task', string='Tasks',
                                help='Leave empty for all tasks.')
    date_from = fields.Date(string='From', help='Leave empty for no start date.')
    date_to = fields.Date(string='To', help='Leave empty for no end date.')
    multi_project = fields.Boolean(compute='_compute_multi_project')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    file_data = fields.Binary(readonly=True, attachment=False)
    file_name = fields.Char(readonly=True)

    @api.depends('project_ids')
    def _compute_multi_project(self):
        for wiz in self:
            wiz.multi_project = len(wiz.project_ids) > 1

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for wiz in self:
            if wiz.date_from and wiz.date_to and wiz.date_from > wiz.date_to:
                raise ValidationError(_('The From date must be on or before the To date.'))

    @api.onchange('project_ids')
    def _onchange_project_ids(self):
        if self.project_ids:
            self.task_ids = self.task_ids.filtered(lambda t: t.project_id in self.project_ids)

    # ── Data: one definition feeds both the PDF and the Excel output ────────
    # column = (label, value getter, kind, summed); kind in text|money|float|date
    def _report_definition(self):
        self.ensure_one()
        projects = self.project_ids
        tasks = self.task_ids
        rt = self.report_type
        total = None
        if rt in ('project', 'task'):
            records = self._task_rows() if rt == 'task' or tasks else self._project_rows()
            if rt == 'project' and tasks:
                records = self._group_rows(records, lambda r: r.project_id, lambda r: r.project_id.display_name)
            total = self._group_rows(records, lambda r: True, lambda r: _('Total'))[0] if records else None
            columns = [
                (_('Project') if rt == 'project' else _('Task'), lambda r: r.label, 'text', False),
                (_('Budget'), lambda r: r.budget_amount, 'money', True),
                (_('Actual Material'), lambda r: r.actual_material, 'money', True),
                (_('Actual Labour'), lambda r: r.actual_labour, 'money', True),
                (_('Actual Overhead'), lambda r: r.actual_overhead, 'money', True),
                (_('Actual Total'), lambda r: r.actual_amount, 'money', True),
                (_('Paid'), lambda r: r.paid_amount, 'money', True),
                (_('Balance'), lambda r: r.balance_amount, 'money', True),
                (_('Variance'), lambda r: r.variance, 'money', True),
                (_('% Used'), lambda r: r.used_pct if r.budget_amount else None, 'percent', True),
                (_('Status'), lambda r: _('No Budget') if not r.budget_amount else (_('Over Budget') if r.over_budget else _('Within Budget')), 'text', False),
            ]
            if rt == 'task' and len(set(r.project_id for r in records)) > 1:
                columns.insert(0, (_('Project'), lambda r: r.project_id.display_name, 'text', False))
        elif rt == 'contractor':
            domain = [('project_id', 'in', projects.ids)] if projects else []
            if tasks:
                domain.append(('task_id', 'in', tasks.ids))
            records = self.env['construction.contractor.ledger'].search(domain)
            columns = [
                (_('Subcontract'), lambda r: r.subcontract_id.display_name, 'text', False),
                (_('Contractor'), lambda r: r.partner_id.display_name, 'text', False),
                (_('Project'), lambda r: r.project_id.display_name, 'text', False),
                (_('Task'), lambda r: r.task_id.display_name, 'text', False),
                (_('PO Amount'), lambda r: r.po_amount, 'money', True),
                (_('Billed'), lambda r: r.billed_amount, 'money', True),
                (_('Paid'), lambda r: r.paid_amount, 'money', True),
                (_('Balance'), lambda r: r.balance, 'money', True),
            ]
        elif rt == 'po':
            domain = [('task_cost_sheet_id', '!=', False), ('order_id.state', '=', 'purchase'),
                      ('display_type', '=', False)]
            if projects:
                domain.append(('task_cost_sheet_id.project_id', 'in', projects.ids))
            if tasks:
                domain.append(('task_cost_sheet_id.task_id', 'in', tasks.ids))
            if self.date_from:
                domain.append(('order_id.date_order', '>=', self.date_from))
            if self.date_to:
                domain.append(('order_id.date_order', '<', self.date_to + relativedelta(days=1)))
            records = self.env['purchase.order.line'].search(domain, order='order_id, id')
            columns = [
                (_('PO'), lambda r: r.order_id.name, 'text', False),
                (_('Vendor'), lambda r: r.partner_id.display_name, 'text', False),
                (_('Cost Sheet'), lambda r: r.task_cost_sheet_id.display_name, 'text', False),
                (_('Product'), lambda r: r.product_id.display_name, 'text', False),
                (_('Ordered'), lambda r: r.product_qty, 'float', True),
                (_('Received'), lambda r: r.qty_received, 'float', True),
                (_('Billed Qty'), lambda r: r.qty_invoiced, 'float', True),
                (_('Unit Price'), lambda r: r.price_unit, 'money', False),
                (_('Subtotal'), lambda r: r.price_subtotal, 'money', True),
            ]
        else:
            domain = [('move_type', 'in', ('in_invoice', 'in_refund')), ('task_cost_sheet_id', '!=', False)]
            if projects:
                domain.append(('task_cost_sheet_id.project_id', 'in', projects.ids))
            if tasks:
                domain.append(('task_cost_sheet_id.task_id', 'in', tasks.ids))
            if self.date_from:
                domain.append(('invoice_date', '>=', self.date_from))
            if self.date_to:
                domain.append(('invoice_date', '<=', self.date_to))
            records = self.env['account.move'].search(domain, order='invoice_date, id')
            states = dict(records._fields['state'].selection)
            pay_states = dict(records._fields['payment_state'].selection)
            columns = [
                (_('Bill'), lambda r: r.name if r.name and r.name != '/' else _('Draft'), 'text', False),
                (_('Vendor'), lambda r: r.partner_id.display_name, 'text', False),
                (_('Cost Sheet'), lambda r: r.task_cost_sheet_id.display_name, 'text', False),
                (_('Bill Date'), lambda r: r.invoice_date, 'date', False),
                # vendor documents are signed negative; refunds come out negative here
                (_('Total'), lambda r: -r.amount_total_signed or 0.0, 'money', True),
                (_('Amount Due'), lambda r: -r.amount_residual_signed or 0.0, 'money', True),
                (_('Status'), lambda r: states.get(r.state, ''), 'text', False),
                (_('Payment'), lambda r: pay_states.get(r.payment_state, ''), 'text', False),
            ]
        if len(projects) == 1 and rt != 'project':
            columns = [c for c in columns if c[0] != _('Project')]
        return dict(REPORT_TYPES)[rt], columns, records, total

    # ── Project Cost Summary / Task-wise Cost Report rows for the period ────
    SUMMED = ('actual_material', 'actual_labour', 'actual_overhead', 'actual_amount', 'paid_amount', 'balance_amount')

    def _dated_rows(self, model, domain):
        report = self.env[model]
        ids = report.search(domain).ids
        return report._read_dated(ids, self.date_from, self.date_to) if ids else []

    def _project_rows(self):
        domain = [('project_id', 'in', self.project_ids.ids)] if self.project_ids else []
        Project = self.env['project.project']
        rows = []
        for row in self._dated_rows('construction.project.cost.report', domain):
            project = Project.browse(row['project_id'])
            rows.append(self._row(project.display_name, project, row['budget_amount'],
                                  {f: row[f] or 0.0 for f in self.SUMMED}, (project.name or '',)))
        return sorted(rows, key=lambda r: r.sort_key)

    def _task_rows(self):
        """One row per task (its Cost Sheets added up); a Cost Sheet without a task (Stage /
        Project Cost Sheet) is a row of its own."""
        domain = [('project_id', 'in', self.project_ids.ids)] if self.project_ids else []
        if self.task_ids:
            domain.append(('task_id', 'in', self.task_ids.ids))
        Sheet, Task, Project = self.env['task.cost.sheet'], self.env['project.task'], self.env['project.project']
        groups = {}
        for row in self._dated_rows('construction.task.cost.report', domain):
            task = Task.browse(row['task_id']) if row['task_id'] else Task
            key = ('task', task.id) if task else ('sheet', row['cost_sheet_id'])
            group = groups.setdefault(key, {
                'task': task, 'sheet': Sheet.browse(row['cost_sheet_id']),
                'project': Project.browse(row['project_id']) if row['project_id'] else Project,
                'budget': 0.0, 'task_budgets': set(), 'figures': dict.fromkeys(self.SUMMED, 0.0),
                'sheet_ids': [],
            })
            group['sheet_ids'].append(row['cost_sheet_id'])
            # a Task Budget is shared by the task's Cost Sheets: counted once
            if not row['task_budget_id'] or row['task_budget_id'] not in group['task_budgets']:
                group['budget'] += row['budget_amount'] or 0.0
                if row['task_budget_id']:
                    group['task_budgets'].add(row['task_budget_id'])
            for f in self.SUMMED:
                group['figures'][f] += row[f] or 0.0
        rows = []
        for (kind, _id), g in groups.items():
            label = g['task'].name if kind == 'task' else g['sheet'].display_name
            sort_key = (g['project'].name or '', kind != 'task',
                        g['task'].sequence if kind == 'task' else 0, label or '', _id)
            row = self._row(label, g['project'], g['budget'], g['figures'], sort_key)
            row.sheet_ids = g['sheet_ids']
            rows.append(row)
        return sorted(rows, key=lambda r: r.sort_key)

    def _row(self, label, project, budget, figures, sort_key=()):
        actual = figures['actual_amount']
        return SimpleNamespace(
            label=label, project_id=project, sort_key=sort_key,
            budget_amount=budget, **figures,
            variance=budget - actual,
            used_pct=actual / budget * 100 if budget else 0.0,
            over_budget=actual > budget,
        )

    def _group_rows(self, rows, key, label):
        """Add up rows per key(row) (e.g. per project, or all of them for the Total row)."""
        groups = {}
        for row in rows:
            groups.setdefault(key(row), []).append(row)
        return [self._row(label(sel[0]), sel[0].project_id, sum(r.budget_amount for r in sel),
                          {f: sum(getattr(r, f) for r in sel) for f in self.SUMMED}, sel[0].sort_key)
                for sel in groups.values()]

    def _get_report_data(self):
        """Plain rows for the PDF/Excel writers: title, headers, kinds, rows, totals."""
        title, columns, records, total = self._report_definition()
        rows = [[col[1](rec) for col in columns] for rec in records]
        if total is not None:
            totals = [col[1](total) if col[3] else None for col in columns]
        else:
            totals = [sum(r[i] or 0.0 for r in rows) if col[3] else None for i, col in enumerate(columns)]
        project = self.project_ids[0].display_name if len(self.project_ids) == 1 else False
        if self.date_from or self.date_to:
            period = _('%(from)s to %(to)s',
                       **{'from': self.date_from.strftime('%d-%b-%Y') if self.date_from else _('Start'),
                          'to': self.date_to.strftime('%d-%b-%Y') if self.date_to else _('Today')})
        else:
            period = _('All Dates')
        return {
            # actual over budget: the row is shown in red
            'over_budget': [bool(getattr(rec, 'over_budget', False)) for rec in records],
            'period': period,
            'title': title,
            'headers': [c[0] for c in columns],
            'kinds': [c[2] for c in columns],
            'rows': rows,
            'totals': totals,
            'show_totals': bool(rows) and columns[0][2] == 'text',
            'project': project,
            'projects': ', '.join(self.project_ids.mapped('display_name')) or _('All Projects'),
            'tasks': ', '.join(self.task_ids.mapped('name')) or _('All Tasks'),
            'currency': self.company_id.currency_id.name,
        }

    # ── Outputs ─────────────────────────────────────────────────────────────
    def action_print_pdf(self):
        self.ensure_one()
        if self.report_type == 'task':
            return self.env.ref('construction_reports.action_report_task_cost_detail').report_action(self)
        return self.env.ref('construction_reports.action_report_construction_wizard').report_action(self)

    def action_export_excel(self):
        self.ensure_one()
        if self.report_type == 'task':
            return self._export_task_hierarchy_excel()
        data = self._get_report_data()
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {'in_memory': True})
        ws = wb.add_worksheet(data['title'][:31])
        dark = '#0E3B43'
        ncols = max(len(data['headers']), 2)
        f_company = wb.add_format({'bold': True, 'font_size': 16, 'font_color': '#444444', 'align': 'center'})
        f_address = wb.add_format({'font_color': '#666666', 'align': 'center'})
        f_title = wb.add_format({'bold': True, 'font_size': 14, 'font_color': dark, 'align': 'center'})
        f_label = wb.add_format({'bold': True})
        f_right = wb.add_format({'italic': True, 'align': 'right'})
        f_head = wb.add_format({'bold': True, 'bg_color': dark, 'font_color': 'white', 'border': 1,
                                'align': 'center', 'valign': 'vcenter', 'text_wrap': True})
        base = {'border': 1}
        red = {'font_color': '#C0392B', 'bold': True}
        num = {'money': '#,##0.00', 'float': '#,##0.00', 'percent': '0.0"%"', 'date': 'dd-mmm-yyyy'}
        fmt, fmt_red = {}, {}
        for kind in ('text', 'money', 'float', 'percent', 'date'):
            opts = dict(base, **({'num_format': num[kind]} if kind in num else {}))
            fmt[kind] = wb.add_format(opts)
            fmt_red[kind] = wb.add_format(dict(opts, **red))
        f_total = {kind: wb.add_format(dict(base, bold=True, top=2, bg_color='#E6EEF0',
                                            **({'num_format': num[kind]} if kind in num else {})))
                   for kind in ('text', 'money', 'float', 'percent', 'date')}
        f_sign = wb.add_format({'bold': True, 'top': 1, 'align': 'center'})

        company = self.company_id
        address = ', '.join(p.strip(' ,') for p in (company.street, company.street2, company.city,
                                                    company.state_id.name, company.country_id.name)
                            if p and p.strip(' ,'))
        if company.phone:
            address = '%s  |  %s' % (address, company.phone) if address else company.phone
        last = ncols - 1
        ws.merge_range(0, 0, 0, last, company.name or '', f_company)
        ws.merge_range(1, 0, 1, last, address, f_address)
        ws.merge_range(3, 0, 3, last, data['title'].upper(), f_title)
        ws.write(5, 0, _('Project:') if data['project'] else _('Projects:'), f_label)
        ws.write(5, 1, data['projects'])
        ws.write(5, last, _('Amounts in %s', data['currency']), f_right)
        ws.write(6, 0, _('Tasks:'), f_label)
        ws.write(6, 1, data['tasks'])
        ws.write(7, 0, _('Period:'), f_label)
        ws.write(7, 1, data['period'])

        head_row = 9
        for c, h in enumerate(data['headers']):
            ws.write(head_row, c, h, f_head)
            ws.set_column(c, c, 34 if data['kinds'][c] == 'text' and c == 0 else
                          (18 if data['kinds'][c] == 'text' else 16))
        ws.set_row(head_row, 30)
        for i, row in enumerate(data['rows']):
            r = head_row + 1 + i
            formats = fmt_red if data['over_budget'][i] else fmt
            for c, val in enumerate(row):
                kind = data['kinds'][c]
                if kind == 'date':
                    ws.write_datetime(r, c, fields.Datetime.to_datetime(val), formats['date']) if val \
                        else ws.write_blank(r, c, None, formats['date'])
                elif kind == 'percent' and val is None:
                    ws.write(r, c, '-', formats[kind])
                elif kind in ('money', 'float', 'percent'):
                    ws.write_number(r, c, val or 0.0, formats[kind])
                else:
                    ws.write(r, c, val or '', formats['text'])
        total_row = head_row + 1 + len(data['rows'])
        if data['show_totals']:
            for c, tot in enumerate(data['totals']):
                kind = data['kinds'][c]
                if c == 0:
                    ws.write(total_row, c, _('Total'), f_total['text'])
                elif tot is not None:
                    ws.write_number(total_row, c, tot, f_total[kind])
                elif kind == 'percent':
                    ws.write(total_row, c, '-', f_total[kind])
                else:
                    ws.write_blank(total_row, c, None, f_total[kind])
        # signatures: Prepared By / Reviewed By / Approved By
        sign_row = total_row + 4
        spots = [0, max(ncols // 2 - 1, 2), max(ncols - 2, 4)]
        for col, label in zip(spots, (_('Prepared By'), _('Reviewed By'), _('Approved By'))):
            ws.merge_range(sign_row, col, sign_row, col + 1, label, f_sign)
        ws.freeze_panes(head_row + 1, 1)
        wb.close()

        self.write({
            'file_data': base64.b64encode(buf.getvalue()),
            'file_name': '%s.xlsx' % data['title'],
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=%s&id=%s&field=file_data&filename_field=file_name&download=true'
                   % (self._name, self.id),
            'target': 'self',
        }

    # ── Task-wise Cost Report, detailed: summary per project, per task the category
    # budget vs actual and every posted line behind the actual, the GL accounts the actual
    # sits on (to tie out to the trial balance) and the exceptions. Feeds PDF and Excel. ──
    CATEGORIES = (('material', 'Material'), ('labour', 'Labour'), ('overhead', 'Overhead'))

    def _in_period(self, day):
        return (not self.date_from or (day and day >= self.date_from)) and \
               (not self.date_to or (day and day <= self.date_to))

    @staticmethod
    def _status(budget, actual):
        if not budget and not actual:
            return 'idle', _('No Activity')
        if not budget:
            return 'nobudget', _('No Budget')
        if actual > budget:
            return 'over', _('Over Budget')
        if actual > 0.9 * budget:
            return 'near', _('Near Limit')
        return 'ok', _('Within Budget')

    def _task_detail_lines(self, sheets):
        """Posted vendor bill / refund lines and categorised Misc entry lines on the sheets,
        in the period, each with its category, whether it counts in Actual (the same rules as
        the Cost Sheet) and its paid / payable share."""
        Line = self.env['account.move.line']
        has_cat = 'construction_category' in Line._fields
        domain = [('task_cost_sheet_id', 'in', sheets.ids), ('parent_state', '=', 'posted'),
                  ('display_type', '=', 'product'),
                  ('move_id.move_type', 'in', ('in_invoice', 'in_refund', 'entry'))]
        result = []
        for line in Line.search(domain, order='date, move_name, id'):
            move = line.move_id
            if not self._in_period(move.invoice_date or move.date):
                continue
            if move.cc_consumption_entry:
                continue  # a site consumption: listed below from its Stock Transaction
            category = line.construction_category if has_cat else False
            is_bill = move.move_type != 'entry'
            if not is_bill and not category:
                continue  # not part of the cost: the other side of a cost entry
            company = line.task_cost_sheet_id.company_id or line.company_id
            source = company['construction_material_actual_source'] \
                if 'construction_material_actual_source' in company._fields else 'bill'
            if not has_cat:
                in_actual, note = is_bill, ''
            elif not category:
                in_actual, note = False, _('No cost category: billed, not in Actual')
            elif is_bill and hasattr(line, '_cc_is_landed_cost') and line._cc_is_landed_cost():
                in_actual, note = False, _('Landed Cost: counted when the material is consumed')
            elif category == 'material' and is_bill and source != 'bill' and line.product_id.is_storable:
                in_actual, note = False, _('Counted when consumed at site')
            else:
                in_actual, note = True, ''
            paid = due = None
            if is_bill:
                billed = line.balance * line.price_total / line.price_subtotal if line.price_subtotal else line.balance
                due = billed * (move.amount_residual / move.amount_total) if move.amount_total else billed
                paid = billed - due
            result.append({
                'date': move.invoice_date or move.date, 'ref': move.name, 'kind': 'bill' if is_bill else 'entry',
                'partner': line.partner_id.display_name or move.partner_id.display_name or '',
                'item': line.product_id.display_name or line.name or '',
                'desc': line.name if line.product_id and line.name and line.name != line.product_id.display_name else '',
                'qty': line.quantity, 'uom': line.product_uom_id.name or '', 'rate': line.price_unit,
                'amount': line.balance, 'paid': paid, 'due': due,
                'account_code': line.account_id.code or '', 'account': line.account_id.name or '',
                'category': category or False, 'in_actual': in_actual, 'note': note,
            })
        Consumption = self.env.get('stock.transaction.line')
        if Consumption is not None and 'consumed_value' in Consumption._fields:
            for cl in Consumption.search([('task_cost_sheet_id', 'in', sheets.ids), ('state', '=', 'confirm'),
                                          ('transaction_id.state', '=', 'confirm')]):
                day = cl.transaction_id.date and fields.Date.to_date(cl.transaction_id.date)
                if not self._in_period(day) or not cl.consumed_value:
                    continue
                company = cl.task_cost_sheet_id.company_id or cl.transaction_id.company_id
                in_actual = company['construction_material_actual_source'] != 'bill' \
                    if 'construction_material_actual_source' in company._fields else False
                # its journal entry's line on the Cost Sheet (the CWIP / cost account): the GL
                # account it sits under, with the entry's amount, so the ledger ties to the TB
                gl_line = self.env['account.move.line']
                if 'cost_move_id' in cl._fields and cl.cost_move_id.state == 'posted':
                    gl_line = cl.cost_move_id.line_ids.filtered(
                        lambda l: l.task_cost_sheet_id == cl.task_cost_sheet_id)[:1]
                result.append({
                    'date': day, 'ref': cl.transaction_id.name, 'kind': 'consumption', 'partner': _('Site consumption'),
                    'item': cl.product_id.display_name or '', 'desc': '', 'qty': 0.0, 'uom': '', 'rate': 0.0,
                    'amount': cl.consumed_value, 'paid': None, 'due': None,
                    'ledger_amount': gl_line.balance if gl_line else cl.consumed_value,
                    'account_code': gl_line.account_id.code or '',
                    'account': gl_line.account_id.name or _('Site consumption (stock)'),
                    'category': 'material', 'in_actual': in_actual,
                    'note': '' if in_actual else _('Company takes material from bills'),
                })
        return result

    def _task_detail_budgets(self, sheets):
        """Budget per category of the sheets; a Task Budget shared by several sheets counts once."""
        out = dict.fromkeys([c for c, _l in self.CATEGORIES], 0.0)
        if 'budget_material' not in sheets._fields:
            return out
        seen = set()
        for sheet in sheets:
            tb = sheet.task_budget_id.id if 'task_budget_id' in sheet._fields else False
            if tb and tb in seen:
                continue
            if tb:
                seen.add(tb)
            for c in out:
                out[c] += sheet['budget_%s' % c]
        return out

    def _task_detail_po(self, sheets):
        lines = self.env['purchase.order.line'].search([
            ('task_cost_sheet_id', 'in', sheets.ids), ('order_id.state', '=', 'purchase'),
            ('display_type', '=', False)])
        lines = lines.filtered(lambda l: self._in_period(l.order_id.date_order and l.order_id.date_order.date()))
        value = sum(lines.mapped('price_subtotal'))
        open_ = sum(max(l.product_qty - l.qty_invoiced, 0.0) * l.price_unit for l in lines)
        return value, open_

    def _task_detail_data(self):
        self.ensure_one()
        data = self._get_report_data()
        Sheet = self.env['task.cost.sheet']
        stages = dict(Sheet._fields['stage'].selection) if 'stage' in Sheet._fields else {}
        cat_label = dict(self.CATEGORIES)
        projects, tasks, ledger, exceptions = {}, [], {}, []
        grand = dict.fromkeys(('budget', 'po_value', 'po_open', 'material', 'labour', 'overhead',
                               'actual', 'paid', 'due'), 0.0)
        for row in self._task_rows():
            sheets = Sheet.browse(getattr(row, 'sheet_ids', []))
            budgets = self._task_detail_budgets(sheets)
            po_value, po_open = self._task_detail_po(sheets)
            lines = self._task_detail_lines(sheets)
            actuals = {'material': row.actual_material, 'labour': row.actual_labour, 'overhead': row.actual_overhead}
            cats = []
            for code, label in self.CATEGORIES:
                b, a = budgets[code], actuals[code]
                if not b and not a:
                    continue
                cats.append({'label': label, 'budget': b, 'actual': a, 'variance': b - a,
                             'pct': a / b * 100 if b else None,
                             'bar': min(a / b * 100, 100) if b else (100 if a else 0),
                             'state': 'over' if (b and a > b) or (a and not b) else 'ok'})
            groups = []
            for code in [c for c, _l in self.CATEGORIES] + [False]:
                sel = [l for l in lines if l['category'] == code]
                if not sel:
                    continue
                groups.append({
                    'label': cat_label.get(code, _('Not Categorised')), 'lines': sel,
                    'amount': sum(l['amount'] for l in sel),
                    'paid': sum(l['paid'] or 0.0 for l in sel), 'due': sum(l['due'] or 0.0 for l in sel),
                })
            for l in lines:
                if l['in_actual']:
                    key = (l['account_code'], l['account'])
                    ledger[key] = ledger.get(key, 0.0) + l.get('ledger_amount', l['amount'])
                elif l['note']:
                    exceptions.append(_('%(ref)s %(item)s %(amount)s: %(note)s', ref=l['ref'], item=l['item'],
                                        amount='{:,.2f}'.format(l['amount']), note=l['note']))
            state, state_label = self._status(row.budget_amount, row.actual_amount)
            if state == 'nobudget':
                exceptions.append(_('%(task)s (%(project)s): actual %(amount)s with no budget.', task=row.label,
                                    project=row.project_id.display_name or '', amount='{:,.2f}'.format(row.actual_amount)))
            elif state == 'over':
                exceptions.append(_('%(task)s (%(project)s): over budget by %(amount)s.', task=row.label,
                                    project=row.project_id.display_name or '',
                                    amount='{:,.2f}'.format(row.actual_amount - row.budget_amount)))
            source = sheets[:1].budget_source if 'budget_source' in Sheet._fields and sheets else False
            task = {
                'label': row.label, 'project': row.project_id.display_name or _('No Project'),
                'sheets': ', '.join(sheets.mapped('display_name')),
                'stage': ', '.join(sorted({stages.get(s.stage, s.stage) for s in sheets if 'stage' in s._fields and s.stage})),
                'budget_from': _('Task Budget') if source == 'task_budget' else _('Cost Sheet Plan'),
                'budget': row.budget_amount, 'po_value': po_value, 'po_open': po_open,
                'material': row.actual_material, 'labour': row.actual_labour, 'overhead': row.actual_overhead,
                'actual': row.actual_amount, 'paid': row.paid_amount, 'due': row.balance_amount,
                'variance': row.budget_amount - row.actual_amount,
                'pct': row.actual_amount / row.budget_amount * 100 if row.budget_amount else None,
                'state': state, 'state_label': state_label, 'categories': cats, 'groups': groups,
                'line_count': len(lines),
            }
            tasks.append(task)
            proj = projects.setdefault(task['project'], dict.fromkeys(grand, 0.0, ) | {'name': task['project'], 'tasks': []})
            proj['tasks'].append(task)
            for k in grand:
                proj[k] += task[k]
                grand[k] += task[k]
        project_list = sorted(projects.values(), key=lambda p: p['name'])
        for p in project_list:
            p['count'] = len(p['tasks'])
            p['state'], p['state_label'] = self._status(p['budget'], p['actual'])
            p['variance'] = p['budget'] - p['actual']
        ledger_total = sum(ledger.values())

        def group_of(code):
            if code.startswith('1.01.07'):
                return _('Capital Work in Progress')
            if code.startswith('1'):
                return _('Asset')
            if code.startswith(('4', '5', '6')):
                return _('Profit and Loss')
            return _('Other') if code else _('Stock')
        ledger_rows = sorted(({'code': c, 'name': n, 'group': group_of(c), 'amount': v,
                               'share': v / ledger_total * 100 if ledger_total else 0.0}
                              for (c, n), v in ledger.items()), key=lambda r: (r['group'], -r['amount']))
        data.update({
            'detail_projects': project_list, 'detail_grand': dict(grand, variance=grand['budget'] - grand['actual']),
            'detail_ledger': ledger_rows, 'detail_ledger_total': ledger_total, 'detail_exceptions': exceptions,
            'detail_attention': (sum(1 for t in tasks if t['state'] == 'nobudget'),
                                 sum(1 for t in tasks if t['state'] == 'over')),
            'company_name': self.company_id.name,
            'detail_task_count': len(tasks),
        })
        return data

    def _export_task_hierarchy_excel(self):
        """Task-wise Cost Report in one sheet, as a hierarchy: Project > Task > Category >
        posted lines, with Excel outline levels so each level folds; then the ledger tie-out
        and the exceptions under it."""
        data = self._task_detail_data()
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {'in_memory': True})
        ws = wb.add_worksheet(_('Task-wise Cost Report'))
        dark, mid, light, red = '#0C3A3C', '#D5E4E4', '#EEF4F4', '#B3362C'
        money = '#,##0.00;[Red]-#,##0.00;"-"'

        def fmt(**kw):
            return wb.add_format(dict({'font_name': 'Arial', 'font_size': 9, 'valign': 'top'}, **kw))
        f_company = fmt(bold=True, font_size=16, font_color='#444444', align='center')
        f_address = fmt(font_color='#666666', align='center')
        f_title = fmt(bold=True, font_size=13, font_color=dark, align='center')
        f_label, f_right = fmt(bold=True), fmt(italic=True, align='right')
        f_kpi_l = fmt(font_size=8, font_color='#5F6F70', border=1, border_color='#D3DFDF')
        f_kpi_v = fmt(bold=True, font_size=11, num_format=money, border=1, border_color='#D3DFDF')
        f_head = fmt(bold=True, bg_color=dark, font_color='white', border=1, text_wrap=True, valign='vcenter')
        f_head_r = fmt(bold=True, bg_color=dark, font_color='white', border=1, text_wrap=True, valign='vcenter', align='right')
        f_section = fmt(bold=True, font_size=11, font_color=dark)
        f_note = fmt(italic=True, font_color='#5F6F70')
        level_style = {
            'project': dict(bold=True, font_size=10, bg_color=mid, top=1, bottom=1),
            'task': dict(bold=True, bg_color=light, bottom=1, bottom_color='#C9D8D8'),
            'cat': dict(bold=True, italic=True, font_color=dark, bottom=1, bottom_color='#E1EAEA'),
            'line': dict(bottom=1, bottom_color='#EEF2F2'),
            'lineout': dict(bottom=1, bottom_color='#EEF2F2', font_color='#8A6D1F'),
            'total': dict(bold=True, font_size=10, bg_color='#E6EFEF', top=2, top_color=dark),
        }
        cache = {}

        def f(level, kind='text', indent=0):
            key = (level, kind, indent)
            if key not in cache:
                opts = dict(level_style[level])
                if kind == 'money':
                    opts['num_format'] = money
                elif kind == 'qty':
                    opts['num_format'] = '#,##0.00;-#,##0.00;""'
                elif kind == 'pct':
                    opts['num_format'] = '0.0"%"'
                elif kind == 'date':
                    opts['num_format'] = 'dd-mmm-yyyy'
                if indent:
                    opts['indent'] = indent
                cache[key] = fmt(**opts)
            return cache[key]

        # columns: A name | B date | C document | D vendor | E GL account | F qty | G unit | H rate
        #          I budget | J material | K labour | L overhead | M actual | N paid | O payable
        #          P variance | Q % used | R status / note
        heads = [_('Project / Task / Item'), _('Date'), _('Document'), _('Vendor'), _('GL Account'),
                 _('Qty'), _('Unit'), _('Rate'), _('Budget'), _('Material'), _('Labour'), _('Overhead'),
                 _('Actual Total'), _('Paid'), _('Payable'), _('Variance'), _('% Used'), _('Status / Note')]
        widths = [44, 11, 19, 24, 30, 9, 7, 11, 14, 13, 13, 13, 14, 14, 13, 14, 8, 26]
        last = len(heads) - 1
        for c, w in enumerate(widths):
            ws.set_column(c, c, w)
        ws.outline_settings(True, False, True, False)  # summary rows above their details

        company = self.company_id
        address = ', '.join(p.strip(' ,') for p in (company.street, company.street2, company.city,
                                                    company.state_id.name, company.country_id.name)
                            if p and p.strip(' ,'))
        if company.phone:
            address = '%s  |  %s' % (address, company.phone) if address else company.phone
        ws.merge_range(0, 0, 0, last, company.name or '', f_company)
        ws.merge_range(1, 0, 1, last, address, f_address)
        ws.merge_range(3, 0, 3, last, data['title'].upper(), f_title)
        ws.write(5, 0, '%s %s' % (_('Project:') if data['project'] else _('Projects:'), data['projects']), f_label)
        ws.write(6, 0, '%s %s' % (_('Tasks:'), data['tasks']), f_label)
        ws.write(7, 0, '%s %s' % (_('Period:'), data['period']), f_label)
        ws.write(5, last, _('Amounts in %s', data['currency']), f_right)
        ws.write(6, last, _('Posted documents only'), f_right)

        g = data['detail_grand']
        kpis = [(_('Budget'), g['budget']), (_('Open PO'), g['po_open']), (_('Actual Cost'), g['actual']),
                (_('Paid'), g['paid']), (_('Payable'), g['due']), (_('Variance'), g['variance'])]
        for i, (label, value) in enumerate(kpis):
            col = 8 + i
            ws.write(9, col, label.upper(), f_kpi_l)
            ws.write_number(10, col, value, f_kpi_v)
        nob, over = data['detail_attention']
        ws.write(9, 14, _('NEEDS ATTENTION'), f_kpi_l)
        ws.write(10, 14, _('%(nob)s no budget, %(over)s over', nob=nob, over=over),
                 fmt(bold=True, font_color=red, border=1, border_color='#D3DFDF'))

        head_row = 12
        for c, h in enumerate(heads):
            ws.write(head_row, c, h, f_head_r if 5 <= c <= 16 and c != 6 else f_head)
        ws.set_row(head_row, 28)
        ws.freeze_panes(head_row + 1, 1)
        r = head_row + 1

        def figures(level, row, values, opts=None):
            """values: dict col -> number for the money columns I..P"""
            for c in range(8, 16):
                v = values.get(c)
                if v is None:
                    ws.write_blank(row, c, None, f(level, 'money'))
                else:
                    ws.write_number(row, c, v, f(level, 'money'))

        def summary_row(level, name, indent, item, outline):
            nonlocal r
            ws.write(r, 0, name, f(level, 'text', indent))
            for c in range(1, 8):
                ws.write_blank(r, c, None, f(level))
            figures(level, r, {8: item['budget'], 9: item['material'], 10: item['labour'],
                               11: item['overhead'], 12: item['actual'], 13: item['paid'],
                               14: item['due'], 15: item['budget'] - item['actual']})
            pct = item['actual'] / item['budget'] * 100 if item['budget'] else None
            ws.write_number(r, 16, pct, f(level, 'pct')) if pct is not None else ws.write(r, 16, '-', f(level))
            ws.write(r, 17, item.get('state_label', ''), f(level))
            ws.set_row(r, None, None, {'level': outline} if outline else {})
            r += 1

        cat_col = {'material': 9, 'labour': 10, 'overhead': 11}
        cat_code = {label: code for code, label in self.CATEGORIES}
        for p in data['detail_projects']:
            summary_row('project', p['name'], 0, p, 0)
            for t in p['tasks']:
                summary_row('task', t['label'], 1, t, 1)
                cats = {c['label']: c for c in t['categories']}
                for grp in t['groups']:
                    code = cat_code.get(grp['label'])
                    c_info = cats.get(grp['label'])
                    ws.write(r, 0, grp['label'], f('cat', 'text', 2))
                    for c in range(1, 8):
                        ws.write_blank(r, c, None, f('cat'))
                    vals = {13: grp['paid'], 14: grp['due']}
                    if c_info:
                        vals.update({8: c_info['budget'], 12: c_info['actual'], 15: c_info['variance']})
                        if code:
                            vals[cat_col[code]] = c_info['actual']
                    else:
                        vals[12] = 0.0
                    figures('cat', r, vals)
                    if c_info and c_info['pct'] is not None:
                        ws.write_number(r, 16, c_info['pct'], f('cat', 'pct'))
                    else:
                        ws.write(r, 16, '-', f('cat'))
                    ws.write(r, 17, '' if code else _('Not in Actual'), f('cat'))
                    ws.set_row(r, None, None, {'level': 2})
                    r += 1
                    for l in grp['lines']:
                        lv = 'line' if l['in_actual'] else 'lineout'
                        name = l['item'] + (' (%s)' % l['desc'] if l['desc'] else '')
                        ws.write(r, 0, name, f(lv, 'text', 3))
                        if l['date']:
                            ws.write_datetime(r, 1, fields.Datetime.to_datetime(l['date']), f(lv, 'date'))
                        else:
                            ws.write_blank(r, 1, None, f(lv, 'date'))
                        ws.write(r, 2, l['ref'] or '', f(lv))
                        ws.write(r, 3, l['partner'] or '', f(lv))
                        ws.write(r, 4, ('%s %s' % (l['account_code'], l['account'])).strip(), f(lv))
                        ws.write_number(r, 5, l['qty'] or 0.0, f(lv, 'qty'))
                        ws.write(r, 6, l['uom'] or '', f(lv))
                        ws.write_number(r, 7, l['rate'] or 0.0, f(lv, 'money'))
                        vals = {12: l['amount']}
                        if l['category'] in cat_col:
                            vals[cat_col[l['category']]] = l['amount']
                        if l['paid'] is not None:
                            vals[13], vals[14] = l['paid'], l['due']
                        figures(lv, r, vals)
                        ws.write_blank(r, 16, None, f(lv))
                        ws.write(r, 17, l['note'] or '', f(lv))
                        ws.set_row(r, None, None, {'level': 3})
                        r += 1
        # grand total
        ws.write(r, 0, _('Total'), f('total'))
        for c in range(1, 8):
            ws.write_blank(r, c, None, f('total'))
        figures('total', r, {8: g['budget'], 9: g['material'], 10: g['labour'], 11: g['overhead'],
                             12: g['actual'], 13: g['paid'], 14: g['due'], 15: g['variance']})
        pct = g['actual'] / g['budget'] * 100 if g['budget'] else None
        ws.write_number(r, 16, pct, f('total', 'pct')) if pct is not None else ws.write(r, 16, '-', f('total'))
        ws.write_blank(r, 17, None, f('total'))
        r += 3

        # ledger tie-out
        ws.write(r, 0, _('Where the actual cost sits in the ledger'), f_section)
        ws.write(r + 1, 0, _('Actual cost by GL account, to tie this report to the trial balance.'), f_note)
        r += 2
        for c, h in enumerate([_('GL Account'), _('Group'), _('Actual'), _('Share %')]):
            ws.write(r, [0, 4, 12, 16][c], h, f_head_r if c >= 2 else f_head)
        r += 1
        for row in data['detail_ledger']:
            ws.write(r, 0, '%s %s' % (row['code'], row['name']), f('line'))
            ws.write(r, 4, row['group'], f('line'))
            ws.write_number(r, 12, row['amount'], f('line', 'money'))
            ws.write_number(r, 16, row['share'], f('line', 'pct'))
            r += 1
        ws.write(r, 0, _('Total Actual'), f('total'))
        ws.write_blank(r, 4, None, f('total'))
        ws.write_number(r, 12, data['detail_ledger_total'], f('total', 'money'))
        ws.write_number(r, 16, 100.0, f('total', 'pct'))
        r += 3

        if data['detail_exceptions']:
            ws.write(r, 0, _('Exceptions'), f_section)
            for i, text in enumerate(data['detail_exceptions'], start=1):
                ws.write(r + i, 0, '- %s' % text, fmt())
            r += len(data['detail_exceptions']) + 3

        sign = fmt(bold=True, top=1, align='center')
        for col, label in ((0, _('Prepared By')), (8, _('Reviewed By')), (13, _('Approved By'))):
            ws.merge_range(r, col, r, col + 3, label, sign)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(head_row)
        wb.close()
        self.write({'file_data': base64.b64encode(buf.getvalue()), 'file_name': '%s.xlsx' % data['title']})
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=%s&id=%s&field=file_data&filename_field=file_name&download=true'
                   % (self._name, self.id),
            'target': 'self',
        }

    @api.model
    def _money(self, value):
        return '{:,.2f}'.format(value) if value else '-'
