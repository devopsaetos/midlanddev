# -*- coding: utf-8 -*-
{
    'name': 'Maintenance',
    'version': '19.0.1.2.1',
    'category': 'Real Estate / Maintenance',
    'summary': 'Unified society maintenance billing, auto-cron, payments, daily recovery batches, exemptions, operations, and reporting',
    'description': """
Maintenance (Consolidated)
==================================
Replaces 12 legacy maintenance_* modules with one clean, easy-to-use Odoo 19 module:
- Preserved Monthly Bills workflow (Utility Bills, Electricity Bills, All Bills, Excel Import)
- Start-of-Month Auto Utility Bill Cron (enabled by default, Draft mode, catch-up safe)
- Counter Payments (Single / Advance) & Daily Recovery Batches with Multi-House Unpaid Invoice Picker
- Exemptions, Exemption Withdrawals, Unit Type Changes, Agent Assignment & Mobile App RPC APIs
- Unified Helpdesk <-> Maintenance Requests & Tools Allocation
- All 6 active PDF/XLSX Reports & House Statement Inquiry under one clean Reports menu
    """,
    'author': 'Aetos Technology / Midland Developers',
    'website': 'https://www.aetostechnology.com',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'mail',
        'portal',
        'account',
        'account_asset',
        'helpdesk',
        'maintenance',
        'stock',
        'real_estate',
        'default_payment',
        'file_financials',
        'purchase_requisitions',
    ],
    'external_dependencies': {
        'python': ['openpyxl', 'xlsxwriter'],
    },
    'data': [
        # Security
        'security/res_groups.xml',
        'security/ir.model.access.csv',
        'security/ir_rule.xml',
        # Data
        'data/ir_sequence.xml',
        'data/ir_config_parameter.xml',
        'data/ir_cron.xml',
        'data/product_data.xml',
        # Reports & Paperformats (loaded before views/wizards referencing report actions)
        'report/paperformat.xml',
        'report/payment_receipt.xml',
        'report/maintenance_bill_report.xml',
        'report/maintenance_batch_report.xml',
        'report/maintenance_charges_report.xml',
        'report/collection_report.xml',
        'report/recovery_report.xml',
        'report/invoice_report.xml',
        'report/statement_inquiry_report.xml',
        # Views (Core & Extensions)
        'views/menu.xml',
        'views/maintenance_charges_type.xml',
        'views/maintenance_charges.xml',
        'views/electricity_charges.xml',
        'views/utility_charges.xml',
        'views/utility_bill_batch.xml',
        'views/electricity_bill_batch.xml',
        'wizard/generate_bills.xml',  # must load before maintenance_bill.xml (button refs its action)
        'wizard/maintenance_excel_import.xml',  # must load before maintenance_bill.xml (button refs its action)
        'views/maintenance_bill.xml',
        'views/maintenance_charges_payment.xml',
        'views/daily_maintenance_batch.xml',
        'wizard/select_conversion_plots.xml',
        'views/change_unit_type.xml',
        'views/maintenance_exemption.xml',
        'views/maintenance_exemption_withdrawal.xml',
        'views/tools_allocation.xml',
        'views/helpdesk_ticket.xml',
        'views/maintenance_request.xml',
        'views/purchase_requisition_ext.xml',
        'views/file_ext.xml',
        'views/account_move_ext.xml',
        'views/account_journal_ext.xml',
        'views/res_users_ext.xml',
        'views/product_template_ext.xml',
        'views/res_config_settings.xml',
        # Wizards
        'wizard/assign_agent.xml',
        'wizard/select_daily_batch_invoices.xml',
        'wizard/search_record.xml',
        'wizard/maintenance_charges_report_wizard.xml',
        'wizard/collection_report_wizard.xml',
        'wizard/recovery_report_wizard.xml',
        'wizard/invoice_report_wizard.xml',
        'wizard/statement_inquiry_wizard.xml',
        'wizard/summary_report_wizard.xml',
        'wizard/month_wise_report_wizard.xml',
        'wizard/payment_summary_wizard.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'society_maintenance/static/src/js/manual_save_form.js',
        ],
    },
    'installable': True,
    'application': True,
}
