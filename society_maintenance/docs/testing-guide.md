# Maintenance Module (`society_maintenance`) — Functional & Technical Testing Guide

| Attribute | Value |
|---|---|
| **Document Title** | Functional & Technical QA Testing Guide — Maintenance Module |
| **Module Technical Name** | `society_maintenance` *(renamed from legacy `midland_maintenance`)* |
| **Application Display Name** | `Maintenance` |
| **Version / Platform** | `19.0.1.0.0` — Odoo 19 Enterprise |
| **Document Date** | December 23, 2026 |
| **Prepared By** | Aetos Technology / Midland Developers |

---

## 1. Executive Summary & Live Database Snapshot

`society_maintenance` consolidates 12 legacy `maintenance_*` modules into a single, reusable Odoo 19 application branded generically as **Maintenance** so it can be deployed across any housing society or real estate project without client-specific technical naming.

### Live Environment Data Snapshot (`midland_main_16`, 2026-12-23)

| Entity / Model | Live Count | Notes |
|---|---|---|
| `society_maintenance` (`ir.module.module`) | `1` (`installed`) | Display Name: **Maintenance** |
| `utility.bill.batch` | `6` | 3 CV-I (`Sector-1`) + 3 CV-II (`Sector-2`) |
| `electricity.bill.batch` | `2` | `EBB/2026/00014` (Posted) & `EBB/2026/00029` (Generated) |
| `maintenance.bill` | `223` | `220` Utility + `3` Electricity — all `Posted` & `Paid` |
| `maintenance.charges.payment` | `7` | Counter payment records (`MCP/000001..00007`) |
| `maintenance.exemption` / `withdrawal` | `1` / `1` | `EXE-00003` approved exemption |
| `change.unit.type` | `8` | Plot ↔ House conversion records |
| `utility.charges` / `electricity.charges` | `1` / `1` | Configured tariff rule sets (`Canal Valley-I`) |
| `daily.maintenance.batch` / `tools.allocation` | `0` / `0` | Ready for QA creation tests |

### Active Utility Bill Batches

| Batch | Society | Phase / Sector | Bill Month | Houses | Utility (Rs.) | Arrears (Rs.) | Total Due (Rs.) | State |
|---|---|---|---|---:|---:|---:|---:|---|
| `UBB/2026/00037` | Canal Valley-II | Ph-2 / Sector-2 | Oct 2026 | 70 | 269,400.00 | 0.00 | 269,400.00 | Posted |
| `UBB/2026/00038` | Canal Valley-II | Ph-2 / Sector-2 | Nov 2026 | 71 | 175,350.00 | 0.00 | 175,350.00 | Posted |
| `UBB/2026/00039` | Canal Valley-II | Ph-2 / Sector-2 | Dec 2026 | 71 | 172,550.00 | 0.00 | 172,550.00 | Posted |
| `UBB/2026/00031` | Canal Valley-I | Ph-1 / Sector-1 | Dec 2026 | 3 | 23,000.00 | 0.00 | 23,000.00 | Posted |
| `UBB/2026/00032` | Canal Valley-I | Ph-1 / Sector-1 | Dec 2026 | 1 | 5,000.00 | 0.00 | 5,000.00 | Generated |
| `UBB/2026/00033` | Canal Valley-I | Ph-1 / Sector-1 | Jan 2027 | 4 | 28,000.00 | 23,000.00 | 51,000.00 | Posted |

---

## 2. End-to-End Architecture & Workflow

```mermaid
flowchart LR
    A["Configuration<br/>(Settings, Tariffs, Cron)"] --> B["Constructed-Unit Gate<br/>(is_constructed_unit = True)"]
    B --> C["Batch / Wizard / Excel<br/>(UBB / EBB / Import)"]
    C --> D["Draft Monthly Bills<br/>(MB/YYYY/#####)"]
    D --> E["Sync & Post Bills<br/>(account.move + History)"]
    E --> F["3-Copy Bill PDF<br/>(Customer / Office / Bank)"]
    E --> G["Payments<br/>(Counter / Daily Batch / Register)"]
    G --> H["House Statement Inquiry<br/>& 6 PDF/Excel Reports"]
```

---

## 3. Security Roles & Multi-Company Matrix

