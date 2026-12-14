from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IssueRequistion(models.Model):
    _name = 'issue.requistion'
    _description = 'Issue Requistion'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    @api.model
    def _default_picking_type(self):
        return self._get_picking_type(self.env.context.get('company_id') or self.env.company.id)

    request_by_id = fields.Many2one('res.users', default=lambda self: self.env.user, tracking=True)
    name = fields.Char(string="Service Number", readonly=True, required=True, copy=False, default='New', tracking=True)
    date = fields.Datetime(required=True, default=fields.Datetime.now, tracking=True)
    schedule_date = fields.Date(string='Schedule Date')
    operation_type = fields.Selection([('transfer', 'Transfer'), ('consumption', 'Consumption')], 'Operation',
                                      required=True, tracking=True)
    company_id = fields.Many2one('res.company', string="Company", default=lambda self: self.env.company, tracking=True)
    # branch_id = fields.Many2one('res.branch', string="Branch", default=lambda self: self.env.user.branch_id, tracking=True)
    location_id = fields.Many2one('stock.location', 'Source Location', domain="[('usage','=','internal')]",
                                  check_company=True, tracking=True)
    location_dest_id = fields.Many2one('stock.location', 'Destination Location', domain="[('usage','=','internal')]",
                                       check_company=True, tracking=True)
    picking_type_id = fields.Many2one('stock.picking.type', 'Operation Type',
                                      default=_default_picking_type, domain="[('code','=','internal')]")

    warehouse_id = fields.Many2one('stock.warehouse', ondelete='restrict', tracking=True)
    line_ids = fields.One2many('issue.requistion.line', 'issue_requistion_id', copy=True, tracking=True)
    state = fields.Selection([('draft', 'Draft'), ('valid', 'Valid'), ('issue', 'Issued')],
                             string='Status', default='draft', tracking=True)
    maintenance_request_id = fields.Many2one('maintenance.request')

    @api.onchange('warehouse_id')
    def _onchange_warehouse_id(self):
        # Warehouse was previously a display-only field with no effect; default the Source
        # Location to it, matching what the field visually implies for a Transfer.
        if self.warehouse_id and (not self.location_id or self.location_id.warehouse_id != self.warehouse_id):
            self.location_id = self.warehouse_id.lot_stock_id

    @api.onchange('location_dest_id')
    def _onchange_location_dest_id(self):
        # The line-level Location is what the stock picking actually uses as its move
        # destination (see _get_stock_picking_lines) - keep it in sync with the header so a
        # line left blank there doesn't silently produce a move with the wrong destination.
        for line in self.line_ids:
            line.location_dest_id = self.location_dest_id


    @api.model
    def _get_picking_type(self, company_id):
        picking_type = self.env['stock.picking.type'].search(
            [('code', '=', 'internal'), ('warehouse_id.company_id', '=', company_id)])
        if not picking_type:
            picking_type = self.env['stock.picking.type'].search(
                [('code', '=', 'internal'), ('warehouse_id', '=', False)])
        return picking_type[:1]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'issue.requestion') or 'New'
        result = super().create(vals_list)
        return result


    def _get_stock_transaction_lines(self):
        lines = []
        for line in self.line_ids:
            rec_dict = {
                'product_id': line.product_id.id,
                'product_uom_id': line.uom_id.id,
                'scrap_qty': line.quantity,
                'total_req_qty': line.quantity,
                'check_req': True,
                # Without this, stock.transaction.action_create_moves() rejects the line
                # outright ("Please select a Source Location") and no move ever gets made.
                'source_location_id': self.location_id.id or False,
                'analytic_account_id': line.analytic_account_id.id or False,
                # 'analytic_tag_ids': [(6, 0, line.analytic_tag_ids.ids)] or False,
                'memo_text': line.memo_text or False
            }
            lines.append((0, 0, rec_dict))
        return lines

    def _get_stock_transaction(self):
        rec_dict = {'date': self.date,
                    'request_by_id': self.request_by_id.id or False,
                    'type': 'issue',
                    'legacy_ref_no': self.name,
                    'location_id': self.location_id.id or False,
                    'company_id': self.company_id.id or False,
                    # 'branch_id': self.branch_id.id or False,
                    'state': 'draft',
                    'line_ids': self._get_stock_transaction_lines()
                    }

        return rec_dict


    def _create_transaction_stock(self):
        stock_transaction = self.env['stock.transaction'].create(self._get_stock_transaction())
        return stock_transaction

    def _get_stock_picking_lines(self):
        lines = []
        for line in self.line_ids:
            rec_dict = {
                'product_id': line.product_id.id,
                'product_uom': line.uom_id.id or False,
                'product_uom_qty': line.quantity or False,
                # 'branch_id': line.issue_requistion_id.branch_id.id or False,
                'location_id': line.issue_requistion_id.location_id.id or False,
                # Fall back to the header's Destination Location if the line's own Location
                # was left blank, instead of silently creating a move with no destination.
                'location_dest_id': (line.location_dest_id or line.issue_requistion_id.location_dest_id).id or False,
                'description_picking': line.product_id.name

            }
            lines.append((0, 0, rec_dict))
        return lines

    def _get_stock_picking(self):

        rec_dict = {'scheduled_date': self.date,
                    'location_id': self.location_id.id or False,
                    'location_dest_id': self.location_dest_id.id or False,
                    # 'branch_id': self.branch_id.id or False,
                    'origin': self.name or False,
                    'picking_type_id': self.picking_type_id.id or False,
                    'state': 'draft',
                    'move_ids': self._get_stock_picking_lines()
                    }

        return rec_dict

    def _create_stock_picking(self):
        stock_picking = self.env['stock.picking'].create(self._get_stock_picking())
        return stock_picking.action_confirm()


    def _form_missing(self):
        """Labels of what still has to be filled in before Confirm / Valid."""
        self.ensure_one()
        missing = []
        if not self.operation_type:
            missing.append(_('Operation'))
        if not self.location_id:
            missing.append(_('Source Location'))
        if not self.line_ids:
            missing.append(_('Products: add at least one product'))
        for line in self.line_ids.filtered(lambda l: l.quantity <= 0):
            missing.append(_('Quantity of %s', line.product_id.display_name))
        return missing

    def _check_product_lines(self):
        """No confirming / issuing until the form is filled in."""
        for rec in self:
            missing = rec._form_missing()
            if missing:
                raise UserError(_("Please fill in before confirming %(doc)s:\n\n- %(fields)s",
                                  doc=rec.display_name, fields='\n- '.join(missing)))

    def action_set_confirm(self):
        self._check_product_lines()
        return self.write({'state': 'valid'})

    def action_set_issued(self):
        self._check_product_lines()
        if self.maintenance_request_id:
            self.maintenance_request_id.line_ids = self._get_lines()
        if self.operation_type == 'consumption':
            stock_transaction = self._create_transaction_stock()
            # Creating the stock.transaction only leaves it in draft - nothing actually
            # happens to stock until it's confirmed. Without this, the requisition reaches
            # "Issued" but On Hand quantity never moves.
            result = stock_transaction.action_create_moves()
            if isinstance(result, dict) and result.get('type') == 'ir.actions.act_window':
                # Insufficient quantity dialog from action_create_moves(): show it and
                # don't mark this requisition Issued, since the stock move didn't happen.
                return result
            for rec in self.line_ids:
                stock_transaction_line = rec.env['stock.transaction.line'].search(
                    [('product_id', '=', rec.product_id.id)])
                stock_transaction_line.fecth_product_location()
            return self.write({'state': 'issue'})
        else:
            missing = []
            if not self.location_dest_id:
                missing.append(_("Destination Location"))
            if not self.picking_type_id:
                missing.append(_("Operation Type"))
            if missing:
                raise ValidationError(
                    _("Please enter %s before issuing.") % _(" and ").join(missing))
            self._create_stock_picking()
            return self.write({'state': 'issue'})

    def _get_lines(self):
        lines = []
        for rec in self.line_ids:
            lines.append((0, 0, {'product_id': rec.product_id.id,
                                 'uom_id': rec.uom_id.id,
                                 'quantity': rec.quantity,
                                 }))
        return lines

    @api.constrains('date')
    def _check_date(self):
        if self.date > fields.Datetime.now():
            raise ValidationError("Future Time and Date can't be selected")



