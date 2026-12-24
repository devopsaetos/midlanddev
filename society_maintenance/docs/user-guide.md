# Maintenance — Client User Guide & Implementation Reference

**Date:** 2026-12-15  
**Target Database:** `midland_main_16` (Odoo 19 Enterprise)  
**Module:** `society_maintenance` (`v19.0.1.0.0`)

---

## 1. Original Request (Verbatim)

> 1. module society_maintenance naam tick hai
> 2. yay kaam nayay db midland_main_16 may karna hai
> 3. Mobile app RPCs wala kam b kar aur jaha par issues hai wo resolve kar lay and Daily Maintenance Batch mein multiple houses select kar ke unke unpaid invoices ek popup wizard se pick kiye jayein meray khyal se yay aik acha step hai yay b add kar lay
> 4. baki jo pdf file bnayi gayi hai oss k mutabik yay module start kar lay
> 5. dependecies jo use hoie hai wo lazmi use kar lay aur jo ap nay nikali hai k inn ka koie istimal nahi hai wo rehnay de but jo main main dependencies hai wo skip nahi honi chahiyay
> 6. most important: yay module ham iss liyay bna rhay hai k client k liyay istimal karnay may asani ho thu aik aisa module bn lay jo client use kar k khud kahay k maza agaya
> 7. important: iss module ko use karnay k liyay jo ham document iss ka bnayingay user document os k liyay important screenshot lazmi lenay hai aur jab kaam complete ho jayay thu iss ka user guide bna kar wo screenshoot add kar lay
> 8. screenshot k liyay aik folder bna lay jis may srf iss module k screenshot ho
> 9. har step ko playwright se zaror test kare tha k blkl perfect ho.
> 10. last but not the least koie cheez add commit ya push nahi hona chahiyay jo k may assume kar rha hon k yay ap ko achi tara se yaad hoga
> 11. iss kamm k aik perfect task bna lay aur phr step by step iss par kaam shoro kar k khatam kar lay aur har step ko complete karnay k baad proper explain kar lay lazmi

---

# Part A — Client User Guide (Step-by-Step Operations)

## A1. Maintenance Home & Preserved 5-Menu Layout

When you open **Maintenance** from the Odoo Home screen, it opens directly on **Utility Bills** with 5 clean top menus: **Monthly Bills**, **Payments**, **Operations**, **Reports**, and **Configuration**.

![Maintenance Home Utility Bills](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/01-app-home-utility-bills.png)

## A2. Monthly Bills Workflow (Utility, Electricity, Excel Import)

The **Monthly Bills** dropdown preserves all 6 exact screens from your legacy workflow in logical order:
1. **Generate Utility Bills**
2. **Utility Bills**
3. **Generate Electricity Bills**
4. **Electricity Bills**
5. **All Bills**
6. **Import from Excel**

![Monthly Bills Menu](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/02-monthly-bills-menu.png)