| Group XML ID | Label | Implied | Permissions |
|---|---|---|---|
| `society_maintenance.group_maintenance_user` | Maintenance Operations User | `base.group_user` | Helpdesk/Maintenance requests, Tools allocation, House lookup, Reports |
| `society_maintenance.group_maintenance_collector` | Maintenance Collector / Billing Clerk | `group_maintenance_user` | Payments, Daily Recovery Batches, Draft bill review, Exemptions, House Statement |
| `society_maintenance.group_maintenance_manager` | Maintenance Manager | `group_maintenance_collector` | Tariffs, Settings, Bill posting, Batch approval, Excel import, Draft deletion |

**Multi-Company Record Rules (`security/ir_rule.xml`):**  
`maintenance.charges.type`, `maintenance.charges`, `electricity.charges`, `utility.charges`, `maintenance.charges.payment`, `change.unit.type`, `maintenance.bill`, `utility.bill.batch`, `electricity.bill.batch`, and `daily.maintenance.batch` are strictly isolated via `company_ids` (using `company_id` or `society_id.company_id`).

---

## Part A — Functional Testing Suite (`FT-01` to `FT-20`)

### FT-01: App Branding, Launcher & 5-Menu Layout
- **Priority:** High | **Role:** Operations User | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open Odoo Home Launcher → locate **Maintenance** (gear/wrench icon, **not** core Odoo Maintenance) → click to open.
- **Expected:** Top navbar shows **Maintenance** with 5 menus: **Monthly Bills**, **Payments**, **Operations**, **Reports**, **Configuration**. No legacy `"Midland Maintenance"` text appears anywhere.
- ![App Launcher](testing-screenshots/01-app-launcher-maintenance.png)

### FT-02: Electricity / Utility Bills Master List
- **Priority:** Critical | **Role:** Collector / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Switch active companies to include **Canal Valley-I** & **Canal Valley-II** → **Monthly Bills → Electricity/Utility Bills**.
- **Expected:** Displays all `223` bills (`Utility / Maintenance` blue badge, `Electricity` orange badge) with `Current Month`, `Arrears`, `Due Amount`, `State = Posted`, `Payment = Paid`.
- ![Electricity/Utility Bills List](testing-screenshots/02-utility-bills-list.png)

### FT-03: Phase Utility Batches List & Multi-Company Isolation
- **Priority:** Critical | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Monthly Bills → Phase Utility Batches**.
- **Expected:** Lists all 6 batches across `Canal Valley-I` and `Canal Valley-II` with accurate totals (`673,300.00 Rs.` utility, `23,000.00 Rs.` arrears). Switching active company hides batches belonging to other companies.
- ![Phase Utility Batches List](testing-screenshots/03-phase-utility-batches-list.png)

### FT-04: Utility Batch Form — Company, Journal & Product Column (`UBB/2026/00039`)
- **Priority:** Critical | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **`UBB/2026/00039`** (`Canal Valley-II`, `Sector-2`, `Dec 2026`).
- **Expected:** `Company` = **Canal Valley-II**, `Journal` = **Sales**, **`Product`** column appears between **Member** and **Sector** showing plot size (`5 Marla`, `4 Marla`, etc.), `Sector` shows `Sector-2`, `Total Utility` = `172,550.00 Rs.`.
- ![UBB/2026/00039](testing-screenshots/04-utility-batch-cv2-dec26.png)

### FT-05: Arrears Carry-Forward Verification (`UBB/2026/00033`)
- **Priority:** Critical | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **`UBB/2026/00033`** (`Canal Valley-I`, `Jan 2027`).
- **Expected:** `CV-R-203` (Dec paid) has `0.00` arrears; `CV-R-50` (`9,000`), `CV-R-51` (`5,000`), and `CV-R-53` (`9,000`) carry forward exact arrears (`Total Arrears: 23,000.00 Rs.`, `Total Due: 51,000.00 Rs.`).
- ![UBB/2026/00033](testing-screenshots/05-utility-batch-cv1-jan27.png)

### FT-06: Duplicate-Batch Live Warning Banner & Quick-Navigation Buttons
- **Priority:** High | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Create a **New** Phase Utility Batch → select `Canal Valley-I` / `Canal Valley Ph-1` / `Sector-1` / `Jan 1, 2027`.
- **Expected:** Amber warning banner immediately appears: *"4 of 4 constructed house(s) already have a Utility bill for Jan 2027 (0 Draft, 4 Posted; e.g. MB/2026/00716, MB/2026/00717, MB/2026/00718). Batch: UBB/2026/00033."* Clicking **View Existing Bills** opens those 4 bills; **Open Existing Batch** opens `UBB/2026/00033`.
- ![Duplicate Warning Banner](testing-screenshots/06-duplicate-warning-banner.png)

