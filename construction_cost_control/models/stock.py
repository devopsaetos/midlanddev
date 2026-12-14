# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class StockTransaction(models.Model):
    _inherit = 'stock.transaction'

    cost_move_ids = fields.Many2many(
        'account.move', string='Cost Entries', compute='_compute_cost_move_ids')

    def _compute_cost_move_ids(self):
        for rec in self:
            rec.cost_move_ids = rec.line_ids.cost_move_id

    @api.constrains('project_id', 'task_id', 'company_id')
    def _check_construction_refs(self):
        for rec in self:
            if rec.task_id and rec.task_id.project_id != rec.project_id:
                raise ValidationError(_('Task "%(task)s" does not belong to Project "%(project)s".',
                                        task=rec.task_id.name, project=rec.project_id.name or '-'))
            if rec.project_id.company_id and rec.company_id and rec.project_id.company_id != rec.company_id:
                raise ValidationError(_('Project "%s" belongs to another company.') % rec.project_id.name)

    def _fill_cost_sheet(self):
        """Lines without a Cost Sheet take the transaction task's one - or, with a project
        and no task, the Project Cost Sheet."""
        for rec in self.filtered(lambda t: t.task_id or t.project_id):
            sheet = self.env['task.cost.sheet']._sheet_for(rec.project_id, rec.task_id)
            if sheet:
                rec.line_ids.filtered(lambda l: not l.task_cost_sheet_id and l.state == 'draft').write(
                    {'task_cost_sheet_id': sheet.id})

    def action_create_moves(self):
        self._fill_cost_sheet()
        draft_lines = self.line_ids.filtered(lambda l: l.state == 'draft')
        result = super().action_create_moves()
        if isinstance(result, dict) and result.get('type') == 'ir.actions.act_window':
            return result
        draft_lines.filtered(lambda l: l.state == 'confirm' and l.task_cost_sheet_id)._post_consumption_cost()
        return result

    def action_cancel_consumption(self):
        """Undo a done consumption: stock goes back to the site location, the cost entry is
        reversed and the lines drop off the Cost Sheet's Actual Material."""
        for rec in self:
            if rec.state != 'confirm':
                raise UserError(_('Only done transactions can be cancelled.'))
            moves = self.env['stock.move'].sudo().search([
                ('stock_transaction_id', '=', rec.id), ('state', '=', 'done')])
            for move in moves:
                back = move.copy({
                    'location_id': move.location_dest_id.id,
                    'location_dest_id': move.location_id.id,
                    'origin': _('Cancel %s') % (rec.name,),
                    'move_line_ids': [(0, 0, {
                        'product_id': move.product_id.id,
                        'product_uom_id': move.product_uom.id,
                        'quantity': move.quantity,
                        'location_id': move.location_dest_id.id,
                        'location_dest_id': move.location_id.id,
                    })],
                    'picked': True,
                })
                back._action_done()
            posted = rec.line_ids.cost_move_id.filtered(lambda m: m.state == 'posted')
            if posted:
                posted._reverse_moves(
                    [{'ref': _('Reversal of %s') % rec.name, 'date': fields.Date.context_today(rec)}],
                    cancel=True)
            rec.write({'state': 'cancelled'})
            rec.message_post(body=_('Consumption cancelled: stock returned to site and cost entries reversed.'))
        return True

    def action_view_cost_moves(self):
        self.ensure_one()
        return {
            'name': _('Cost Entries'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.cost_move_ids.ids)],
        }


