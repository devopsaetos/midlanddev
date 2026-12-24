from odoo import api, fields, models


class MaintenanceChargesReport(models.AbstractModel):
    _name = 'report.society_maintenance.maintenance_charges_pdf'
    _description = 'Maintenance Charges Report (PDF)'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizards = self.env['maintenance.charges.report.wizard'].browse(docids)
        reports = []
        for wizard in wizards:
            rows = wizard._rows()
            company = wizard.society_id.sudo().company_id or self.env.company
            reports.append({
                'title': wizard._report_title(),
                # Group company, as on the Receivables report letterhead.
                'company': (company.root_id or company).sudo(),
                'month_label': wizard._month_label(),
                'scope': ' / '.join(filter(None, [wizard.phase_id.name, wizard.sector_id.name])),
                'rows': rows,
                'totals': wizard._totals(rows),
                'sizes': wizard._size_summary(rows),
                'note': wizard._surcharge_note(rows),
            })
        return {
            'doc_ids': docids,
            'doc_model': 'maintenance.charges.report.wizard',
            'docs': wizards,
            'reports': reports,
            'printed_by': self.env.user.name,
            'print_date': fields.Date.context_today(self).strftime('%d-%m-%Y'),
        }
