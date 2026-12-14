# -*- coding: utf-8 -*-
"""Cost Category on products, per the sheet confirmed by the client's accounts team
("Product Cost Categories.xlsx": Product / Suggested Category), then the same category on
the existing vendor bill lines (posted and draft) and purchase order lines of those products
that are booked on a Cost Sheet.

* Products are matched by name (case and extra spaces ignored), or a variant's name with
  its attribute values; names not found or found more than once are logged.
* Safe to run again: only values that differ are written.
* Lines without a Cost Sheet (head office expenses) are not touched.
* Discount lines (a credit on a bill, a debit on a refund, a negative PO line) keep their
  category.
* A line's Cost Sheet item (material / labour line, overhead line) follows the new category:
  the Cost Sheet's item of that category for the same product, else none.
* Accounts and amounts of posted entries are not changed - only the Cost Sheet category.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

PRODUCT_CATEGORIES = [
    ('1/2 Hunza Steel 40 Ft', 'material'),
    ('3 Pin Shoe', 'material'),
    ('3/4 Hunza Steel 40 Ft', 'material'),
    ("Bamboo (Bans) 22' (foot)", 'material'),
    ('Barrel Nipple 1"(inch)', 'material'),
    ('Barrel Nipple 2"(inch)', 'material'),
    ('Bed Button', 'material'),
    ('Breaker Box', 'material'),
    ('Bulb Holder (Clip/Pin)', 'material'),
    ('Bulb Holder (Ring (Choori), Regular)', 'material'),
    ('Bulb Holder (Ring (Choori), large)', 'material'),
    ('Cement Flying Pakistan', 'material'),
    ('Cement Lucky', 'material'),
    ('Clump Water Pipe', 'material'),
    ('Crush 1/2 Inch (Pure)', 'material'),
    ('Curing Water Pipe', 'material'),
    ('Dhaga (Thread, Nalki)', 'material'),
    ('Electric Breaker 63amp (2-core)', 'material'),
    ('Electric Button (large)', 'material'),
    ('Electric Socket (large)', 'material'),
    ('Electric Socket (small)', 'material'),
    ('Electrical Cable (3/29)', 'material'),
    ('Electrical Cable (7/52)', 'material'),
    ('Electrical Wire Clips', 'material'),
    ('English Cable (3/29)', 'material'),
    ('English Cable (7/29) Open', 'material'),
    ('English Cable (7/64) Silver 2-core', 'material'),
    ('Flood Light', 'material'),
    ("Girder 14' (foot)", 'material'),
    ('Guard Cabin', 'material'),
    ("Handle Valve 1'' (Inch)", 'material'),
    ('LED Bulb 20 Watt', 'material'),
    ('Local / Chenab Sand', 'material'),
    ('Nipple Water Pipe', 'material'),
    ('PVC Board', 'material'),
    ('Piano Socket', 'material'),
    ('Piano Switch', 'material'),
    ('Plastic Tape (Nitto/Osaka)', 'material'),
    ('Pump Nozzle 1"', 'material'),
    ('Pump Nozzle 1.25"', 'material'),
    ('Rope', 'material'),
    ('Search Light (100)', 'material'),
    ("Shopper (80' X 14')", 'material'),
    ('Sirki', 'material'),
    ('Socket 2" X 1.25"', 'material'),
    ('Steel Nails', 'material'),
    ('Steel Nails (1 inch)', 'material'),
    ('Steel Nails (3 inch)', 'material'),
    ("T-Joint 1'' (Inch)", 'material'),
    ('Teflon Tape', 'material'),
    ('Wooden Electric Board', 'material'),
    ('Anti Termite Proofing', 'labour'),
    ('Civil Labour (Contractual)', 'labour'),
    ('Demolishing Services', 'labour'),
    ('Water Pump & Bore (400 ft)', 'labour'),
    ('Water Pump Fitting', 'labour'),
    ('Calculator', 'overhead'),
    ('Carbon Paper', 'overhead'),
    ('Cash Book Memo', 'overhead'),
    ('Design Fee', 'overhead'),
    ('Land Record & Documentation Fees', 'overhead'),
    ('Legal Fee', 'overhead'),
    ('Lock', 'overhead'),
    ('Logistics & Transportation', 'overhead'),
    ('Map Design Fees', 'overhead'),
    ('Measuring Tape', 'overhead'),
    ('Miscellaneous Fee', 'overhead'),
    ('Plastic Chair', 'overhead'),
    ('Plastic Table', 'overhead'),
    ('Pliers (Plass)', 'overhead'),
    ('Refreshment Labour', 'overhead'),
    ('Rental Advertisement Flex', 'overhead'),
    ('Screw driver', 'overhead'),
    ('Social Media Marketing', 'overhead'),
    ('Soil Testing Fee', 'overhead'),
    ('Steel Brush', 'overhead'),
    ('Structural Drawing Vetting Fee', 'overhead'),
    ('Survey Fee', 'overhead'),
    ('Transaction Charges', 'overhead'),
    ('Transportation of Material', 'overhead'),
    ('WASA Bill', 'overhead'),
    ('Water Supply & Drainage Design', 'overhead'),
    # confirmed separately by the client (not in the sheet)
    ('Architectural Redesign & 3D Rendering Services', 'overhead'),
]


def _item_sql(alias):
    """New task_cost_line_id / task_cost_overhead_id for the lines of `alias` (with columns
    task_cost_sheet_id, product_id, task_cost_line_id, task_cost_overhead_id) moving to
    m.category."""
    return f"""
        task_cost_line_id = CASE
            WHEN m.category = 'overhead' THEN NULL
            WHEN EXISTS (SELECT 1 FROM task_cost_line cl WHERE cl.id = {alias}.task_cost_line_id
                           AND (CASE m.category WHEN 'material' THEN cl.material_task_cost_sheet_id
                                                ELSE cl.labour_task_cost_sheet_id END) = {alias}.task_cost_sheet_id)
                THEN {alias}.task_cost_line_id
            ELSE (SELECT cl.id FROM task_cost_line cl
                   WHERE cl.product_id = {alias}.product_id
                     AND (CASE m.category WHEN 'material' THEN cl.material_task_cost_sheet_id
                                          ELSE cl.labour_task_cost_sheet_id END) = {alias}.task_cost_sheet_id
                   ORDER BY cl.id LIMIT 1)
        END,
        task_cost_overhead_id = CASE
            WHEN m.category != 'overhead' THEN NULL
            WHEN EXISTS (SELECT 1 FROM task_cost_overhead o WHERE o.id = {alias}.task_cost_overhead_id
                           AND o.overhead_task_cost_sheet_id = {alias}.task_cost_sheet_id)
                THEN {alias}.task_cost_overhead_id
            ELSE (SELECT o.id FROM task_cost_overhead o
                   WHERE o.product_id = {alias}.product_id
                     AND o.overhead_task_cost_sheet_id = {alias}.task_cost_sheet_id
                   ORDER BY o.id LIMIT 1)
        END"""


def _key(text):
    return ' '.join((text or '').split()).lower()


def _match_products(env):
    """[(sheet name, category, template id)] and the sheet names not found. A sheet name is
    a product name, or a variant's name with its attribute values in any order, e.g.
    "Bulb Holder (Ring (Choori), Regular)" or "Water Pump & Bore (400 ft)"; the Cost
    Category is set on the product (template), active or archived."""
    templates = env['product.template'].with_context(active_test=False).search([])
    by_name = {}
    for tmpl in templates:
        for name in {tmpl.with_context(lang=lang).name for lang in [False] + [
                l for l, _n in env['res.lang'].get_installed()]}:
            by_name.setdefault(_key(name), set()).add(tmpl.id)
    by_variant = {}
    for variant in env['product.product'].with_context(active_test=False).search(
            [('product_template_variant_value_ids', '!=', False)]):
        values = frozenset(_key(v) for v in variant.product_template_variant_value_ids.mapped('name'))
        by_variant.setdefault((_key(variant.product_tmpl_id.name), values), set()).add(variant.product_tmpl_id.id)
    rows, missing = [], []
    for name, category in PRODUCT_CATEGORIES:
        found = by_name.get(_key(name))
        if not found and name.endswith(')') and ' (' in name:
            base, inner = name.split(' (', 1)
            values = frozenset(_key(v) for v in inner[:-1].split(', '))
            found = by_variant.get((_key(base), values))
        if found:
            rows += [(name, category, tmpl_id) for tmpl_id in found]
        else:
            missing.append(name)
    return rows, missing


def _has_columns(cr, table, *columns):
    cr.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = %s AND column_name IN %s",
               (table, columns))
    return cr.fetchone()[0] == len(columns)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute("CREATE TEMP TABLE cc_product_match (name varchar, category varchar, tmpl_id int) ON COMMIT DROP")
    rows, missing = _match_products(env)
    if rows:
        cr.executemany("INSERT INTO cc_product_match VALUES (%s, %s, %s)", rows)
    if missing:
        _logger.warning('Product Cost Category: %s product(s) of the sheet not found: %s',
                        len(missing), ', '.join(missing))
    cr.execute("SELECT name, count(*) FROM cc_product_match GROUP BY name HAVING count(*) > 1 ORDER BY 1")
    for name, count in cr.fetchall():
        _logger.warning('Product Cost Category: "%s" matches %s products - all of them were set.', name, count)

    cr.execute("""
        UPDATE product_template pt SET construction_category = m.category
          FROM cc_product_match m
         WHERE pt.id = m.tmpl_id
           AND pt.construction_category IS DISTINCT FROM m.category""")
    _logger.info('Product Cost Category: %s product(s) set.', cr.rowcount)

    # vendor bill / refund lines on a Cost Sheet (not cancelled; discount lines excluded)
    cr.execute(f"""
        UPDATE account_move_line aml
           SET construction_category = m.category,
               {_item_sql('aml')}
          FROM account_move am, product_product pp, cc_product_match m
         WHERE am.id = aml.move_id
           AND pp.id = aml.product_id
           AND m.tmpl_id = pp.product_tmpl_id
           AND am.move_type IN ('in_invoice', 'in_refund')
           AND am.state IN ('posted', 'draft')
           AND aml.display_type = 'product'
           AND aml.task_cost_sheet_id IS NOT NULL
           AND NOT ((am.move_type = 'in_invoice' AND aml.balance < 0)
                    OR (am.move_type = 'in_refund' AND aml.balance > 0))
           AND aml.construction_category IS DISTINCT FROM m.category""")
    _logger.info('Product Cost Category: %s vendor bill line(s) updated.', cr.rowcount)

    # purchase order lines on a Cost Sheet: the bills still to come from them take it
    if _has_columns(cr, 'purchase_order_line', 'construction_category', 'task_cost_sheet_id'):
        cr.execute("""
            UPDATE purchase_order_line pol
               SET construction_category = m.category
              FROM purchase_order po, product_product pp, cc_product_match m
             WHERE po.id = pol.order_id
               AND pp.id = pol.product_id
               AND m.tmpl_id = pp.product_tmpl_id
               AND po.state != 'cancel'
               AND pol.display_type IS NULL
               AND pol.task_cost_sheet_id IS NOT NULL
               AND pol.price_subtotal >= 0
               AND pol.construction_category IS DISTINCT FROM m.category""")
        _logger.info('Product Cost Category: %s purchase order line(s) updated.', cr.rowcount)