### Automatic Start-of-Month Utility Bills (Cron Job)
- By default (`Configuration > Settings > Automatic Utility Bills = True`), Odoo runs a daily check from **Day 1** of every month and automatically generates **Draft** utility bills for every active house that has a matching tariff rule and no bill yet for that month.
- Re-running the cron (or clicking **Generate This Month's Draft Utility Bills Now**) is **catch-up safe** and never creates duplicates.
- Managers receive an automatic chatter digest showing how many Draft bills were created and listing any houses without a matching rule.

### Manual Utility & Electricity Generation
1. Open **Monthly Bills > Generate Utility Bills**, pick **Society**, **Phase**, **Bill Month**, **Due Date**, and **Journal**, preview the per-house rule breakdown, and click **Generate Draft Bills**.

![Generate Utility Bills Wizard](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/03-generate-utility-bills-wizard.png)

2. For Electricity: open **Monthly Bills > Generate Electricity Bills**. You can either click **1. Download Excel Template**, fill in `Current Reading` on site, upload the `.xlsx`, and click **2. Import Readings & Generate**, OR generate blank Draft rows and open any bill (or click **New** in **Monthly Bills > Electricity Bills**) to enter `Current Reading` in the **Form View**.
3. Review Draft bills, select rows in the list, and click **Post** to issue customer invoices and **Print Bills** to print PDF bills with QR code and arrears breakdown.

![Generate Electricity Bills Wizard](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/04-generate-electricity-bills-wizard.png)

### Import Houses & Historical Bills from Excel
1. Open **Monthly Bills > Import from Excel**.
2. Click **Download Excel Template** to get a company-scoped `.xlsx` file with pre-populated dropdown lists (`Society`, `Phase`, `Sector`, `Recovery Agent`, `Charge Type`, etc.).
3. Upload your filled Excel file and click **Check File (Dry Run)** first to review every warning/error without saving, then click **Confirm & Import**.

![Import from Excel Wizard](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/05-excel-import-wizard.png)

---

## A3. Payments — Counter Payments & Daily Recovery Batches

### Single Counter Payment or Advance Multi-Month Payment
1. Open **Payments > Counter Payments** and click **New**.
2. Choose **Plot / House**, verify **House / File** and **Member Name**, select **Payment Journal** and **Mode Of Payments**.
3. Pick unpaid invoices in the **Unpaid Invoices** tab (or toggle **Advance Multi-Month Payment** ON and add period lines with optional `%` or fixed discount) and click **Receive Payment**.
4. Click **Print Receipt** in the header to print the PDF receipt.

![Counter Payment Form](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/06-counter-payment-form.png)

### Daily Recovery Batch + Multi-House Unpaid Invoice Picker Popup
1. Open **Payments > Daily Recovery Batches** and click **New** (`Collector` and default `Payment Journal` auto-fill).
2. Click **Select Unpaid Invoices** in the top header.

![Daily Recovery Batch Form](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/07-daily-recovery-batch-form.png)

3. In the **Select Unpaid Invoices for Batch** popup wizard:
   - Optionally filter by **Sector** and/or **Charge Type**.
   - Select multiple houses in **Houses** at once — all their unpaid posted maintenance/utility invoices load into the table below.
   - Use **Select All** / **Deselect All** (or toggle individual rows) and click **Add Selected to Batch**.
4. Adjust **Paid Amount** on any line if a client made a partial payment, click **Submit to Manager**, and have the Manager review and click **Approve & Post Payments** (or **Reset to Draft** if corrections are needed).

![Select Unpaid Invoices Popup Wizard](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/08-select-unpaid-invoices-wizard.png)

### House Statement Inquiry (Quick Member Ledger Lookup)
Open **Payments > House Statement**, pick a house, click **Load Statement** to view all bills, paid dates, residual due, and click **Print Statement PDF**.

![House Statement Inquiry](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/11-house-statement-inquiry.png)

---

## A4. Operations — Exemptions, Unit Conversions, Helpdesk & Tools

- **Operations > Exemptions** (and **Exemption Withdrawals**): Grant full, percentage, or fixed-amount monthly utility discounts over a date range. Active exemptions automatically reduce monthly bills generated by the auto-cron or manual wizard.

![Maintenance Exemptions Form](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/09-exemptions-form.png)

- **Operations > Unit Type Conversions**: Convert Plots to Houses (bulk or from mobile app), submit, and approve (`button_approve` updates both `file.unit_class_id` and `plot.inventory.unit_class_id`).

![Unit Type Conversion Form](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/10-unit-type-conversion-form.png)

- **Operations > Tools Allocation** & **Helpdesk Integration**: On any `helpdesk.ticket`, use **Search Plot / House** or the **Property & Location** tab, then click **Assign Maintenance** to create a linked `maintenance.request` with **Tool Request** and **Purchase Requisition** smart buttons.

---

## A5. Unified Reports Menu & Configuration

All 7 active reports live cleanly under **Reports**:
- **Maintenance Charges Report (PDF)**
- **Collection Report (PDF)**
- **Recovery Report (PDF)**
- **Unpaid Bills & Invoices** (PDF & Excel)
- **House Summary (Excel)**
- **Month-Wise Report (Excel)**
- **Payment Summary (Excel)**

![Reports Menu](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/12-reports-menu.png)

In **Configuration > Settings**, managers configure default products (`Maintenance Charges Product`, `Electricity / Service Product`), default invoicing and payment journals, and manage **Automatic Monthly Utility Bills** (enabled by default for Day 1 / Due Day 10).

![Configuration Settings](/home/nasim/programming/odoo19/env/midland/addons/midlanddev/society_maintenance/docs/screenshots/13-configuration-settings.png)

---

# Part B — Engineering Process, Decisions & Verification Log

## B1. Step-by-Step Build & Migration Process (Including Issues Found & Fixed)

1. **Pre-Consolidation Backup (`2026-12-15`):** Took verified custom-format PostgreSQL dump `~/Backups/databases/midland_main_16-20261215-pre-consolidation.dump` (24M, `pg_restore -l` verified). Inspected all 12 legacy modules and external consumers (`construction_po_bridge`, `file_financials`, `supply_chain_customizations`).
2. **Module Consolidation (`society_maintenance`):** Preserved all required dependencies (`base`, `mail`, `portal`, `account`, `account_asset`, `helpdesk`, `maintenance`, `stock`, `real_estate`, `default_payment`, `file_financials`, `purchase_requisitions` + `openpyxl`, `xlsxwriter`) and dropped dead third-party/unavailable dependencies (`bi_material_purchase_requisitions`, `issue_requistion`, `website_axis_helpdesk`, `dynamic_xlsx`).
3. **External Dependency Alignment:** Updated `construction_po_bridge/__manifest__.py` (`19.0.1.0.3` -> `19.0.1.0.4`, depend on `society_maintenance`) and `construction_po_bridge/views/account_move.xml` (`inherit_id` -> `society_maintenance.account_move_ext_form`) while keeping replaced lines commented cleanly.
4. **Coexistence with `supply_chain_customizations`:** Confirmed `supply_chain_customizations` already defines `maintenance.request.line` and `<page name="products">` on `maintenance.hr_equipment_request_view_form`. Excluded duplicate `products` tab and used dedicated `maintenance_button_box` + `property_details` tab on `views/maintenance_request.xml`.
5. **Scratch DB Migration & Real Bugs Caught During Verification (`midland_main_16_test` -> `midland_main_16`):**
   - **SQL Constraint in `prep_db`:** Setting `inherit_id = NULL` on legacy views hit PostgreSQL `ir_ui_view_inheritance_mode` check constraint unless `mode = 'primary'` was set alongside `inherit_id = NULL`.
   - **Advance Payment Missing Account:** `maintenance.charges.payment.receive_payment` forced `'account_id': rec.product_id.property_account_income_id.id` even when empty, causing `account_move_line_check_accountable_required_fields` `CheckViolation`. Fixed with fallback chain (`property_account_income_id` -> `categ_id.property_account_income_categ_id` -> `journal_id.default_account_id`).
   - **Mobile RPC SQL Error (`get_invoice_query`):** Joined `unit_size` on non-existent column `f.size_id` instead of `inv.size_id`. Fixed to `LEFT JOIN unit_size us ON inv.size_id = us.id`.
   - **Multi-Company Record Rule Bug (`security/ir_rule.xml`):** Non-admin impersonation test (`uid=16, Umair khalid`) caught `AccessError` creating `change.unit.type` when optional `society_id` was blank because dotted domain `('society_id.company_id', '=', False)` evaluates as an inner join returning zero rows when `society_id` is null. Fixed all 4 dotted rules with `('society_id', '=', False)` / `('sector_id', '=', False)`.
   - **Excel Multi-Company `res.member` Read Error:** Playwright caught `AccessError` in `Import from Excel > Download Excel Template` when `Midland Developers` was active in the top-right switcher while `Canal Valley-II`'s members belonged to a sibling company. Fixed using `_all_company_self()` (`allowed_company_ids=self.env.user.company_ids.ids`) on `action_download_template`, `action_check`, and `action_import`.
   - **Batch Default Journal Fallback:** Reused `maintenance.charges.payment._default_maintenance_journal()` on `daily.maintenance.batch.journal_id` so companies with `show_in_maintenance = True` journals auto-populate immediately.

6. **Legacy Module Removal & Apps Cleanup (`2026-12-16`):**
   - Verbatim follow-up prompt: *"yay jo pichlay modules thay un ko hata de maintenance waly jo ham nay naya kaam kia hai os ko rehnay de"*
   - Archived all 12 legacy `maintenance_*` module folders (`380` entries) into `~/Backups/files/programming/odoo19/env/midland/addons/midlanddev/legacy-maintenance-modules.tar.gz-20261216` and logged in `~/Backups/README.md`.
   - Verified zero external module dependencies remain on the 12 folders (`construction_po_bridge` already updated; `file_financials` only checks string selection value `'maintenance_charges'`).
   - Deleted the 12 legacy folders from disk (uncommitted in git working tree) and removed the `12` stale `uninstalled` rows from `ir.module.module` on `midland_main_16` (`ir_model_data` IDs `[429606..1399651]`, module IDs `[1476..1523]`).
   - Verified clean boot (`Registry loaded in 2.938s`) and headed Playwright check (`0` console/page errors, `0` error dialogs).

## B2. Ladder Decisions (§1)
- Preserved `ir_model` / table names from legacy modules during DB migration (`prep_db` removes only legacy views/menus/actions/crons/rules/XML IDs while setting the 12 legacy modules `uninstalled` cleanly without ORM drop) so zero existing database tables/columns/ledger rows or partner links are lost.
- Reused `report_filter_mixin` multi-company `allowed_company_ids` pattern for Excel import rather than bypassing record rules with `.sudo()`.
- Added `select.daily.batch.invoices` popup wizard via `Command.set` / grouping per house rather than duplicating invoice reconciliation logic inside the wizard.

## B3. Anchors & Files
- `wizard/generate_bills.py:342-438` — Catch-up safe start-of-month Draft Utility Cron
- `data/ir_cron.xml:5-13` & `data/ir_config_parameter.xml:5-16` — Cron enabled by default (`auto_utility_bills = True`, Day 1 / Due Day 10)
- `models/maintenance_bill.py:227-295` — Multi-company invoice creation (`_make_invoice`) & bill posting
- `models/maintenance_charges_payment.py:131-389` — Single, Advance Multi-Month (`line_vals` income account fallback) & Mobile RPCs (`receive_payment_from_app`, `get_recent_records`, `get_today_maintenance_payments`)
- `models/daily_maintenance_batch.py:54-167` & `wizard/select_daily_batch_invoices.py:29-132` — Multi-house picker wizard & fixed batch workflow
- `models/plot_inventory_ext.py:187-305` — Fixed Mobile RPCs (`inv.size_id`, parameterized SQL, `uc.code = 'HS' OR uc.name = 'House'`)
- `views/account_move_ext.xml:5-22` & `construction_po_bridge/views/account_move.xml:7-12` — Preserved `account_move_ext_form` anchor + `19.0.1.0.4` bump

## B4. Empirical Verification Results
1. **Static Validation:** `43` manifest data files verified present, `43` XML files parsed with `lxml.etree`, `40` Python files compiled cleanly via `py_compile`.
2. **Manifest Gate:** `check_manifest_bump.py` passed (`OK construction_po_bridge — 19.0.1.0.3 -> 19.0.1.0.4`, `NEW society_maintenance`).
3. **End-to-End Rolled-Back Workflow Suite on Scratch DB (`midland_main_16_test`) as non-admin `uid=16 (Umair khalid)`:**
   - All `37` list/form/wizard views compiled cleanly via `get_view()`.
   - **Exemption + Withdrawal:** 20% partial exemption (`3500 -> 2800.0`) approved, billed with discount, and withdrawn (`inactive`).
   - **Auto-Utility Cron:** Generated `91` Draft utility bills for `Canal Valley-III / Canal Valley Ph-3`; second run generated `0` duplicates.
   - **Electricity & Posting + PDF:** Meter reading (`100 -> 140 = 40 units @ 50 = 2000.0`), Excel template generated, Utility + Electricity bills posted, PDF rendered (`40,816` bytes).
   - **Counter & Advance Payment + Receipt PDF:** Single invoice paid (`2800.0 -> residual 0.0`, Receipt PDF `22,623` bytes); Advance multi-month paid (`5000 - 10% = 4500.0`).
   - **Multi-House Daily Batch + Popup Picker:** `select.daily.batch.invoices` picked `2` houses, batch submitted (`submit`), reset cleanly (`set_to_draft`), re-submitted, approved (`residual = 0.0`), Batch Sheet PDF rendered (`19,891` bytes).
   - **Mobile RPCs:** `get_inventory_details`, `get_invoices_and_files` (`1`), `get_invoice_query` (`1`), `get_sector_data` (`4`), `get_unit_types` (`4`), `receive_payment_from_app` (`status: 200`), `get_recent_records`, `get_today_maintenance_payments` (`1500.0`).
   - **Helpdesk -> Maintenance -> Tools -> Unit Type:** Created Helpdesk ticket -> `send_to_maintenance()` -> `Tools Allocation (TA/00002)` -> `Change Unit Type (UT/000002)` -> rolled back completely.
   - **All 7 Reports:** House Statement Inquiry PDF, Collection Report PDF, Recovery Report PDF, House Summary XLSX, Month-Wise XLSX, Payment Summary XLSX, Unpaid Invoice XLSX all succeeded.
4. **Deployed DB (`midland_main_16`) & Headed Chrome Playwright Verification:**
   - `midland_main_16` migrated cleanly preserving user group memberships (`user: [6, 7, 16, 20]`, `collector: [6, 16]`, `manager: [1, 2, 6, 7, 16, 20]`) and auto-utility settings (`auto_utility_day=1`, `auto_utility_due_day=10`), with all 12 legacy modules `uninstalled`, `society_maintenance` `installed`, and `construction_po_bridge` `installed`.
   - Headed Playwright walked every menu, wizard, popup (`Select Unpaid Invoices`), forms, and Settings with **0 console errors, 0 page errors, 0 Odoo error dialogs**, downloaded `Maintenance Import - Midland Developers.xlsx` (`71,551` bytes), captured all 13 screenshots, and left `0` test records in `daily_maintenance_batch` / `maintenance_bill` / `maintenance_charges_payment`.

## B5. What Was NOT Checked / Setup Prerequisites on `midland_main_16`
- Live Odoo `.xlsx` upload & dry-run import execution in the browser (the template download was verified in Playwright; Excel dry-run/import logic was carried directly and compiled cleanly, while uploading a populated historical Excel file depends on client data).
- Actual production billing run on `midland_main_16` requires the client/manager to configure **Charge Types**, **Tariff Rules**, and per-company **Invoicing / Payment Journals** in **Configuration > Settings** (noted in screenshots `03`, `06`, `13`, where `Midland Developers` currently had no sales/maintenance journal selected).
- External mobile app HTTP client (Flutter/React Native app) was not launched; RPC verification tested the exact Odoo model RPC methods directly via ORM calls.
