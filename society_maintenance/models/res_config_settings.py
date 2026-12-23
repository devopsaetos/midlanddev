from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    maintenance_payment_journal_id = fields.Many2one(
        'account.journal',
        readonly=False,
        related='company_id.maintenance_payment_journal_id',
        string='Maintenance Payment Journal',
        domain="[('type', 'in', ('cash', 'bank')), ('company_id', '=', company_id)]",
    )
    maintenance_product_id = fields.Many2one(
        'product.product',
        string='Maintenance Charges Product',
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
        config_parameter='society_maintenance.maintenance_product_id',
    )
    society_product_id = fields.Many2one(
        'product.product',
        string='Electricity / Service Product',
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
        config_parameter='society_maintenance.society_product_id',
    )
    maintenance_invoice_journal_id = fields.Many2one(
        'account.journal',
        readonly=False,
        related='company_id.account_journal_id',
        string='Maintenance Invoice Journal',
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
    )

    auto_utility_bills = fields.Boolean(
        string='Automatic Utility Bills',
        default=True,
        config_parameter='society_maintenance.auto_utility_bills',
    )
    auto_utility_day = fields.Integer(
        string='Generate From Day',
        default=1,
        config_parameter='society_maintenance.auto_utility_day',
    )
    auto_utility_due_day = fields.Integer(
        string='Due On Day',
        default=10,
        config_parameter='society_maintenance.auto_utility_due_day',
    )

    def set_values(self):
        super().set_values()
        if self.maintenance_payment_journal_id:
            self.env.company.sudo().maintenance_payment_journal_id = self.maintenance_payment_journal_id
            self.maintenance_payment_journal_id.sudo().show_in_maintenance = True

    def action_generate_utility_bills_now(self):
        """Generate this month's Draft utility bills immediately for all configured societies."""
        self.execute()
        report = self.env['maintenance.bill.generate']._cron_generate_utility_bills(force=True)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Utility bills generated'),
                'message': '\n'.join(report),
                'sticky': True,
                'next': self.env.ref('society_maintenance.action_maintenance_bill_utility').read()[0],
            },
        }
