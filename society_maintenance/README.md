# society_maintenance — Module Technical Reference

Consolidated Odoo 19 Enterprise module replacing the 12 legacy `maintenance_*` modules (`maintenance_charges`, `maintenance_collection_report`, `maintenance_excel_import`, `maintenance_ext`, `maintenance_invoice_report`, `maintenance_monthly_bill`, `maintenance_realestate_specific`, `maintenance_recovery`, `maintenance_recovery_batch`, `maintenance_recovery_report`, `maintenance_statement_inquiry`, `maintenance_summary_report`). All 12 legacy directories were removed from the repo working tree on 2026-12-16 (backed up at `~/Backups/files/programming/odoo19/env/midland/addons/midlanddev/legacy-maintenance-modules.tar.gz-20261216`) and their stale Apps tiles unlinked from `midland_main_16`.

---

## Architecture & Navigation

`views/menu.xml` organizes the entire client experience into 5 top-level menus:
- **Monthly Bills** (`views/maintenance_bill.xml`, `wizard/generate_bills.xml`, `wizard/maintenance_excel_import.xml`) — preserves the exact 6-item billing flow.
- **Payments** (`views/maintenance_charges_payment.xml`, `views/daily_maintenance_batch.xml`, `wizard/assign_agent.xml`, `wizard/statement_inquiry_wizard.xml`)
- **Operations** (`views/maintenance_exemption.xml`, `views/maintenance_exemption_withdrawal.xml`, `views/change_unit_type.xml`, `views/tools_allocation.xml`)
- **Reports** (6 PDF + XLSX reports under one menu)
- **Configuration** (`views/maintenance_charges_type.xml`, `views/maintenance_charges.xml`, `views/res_config_settings.xml`)

---

## maintenance.bill & maintenance.bill.generate — Auto Draft Cron & Monthly Billing

Added 2026-12-15. Client requires Utility Bills to generate automatically in `Draft` state for every active client/house at the start of every month, while keeping manual generation and Excel meter import simple.

`data/ir_cron.xml:5-13` & `data/ir_config_parameter.xml:5-16`

    <field name="code">model._cron_generate_utility_bills()</field>
    <field name="active" eval="True"/>

Daily catch-up-safe cron checks `society_maintenance.auto_utility_bills` (`True` by default) and `auto_utility_day` (`1`), creates Draft `utility` bills once per house per month using `savepoint()` per society/phase (`wizard/generate_bills.py:342-438`), applies active exemptions (`wizard/generate_bills.py:197-215`), and notifies Maintenance Managers (`society_maintenance.group_maintenance_manager`). Re-running never creates duplicate bills because existing non-cancelled bills for the month are filtered out.

`models/maintenance_bill.py:256-295`: `action_post` creates and posts customer `account.move` invoices via `.with_company(self.company_id)` and writes `maintenance.charges.history` rows cleanly.

---

## maintenance.charges.payment — Counter Payment, Advance Multi-Month & Mobile RPC

Added 2026-12-15. Unified counter payments (`Single Invoice` and `Advance Multi-Month Payment`) and fixed Mobile App RPCs.

`models/maintenance_charges_payment.py:131-173` & `models/maintenance_charges_payment.py:219-260`:
- Uses `payment.date` (Odoo 19 renamed field vs legacy `payment_date`).
- In Advance Multi-Month mode (`is_advance_payment = True`), omits forced null `account_id` and falls back through `product_id.property_account_income_id -> categ_id.property_account_income_categ_id -> company.account_journal_id.default_account_id` so multi-company/service products never trigger `account_move_line_check_accountable_required_fields`.
- Links `payment_id` cleanly on `receive_payment_from_app` (`models/maintenance_charges_payment.py:349-354`).

---

## daily.maintenance.batch & select.daily.batch.invoices — Multi-House Invoice Picker

Added 2026-12-15. Collectors need to pick unpaid invoices across multiple houses in one popup instead of adding batch lines one house at a time.

`models/daily_maintenance_batch.py:73-85` & `wizard/select_daily_batch_invoices.py:92-132`:

    def action_open_select_invoices(self):
        return {
            'res_model': 'select.daily.batch.invoices',
            'view_mode': 'form',
            'target': 'new', ...
        }

Chosen over raw inline Many2many edits on `daily.maintenance.line` so collectors can filter by `sector_id` / `product_id`, toggle `Select All` / `Deselect All`, and bulk-append unpaid invoices grouped per house into `maintenance_line_ids`. Fixed legacy inverted `unlink` guard (`daily_maintenance_batch.py:54-61`), `set_to_draft` draft-payment cleanup (`daily_maintenance_batch.py:142-154`), and `journal_id` fallback reusing `maintenance.charges.payment._default_maintenance_journal()`.

---

## plot.inventory & Mobile App RPCs

Added 2026-12-15. Preserves mobile app endpoints (`get_inventory_details`, `get_invoices_and_files`, `get_invoice_query`, `search_inventory_details`, `create_unit_type_request`, `get_streets`, `search_streets`, `get_sector_data`, `search_sector`, `get_unit_types`).

`models/plot_inventory_ext.py:187-230`:
- Fixed `get_invoice_query` parameterized `%s` SQL query to join `unit_size us ON inv.size_id = us.id` (instead of non-existent `f.size_id`) and match `(uc.code = 'HS' OR uc.name = 'House')`.

---

## account.move, file, helpdesk.ticket, maintenance.request, construction_po_bridge

Added 2026-12-15.
- `views/account_move_ext.xml:5-22`: Keeps view XML ID `account_move_ext_form` so `construction_po_bridge` (`19.0.1.0.4`) inherits `society_maintenance.account_move_ext_form` via `//field[@name='is_maintenance_batch']` cleanly. Adds `print_maintenance_charges_invoice` button on `account.move` (`models/account_move_ext.py`).
- `views/file_ext.xml:4-69`: Adds `Monthly Bills` smart button (`maintenance_bill_count`) and consolidated `Maintenance & Utilities` tab (Agent, Meter No/Opening Reading, Ledger History, Exemptions).
- `views/helpdesk_ticket.xml` & `views/maintenance_request.xml`: Coexists cleanly with `supply_chain_customizations` (`maintenance.request.line` / `Products` tab not duplicated).
- `security/ir_rule.xml:4-26`: Dotted multi-company record rules explicitly guard `('society_id', '=', False)` and `('sector_id', '=', False)` so non-admin users can create records before choosing optional location filters.
- `wizard/maintenance_excel_import.py:265-270,882-890`: Wraps template/dry-run/import calls in `_all_company_self()` (`allowed_company_ids=self.env.user.company_ids.ids`) so parent-company sessions can read members across permitted sibling societies cleanly.