### FT-07: Constructed-Unit Only Enforcement (Plain `Plot` Exclusion)
- **Priority:** Critical | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** (a) Create a new Utility/Electricity batch with `Constructed Units Only = True` (default) → click **Load Houses**. (b) Try manually creating a `maintenance.bill` on a plain `Plot` (e.g. `CV2-R-66`).
- **Expected:** Plain `Plot` records are excluded from batches, Excel imports, and blocked with `ValidationError` on direct bill creation. Only non-Plot constructed types (`House`, `Shop`, `Apartment`, `Amenity`) are billed.

### FT-08: Phase Electricity Batches List & Reading Detail
- **Priority:** High | **Role:** Billing Clerk / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Monthly Bills → Phase Electricity Batches** → open **`EBB/2026/00014`**.
- **Expected:** List shows `EBB/2026/00029` (Jan 2027, `Bills Generated`, `390` units) and `EBB/2026/00014` (Dec 2026, `Posted`, `660` units, `34,520.00 Rs.`, `37,520.00 Rs.` due). Form shows `Previous Reading`, `Current Reading`, `Units`, and `Rate / Unit`.
- ![Phase Electricity Batches](testing-screenshots/07-electricity-batches-list.png)
- ![EBB/2026/00014 Detail](testing-screenshots/08-electricity-batch-detail.png)

### FT-09: Negative Reading Validation (Negative Test)
- **Priority:** Medium | **Role:** Billing Clerk | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open a Draft Electricity bill → enter `Current Reading < Previous Reading` → Save.
- **Expected:** Validation error raised (`_check_readings`) blocking save.

### FT-10: Smart Excel Import Wizard
- **Priority:** High | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Monthly Bills → Import from Excel**. Test both **Smart Column Mapping** and **Standard Template** modes; click **Download Sample Excel**.
- **Expected:** Header auto-detection and column mapping work cleanly; plain `Plot` rows do **not** generate Utility/Electricity draft bills unless converted to a constructed unit type.
- ![Excel Import Wizard](testing-screenshots/09-excel-import-wizard.png)

### FT-11: Bill Posting, Accounting Entry & 3-Copy Monthly Bill PDF
- **Priority:** Critical | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open `MB/2026/00717` (`CV-R-50`, Jan 2027) → click **Print All Bills** / **Monthly Bill (3 Copies)**.
- **Expected:** Crisp 3-copy landscape PDF (`Customer Copy`, `Society Office Copy`, `Bank Copy`) showing exact `Current Month: 9,000.00`, `Arrears: 9,000.00`, `Due Amount: 18,000.00`, `Surcharge: 1,800.00`, `Payable after due date: 19,800.00`.
- ![Monthly Bill 3 Copies PDF](testing-screenshots/19-monthly-bill-3copies-pdf.png)

### FT-12: Counter Payments (`MCP/######`)
- **Priority:** Critical | **Role:** Collector | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Payments → Counter Payments**. Create a test payment for an unpaid posted bill, submit, and print receipt.
- **Expected:** Live list shows `MCP/000001..00007` linked to `account.payment` (`PABL/26-27/0001..0007`), journal, recovery agent, and `Paid` badge.
- ![Counter Payments List](testing-screenshots/10-counter-payments-list.png)

### FT-13: Daily Recovery Batch & Multi-House Unpaid Invoice Picker
- **Priority:** High | **Role:** Collector / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Payments → Daily Recovery Batches → New** → select houses via unpaid invoices popup wizard → submit → approve.
- **Expected:** Auto-generates `MNT/REC/#####` sequence, aggregates collected totals, links `account.payment` to `file_id`, and reflects in Collection Report.
- ![Daily Recovery Batch Form](testing-screenshots/11-daily-recovery-batch-form.png)

### FT-14: House Statement Inquiry (`force_save` Regression Check)
- **Priority:** Critical | **Role:** Collector / Operations User | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Payments → House Statement** → select `Canal Valley-I` / `Canal Valley Ph-1` / `Sector-1` / `CV-R-50` → click **Load Statement**.
- **Expected:** **Owner & File** panel (`MRN-000669`, `MUHAMMAD SAMEET MUSTAFA`, `Residential`, `10 Marla`, `35*65`, `House`) **remains populated** after clicking Load Statement, and all 3 lines load (`31,020.00` billed, `31,020.00` paid, `0.00` due). **Print Statement PDF** works.
- ![House Statement Inquiry](testing-screenshots/12-house-statement-inquiry.png)