class IssueRequistionLine(models.Model):
    _name = 'issue.requistion.line'
    _inherit = ['mail.thread']
    _description = 'Issue Requistion Line'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            if record.issue_requistion_id:
                record.issue_requistion_id.message_post(body=_("Product added: %s (Qty: %s)") % (record.product_id.display_name, record.quantity))
        return records

    def write(self, vals):
        if 'product_id' in vals or 'quantity' in vals:
            for record in self:
                product = self.env['product.product'].browse(vals.get('product_id', record.product_id.id))
                qty = vals.get('quantity', record.quantity)
                record.issue_requistion_id.message_post(body=_("Product updated: %s (Qty: %s)") % (product.display_name, qty))
        return super().write(vals)

    def _child_location_id(self):
        return self.env.context.get('location_dest_id')

    issue_requistion_id = fields.Many2one('issue.requistion', tracking=True)
    product_id = fields.Many2one('product.product', 'Product', required=True, tracking=True)
    uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', string="UoM", store=True, readonly=False, tracking=True)
    quantity = fields.Float(string="Quantity", default=1.0, tracking=True)
    onhand_quantity = fields.Float('On-hand Quantity', tracking=True)
    analytic_account_id = fields.Many2one('account.analytic.account', string='Analytic Account', tracking=True)
    location_dest_id = fields.Many2one('stock.location', 'Location', tracking=True)
    # analytic_tag_ids = fields.Many2many('account.analytic.tag', string='Analytic Tags')
    memo_text = fields.Char(string="Remarks", tracking=True)
    cost_center_id = fields.Many2one(
        'account.cost.center',
        string='Cost Center', tracking=True)
    #
    @api.onchange('product_id')
    def onchange_onhand_quantity(self):
        for rec in self:
            # New line on a Transfer: default this row's destination from the header, so
            # _get_stock_picking_lines never has to fall back on a blank one.
            if rec.issue_requistion_id.operation_type == 'transfer' and not rec.location_dest_id:
                rec.location_dest_id = rec.issue_requistion_id.location_dest_id
            if rec.product_id:
                # Scoped to the requisition's own Source Location - the qty available
                # everywhere else in the company isn't what's actually issuable from here.
                source_location = rec.issue_requistion_id.location_id
                domain = [('product_id', '=', rec.product_id.id)]
                domain += [('location_id', '=', source_location.id)] if source_location \
                    else [('location_id.usage', '=', 'internal')]
                rec.onhand_quantity = sum(self.env['stock.quant'].search(domain).mapped('quantity'))