class StockTransactionLine(models.Model):
    _inherit = 'stock.transaction.line'

    # material cost this line put on its Cost Sheet (issue/transfer out +, return -)
    consumed_value = fields.Float(string='Consumed Value', readonly=True, copy=False)
    transaction_date = fields.Datetime(related='transaction_id.date', string='Date')
    transaction_type = fields.Selection(related='transaction_id.type', string='Type')
    cost_move_id = fields.Many2one('account.move', string='Cost Entry', readonly=True, copy=False)
    construction_project_id = fields.Many2one(related='task_cost_sheet_id.project_id', store=True,
                                              string='Construction Project')
    construction_task_id = fields.Many2one(related='task_cost_sheet_id.task_id', store=True,
                                           string='Construction Task')

    @api.constrains('task_cost_sheet_id')
    def _check_cost_sheet_task(self):
        for line in self.filtered('task_cost_sheet_id'):
            task = line.transaction_id.task_id
            project = line.transaction_id.project_id
            if task and line.task_cost_sheet_id.task_id != task:
                raise ValidationError(_('Cost Sheet "%(sheet)s" is not the Cost Sheet of task "%(task)s".',
                                        sheet=line.task_cost_sheet_id.display_name, task=task.name))
            if project and line.task_cost_sheet_id.project_id != project:
                raise ValidationError(_('Cost Sheet "%(sheet)s" does not belong to Project "%(project)s".',
                                        sheet=line.task_cost_sheet_id.display_name, project=project.name))

    def _consumption_sign(self):
        return 1 if self.transaction_id.type in ('issue', 'transfer_out') else -1

    def _post_consumption_cost(self):
        """Value each consumed line from its stock move and, unless stock valuation already
        booked it, post the internal cost entry: Dr material cost (project analytic) /
        Cr stock valuation."""
        for line in self:
            moves = self.env['stock.move'].sudo().search([
                ('stock_transaction_line_id', '=', line.id), ('state', '=', 'done')])
            unit = moves[:1].price_unit or line.product_id.standard_price
            qty = sum(moves.mapped('quantity')) or line.scrap_qty
            currency = (line.transaction_id.company_id or self.env.company).currency_id
            value = currency.round(unit * qty)
            value *= line._consumption_sign()
            vals = {'consumed_value': value}
            existing = moves.account_move_id.filtered(lambda m: m.state == 'posted')
            if existing:
                vals['cost_move_id'] = existing[:1].id
            elif value:
                vals['cost_move_id'] = line._create_cost_entry(abs(value), line._consumption_sign() > 0).id
            line.write(vals)
        self._cc_link_cost_entry()

    def _cc_link_cost_entry(self):
        """Book each consumption's journal entry on its Cost Sheet: the cost (CWIP) line - the
        debit of an issue, the credit of a return - gets the Cost Sheet, Project, Task, Stage and
        Cost Category Material, so it shows against the project's GL account. The entry is marked
        as a site consumption entry: the Cost Sheet counts this cost from the Stock Transaction
        (consumed_value), never again from the entry. Account, amounts and analytic stay as
        they are."""
        for line in self.filtered(lambda l: l.task_cost_sheet_id and l.cost_move_id):
            move = line.cost_move_id.sudo()
            if not move.cc_consumption_entry:
                move.write({'cc_consumption_entry': True})
            sign = line._consumption_sign()
            cost_lines = move.line_ids.filtered(
                lambda l: l.display_type == 'product' and l.balance * sign > 0
                and l.task_cost_sheet_id != line.task_cost_sheet_id)
            if cost_lines:
                cost_lines.with_context(cc_link_consumption_entry=True).write({
                    'task_cost_sheet_id': line.task_cost_sheet_id.id,
                    'construction_category': 'material',
                })

    def _create_cost_entry(self, amount, consume):
        self.ensure_one()
        transaction = self.transaction_id
        company = transaction.company_id or self.env.company
        cost_account = self.charge_type.account_control_id \
            or self.product_id.categ_id.property_account_expense_categ_id
        stock_account = self.product_id.categ_id.property_stock_valuation_account_id
        if not cost_account or not stock_account:
            raise UserError(_('Set the Charge Type account and the stock valuation account of the product '
                              'category for "%s" before consuming it.') % self.product_id.display_name)
        journal = company.account_stock_journal_id or self.env['account.journal'].search([
            ('type', '=', 'general'), ('company_id', '=', company.id)], limit=1)
        if not journal:
            raise UserError(_('No journal found to post the material cost entry.'))
        analytic = self.task_cost_sheet_id.analytic_account_id or self.analytic_account_id
        cost_line = {
            'name': _('%(ref)s: %(product)s consumed', ref=transaction.name, product=self.product_id.display_name),
            'account_id': cost_account.id,
            'debit': amount if consume else 0.0,
            'credit': 0.0 if consume else amount,
            'analytic_distribution': {str(analytic.id): 100} if analytic else False,
        }
        stock_line = {
            'name': cost_line['name'],
            'account_id': stock_account.id,
            'debit': 0.0 if consume else amount,
            'credit': amount if consume else 0.0,
        }
        move = self.env['account.move'].sudo().create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': company.id,
            'date': fields.Date.to_date(transaction.date) if transaction.date else fields.Date.context_today(self),
            'ref': '%s - %s' % (transaction.name, self.task_cost_sheet_id.task_id.name or self.task_cost_sheet_id.name or ''),
            'line_ids': [(0, 0, cost_line), (0, 0, stock_line)],
        })
        move._post()
        return move


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    construction_project_id = fields.Many2one('project.project', string='Construction Project', copy=False)
    construction_task_id = fields.Many2one('project.task', string='Construction Task', copy=False)


class StockMove(models.Model):
    _inherit = 'stock.move'

    construction_project_id = fields.Many2one('project.project', string='Construction Project', copy=False,
                                              index='btree_not_null')
    construction_task_id = fields.Many2one('project.task', string='Construction Task', copy=False,
                                           index='btree_not_null')


class IssueRequistion(models.Model):
    _inherit = 'issue.requistion'

    @api.constrains('project_id', 'task_id')
    def _check_construction_task(self):
        for rec in self:
            if rec.task_id and rec.task_id.project_id != rec.project_id:
                raise ValidationError(_('Task "%(task)s" does not belong to Project "%(project)s".',
                                        task=rec.task_id.name, project=rec.project_id.name or '-'))

    def _get_stock_picking(self):
        vals = super()._get_stock_picking()
        vals.update({
            'construction_project_id': self.project_id.id or False,
            'construction_task_id': self.task_id.id or False,
        })
        for command in vals.get('move_ids', []):
            command[2].update({
                'construction_project_id': self.project_id.id or False,
                'construction_task_id': self.task_id.id or False,
            })
        return vals