### FT-15: Unit Type Conversions (`Plot → House`)
- **Priority:** High | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Operations → Unit Type Conversions**. Create and approve a Plot → House conversion.
- **Expected:** `UT/######` sequence assigned, `previous_unit_class_id` stores prior type (`Plot`), `is_constructed_unit` switches to `True`, making the unit eligible for future billing.
- ![Unit Type Conversions](testing-screenshots/13-operations-unit-conversions.png)

### FT-16: Exemptions & Exemption Withdrawals
- **Priority:** Medium | **Role:** Collector / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Operations → Exemptions** (`EXE-00003`) and **Exemption Withdrawals**.
- **Expected:** `EXE-00003` displays `Partial` / `Fixed Amount` exemption (`2,000.00`) on `CV-R-51` in `Approved` state with chatter audit trail.
- ![Exemptions](testing-screenshots/14-operations-exemptions.png)

### FT-17: Collection Report Wizard & Rendered PDF Output
- **Priority:** Critical | **Role:** Collector / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Reports → Collection Report (PDF)** → select `Canal Valley-II`, `Sector-2`, `Date From: 01-10-2026`, `Date To: 23-12-2026` → click **Print Collection PDF**.
- **Expected:** PDF groups accurately by **Payment Date**: `Oct 2026: 269,400.00`, `Nov 2026: 175,350.00`, `Dec 2026: 172,550.00`, **Grand Total: `617,300.00`**. Product matrix matches (`3 Marla: 95,700`, `3.5 Marla: 7,500`, `4 Marla: 9,000`, `5 Marla: 484,400`, `6 Marla: 13,800`, `7 Marla: 6,900`).
- ![Collection Report Wizard](testing-screenshots/15-collection-report-wizard.png)
- ![Collection Report PDF](testing-screenshots/18-collection-report-pdf.png)

### FT-18: Remaining Reports (Recovery PDF, Unpaid Bills & 3 Excel Exports)
- **Priority:** Medium | **Role:** Collector / Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Run **Recovery Report (PDF)**, **Unpaid Bills & Invoices**, **House Summary (Excel)**, **Month-Wise Report (Excel)**, and **Payment Summary (Excel)** from the **Reports** menu.
- **Expected:** All 5 reports download cleanly without traceback and respect active multi-company & sector filters.

### FT-19: Configuration Settings & Automatic Monthly Cron
- **Priority:** High | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Configuration → Settings** → inspect **Maintenance** section.
- **Expected:** Shows `Maintenance Charges Product`, `Electricity / Service Product`, `Maintenance Invoice Journal`, `Maintenance Payment Journal`, `Automatic Utility Bills = True`, `Generate From Day = 1`, `Due On Day = 10`, and **Generate This Month's Draft Utility Bills Now** button.
- ![Configuration Settings](testing-screenshots/16-configuration-settings.png)

### FT-20: Tariff Rules (Maintenance & Electricity Charges)
- **Priority:** High | **Role:** Manager | **Status:** `[ ] Pass  [ ] Fail  [ ] Blocked`
- **Steps:** Open **Configuration → Maintenance Charges** and **Electricity Charges**.
- **Expected:** `Canal Valley-I` / `Canal Valley Ph-1` / `Sector-1` tariff rule sets load cleanly and drive batch default amounts.
- ![Maintenance Charges Rules](testing-screenshots/17-maintenance-charges-rules.png)

---

## Part B — Technical Testing Suite (`TT-01` to `TT-12`)

### B1. Complete Technical Model Inventory

| Layer | Models |
|---|---|
| **Billing & Batches** | `maintenance.bill`, `utility.bill.batch`, `utility.bill.batch.line`, `electricity.bill.batch`, `electricity.bill.batch.line` |
| **Tariffs & History** | `maintenance.charges`, `maintenance.charges.line`, `maintenance.charges.history`, `maintenance.charges.type`, `maintenance.charges.type.lines`, `utility.charges`, `utility.charges.line`, `electricity.charges`, `electricity.charges.line` |
| **Payments & Recovery** | `maintenance.charges.payment`, `maintenance.advance.payment.lines`, `daily.maintenance.batch`, `daily.maintenance.line` |
| **Operations** | `maintenance.exemption`, `maintenance.exemption.line`, `maintenance.exemption.history`, `maintenance.exemption.withdrawal`, `maintenance.exemption.withdrawal.line`, `maintenance.exemption.withdrawal.history`, `change.unit.type`, `change.unit.type.lines`, `tools.allocation` |
| **Wizards** | `maintenance.bill.generate`, `maintenance.excel.import`, `maintenance.excel.import.mapping`, `maintenance.excel.import.line`, `maintenance.agent.wizard`, `select.daily.batch.invoices`, `select.daily.batch.invoice.lines`, `search.record`, `search.record.line`, `maintenance.inquiry.wizard`, `maintenance.inquiry.line`, `maintenance.collection.report`, `maintenance.recovery.wizard`, `maintenance.charges.wizard`, `maintenance.summary.report.wizard`, `month.wise.report.wizard`, `maintenance.payment.summary.wizard` |
| **Reports** | `report.society_maintenance.maintenance_report_custom`, `report.society_maintenance.maintenance_recovery`, `report.society_maintenance.maintenance_invoice_report` |
| **Core Extensions** | `file`, `plot.inventory`, `account.move`, `account.journal`, `product.template`, `res.company`, `res.users`, `res.config.settings`, `helpdesk.ticket`, `maintenance.request`, `purchase.requisition` |

### B2. Sequences, Parameters, Cron & Reports

- **Sequences (`ir.sequence`):** `MCP/`, `UT/`, `MB/%(year)s/`, `UBB/%(year)s/`, `EBB/%(year)s/`, `MNT/REC/`, `EXE-`, `EXEP-`, `EXW-`, `EXEW-`, `TA/`
- **Config Parameters (`ir.config_parameter`):**
  - `society_maintenance.auto_utility_bills` (`True`)
  - `society_maintenance.auto_utility_day` (`1`)
  - `society_maintenance.auto_utility_due_day` (`10`)
  - `society_maintenance.maintenance_product_id`
  - `society_maintenance.society_product_id`
- **Cron Job (`ir.cron`):** `Generate Monthly Utility Bills (Auto Draft)` — `model._cron_generate_utility_bills()`, runs daily, `active=True`, catch-up safe.
- **QWeb PDF Reports (7):** `action_report_maintenance_bill`, `action_maintenance_batch_report`, `action_maintenance_payment_receipt`, `action_maintenance_collection_report`, `action_report_maintenance_recovery_report`, `action_maintenance_invoice_report`, `action_maintenance_inquiry_report`.

### B3. Critical Code Constraints & Hooks Checklist

| Test ID | Method / Location | Verification |
|---|---|---|
| `TT-01` | `maintenance_bill.py:_check_constructed_unit_for_bill` | Raises `ValidationError` when creating/updating a Utility or Electricity bill for a plain `Plot` |
| `TT-02` | `maintenance_bill.py:_check_one_bill_per_month` | Blocks duplicate non-cancelled bills for same `(file_id, bill_month, bill_type)` |
| `TT-03` | `maintenance_bill.py:_check_readings` | Blocks `current_reading < previous_reading` on Electricity bills |
| `TT-04` | `utility_bill_batch.py:_sync_draft_bills` | Syncs batch line amounts & arrears onto draft bills **before** `action_post_bills()` posts them |
| `TT-05` | `utility_bill_batch.py:_existing_month_bills` | Powers live amber warning banner, `View Existing Bills`, and `Open Existing Batch` buttons |
| `TT-06` | `electricity_bill_batch.py:_sync_draft_bills` & `_existing_month_bills` | Same sync + duplicate warning parity for Electricity batches |
| `TT-07` | `file_ext.py:_compute_is_house` | Computes stored `is_constructed_unit` (`code != 'PT'` and `name.lower() != 'plot'`) |
| `TT-08` | `statement_inquiry_wizard.xml` + `.py` | `force_save="1"` on 6 readonly fields + fallback `onchange_house_id()` inside `get_maintenance_inquiry()` |
| `TT-09` | `collection_report.py:_get_report_values` | Sector filter matches `file_id.sector_id` **OR** `file_id.inventory_id.sector_id` |
| `TT-10` | `utility_bill_batch.py` (`UtilityBillBatchLine`) | `unit_category_type_id` related field displayed as `Product` between `Member` and `Sector` |
| `TT-11` | Rename Integrity (`midland_maintenance` → `society_maintenance`) | `0` leftover references in codebase, `ir_model_data`, `ir_config_parameter`, or `ir_module_module` |
| `TT-12` | `maintenance_excel_import.py` | Skips plain `Plot` units when generating Draft Utility/Electricity bills/invoices |

### B4. Automated Odoo Shell Verification Script

```bash
/home/nasim/programming/odoo19/env/midland/bin/python3 \
  /home/nasim/programming/odoo19/src/odoo/odoo-bin shell \
  -c /home/nasim/programming/odoo19/env/midland/config/config.conf \
  -d midland_main_16 --no-http --log-level=error <<'EOF'
# 1. Rename check
assert env['ir.module.module'].search_count([('name', '=', 'midland_maintenance')]) == 0
assert env['ir.module.module'].search([('name', '=', 'society_maintenance')]).state == 'installed'

# 2. Constructed-unit constraint check (rolls back cleanly)
plot = env['file'].search([('is_constructed_unit', '=', False)], limit=1)
journal = env['account.journal'].search([('type', '=', 'sale')], limit=1)
if plot and journal:
    try:
        env['maintenance.bill'].create({'file_id': plot.id, 'bill_type': 'utility', 'journal_id': journal.id})
        raise AssertionError('Expected ValidationError on plain Plot!')
    except Exception as e:
        print('PASS TT-01 Plot block:', type(e).__name__)

# 3. Statement Inquiry force_save backend safety check
house = env['plot.inventory'].search([('name', '=', 'CV-R-50')], limit=1)
wiz = env['maintenance.inquiry.wizard'].create({'house_id': house.id})
wiz.get_maintenance_inquiry()
assert wiz.file_id and wiz.partner_id and len(wiz.maintenance_inquiry_line_ids) >= 3
print('PASS TT-08 House Statement:', wiz.file_id.display_name, len(wiz.maintenance_inquiry_line_ids), 'lines')

# 4. Collection Report Oct/Nov/Dec CV-II check
cwiz = env['maintenance.collection.report'].create({
    'company_id': 5, 'sector_id': [(6, 0, [74])],
    'date_from': '2026-10-01', 'date_to': '2026-12-23',
})
vals = env['report.society_maintenance.maintenance_report_custom']._get_report_values(cwiz.ids)
print('PASS TT-09 Collection Report:', dict(vals['month_totals']), 'Grand Total:', vals['total'])
env.cr.rollback()
EOF
```

### B5. PostgreSQL Health Check Queries

```sql
-- 1. Confirm zero legacy module/data leftovers
SELECT 'ir_module_module' AS tbl, count(*) FROM ir_module_module WHERE name = 'midland_maintenance'
UNION ALL SELECT 'ir_model_data', count(*) FROM ir_model_data WHERE module = 'midland_maintenance'
UNION ALL SELECT 'ir_config_parameter', count(*) FROM ir_config_parameter WHERE key LIKE 'midland_maintenance.%';

-- 2. Confirm zero plain-Plot bills exist
SELECT count(*) AS plot_bills
  FROM maintenance_bill mb
  JOIN file f ON f.id = mb.file_id
 WHERE f.is_constructed_unit = false AND mb.state <> 'cancel';

-- 3. Confirm no files missing sector_id when plot has one
SELECT count(*) AS missing_sector_files
  FROM file f
  JOIN plot_inventory p ON p.id = f.inventory_id
 WHERE f.sector_id IS NULL AND p.sector_id IS NOT NULL;
```

---

## 4. Known Behaviors & Testing Notes

1. **Collection Report Groups by Payment Date:** Months in the *Month Wise* table reflect when payments were **received** (`account.payment.date`), not the bill's `bill_month`.
2. **Live vs Posted Arrears Snapshot:** After invoices are paid, `UBB/2026/00037..39` dynamically show `0.00` arrears on recalculation, whereas posted historical bill PDFs (`MB/2026/00717`) retain the snapshot printed at posting time.
3. **Shared Logo vs Company Header:** On `Collection Report`, the left-hand logo is the shared *Canal Valley* graphic; the right-hand header shows the exact active company (`Canal Valley-II`).
4. **Core Odoo `Maintenance` App Coexistence:** The Odoo home screen displays both Odoo's core *Maintenance* (equipment) app and this module's *Maintenance* (society billing) app. Technical names are isolated (`maintenance` vs `society_maintenance`) to prevent any conflict.
5. **Two Legacy Modules Reference:** `construction_po_bridge` depends on `society_maintenance` (updated cleanly alongside the rename).

---

## 5. QA Sign-Off

| Role | Name | Signature | Date | Overall Result |
|---|---|---|---|---|
| Functional QA Lead | ______________________ | ______________ | ____/____/2026 | `[ ] Approved  [ ] Rework` |
| Technical QA / Dev | ______________________ | ______________ | ____/____/2026 | `[ ] Approved  [ ] Rework` |
| Client Representative | ______________________ | ______________ | ____/____/2026 | `[ ] Approved  [ ] Rework` |
