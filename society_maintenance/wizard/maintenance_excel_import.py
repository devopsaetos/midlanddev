"""Company-wise Excel template + dry-run/import for Maintenance Houses & Bill History."""

import base64
import collections
import datetime
import io
import re

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
except ImportError:
    openpyxl = None

from odoo.addons.real_estate.models.res_member import MOBILE_RE, _format_cnic, _format_mobile

HOUSES = 'Houses'
HISTORY = 'Bill History'
LISTS = 'Lists'

HOUSE_COLS = [
    ('company', 'Company', 18, None),
    ('society', 'Society*', 18, 'Society'),
    ('phase', 'Phase', 18, 'Phase'),
    ('sector', 'Sector', 12, 'Sector'),
    ('plot', 'Plot No*', 12, None),
    ('file_no', 'File No', 12, None),
    ('tracking', 'Tracking ID (MRN)', 16, None),
    ('member', 'Member Name*', 28, None),
    ('cnic', 'CNIC', 17, None),
    ('mobile', 'Mobile', 14, None),
    ('phone', 'Phone', 14, None),
    ('email', 'Email', 22, None),
    ('address', 'Address', 28, None),
    ('city', 'City', 12, None),
    ('kin_name', 'Nominee Name', 22, None),
    ('kin_cnic', 'Nominee CNIC', 17, None),
    ('kin_mobile', 'Nominee Mobile', 14, None),
    ('kin_relation', 'Nominee Relation', 14, 'Relation'),
    ('category', 'Category', 13, 'Category'),
    ('product', 'Product (Size)', 13, 'Product'),
    ('unit_class', 'Unit Class', 11, 'Unit Class'),
    ('area', 'Area (sqft)', 10, None),
    ('booking_date', 'Booking Date', 12, None),
    ('ownership', 'Ownership Type', 13, 'Ownership'),
    ('agent', 'Recovery Agent', 16, 'Recovery Agent'),
    ('exemption', 'Exemption', 10, 'Yes/No'),
    ('service_charge', 'Service Charge', 10, 'Yes/No'),
    ('meter_no', 'Meter No', 12, None),
    ('meter_reading', 'Opening Meter Reading', 12, None),
    ('notes', 'Notes', 28, None),
]
HISTORY_COLS = [
    ('society', 'Society*', 18, 'Society'),
    ('plot', 'Plot No*', 12, None),
    ('member', 'Member Name', 28, None),
    ('charge_type', 'Charge Type*', 12, 'Charge Type'),
    ('month', 'Month*', 11, None),
    ('amount', 'Bill Amount*', 12, None),
    ('paid', 'Paid Amount', 12, None),
    ('payment_date', 'Payment Date', 12, None),
    ('balance', 'Balance', 12, None),
    ('status', 'Status', 12, None),
    ('invoice', 'Invoice', 22, None),
]
CHARGE_TYPES = {'utility': 'utility', 'maintenance': 'utility', 'electricity': 'electricity'}
CHARGE_LABEL = {'utility': 'Utility', 'electricity': 'Electricity'}
STATUS_LABEL = {'paid': 'Paid', 'partial': 'Partially Paid', 'not_paid': 'Not Paid', 'in_payment': 'In Payment'}
YES = {'yes', 'y', 'true', '1', 'x'}
NO = {'no', 'n', 'false', '0'}
MONTHS = {
    m: i for i, m in enumerate(
        ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1
    )
}

MAPPING_FIELDS = [
    ('society', 'Society'),
    ('phase', 'Phase'),
    ('sector', 'Sector'),
    ('file_no', 'File No'),
    ('tracking_id', 'Tracking ID (MRN)'),
    ('plot_no', 'Plot / House No'),
    ('member_name', 'Member Name'),
    ('cnic', 'CNIC'),
    ('unit_class', 'Unit Type (Plot / House)'),
    ('bill_type', 'Bill Type (Utility / Electricity)'),
    ('bill_month', 'Bill Month'),
    ('due_date', 'Due Date'),
    ('amount', 'Bill Amount'),
    ('meter_no', 'Meter No'),
    ('previous_reading', 'Previous Reading'),
    ('current_reading', 'Current Reading'),
    ('unit_rate', 'Rate / Unit'),
]

# Ordered from most specific to least specific for smart auto-detection.
AUTO_MAP_ALIASES = [
    ('tracking_id', ['tracking id mrn', 'tracking id', 'tracking no', 'tracking', 'mrn', 'member ref', 'member no', 'member id']),
    ('file_no', ['file number', 'file no', 'fileno', 'file #', 'file']),
    ('plot_no', ['plot number', 'plot no', 'plot #', 'unit number', 'unit no', 'house number', 'house no', 'house #', 'plot', 'unit', 'house']),
    ('member_name', ['member name', 'owner name', 'customer name', 'client name', 'member', 'owner', 'customer', 'client', 'name']),
    ('cnic', ['cnic no', 'cnic', 'nic', 'id card']),
    ('society', ['society name', 'society', 'project name', 'project']),
    ('phase', ['phase name', 'phase', 'sub project']),
    ('sector', ['sector name', 'sector', 'block name', 'block']),
    ('unit_class', ['unit class', 'unit type', 'property type', 'new type', 'current type', 'type']),
    ('bill_type', ['bill type', 'charge type', 'invoice type']),
    ('bill_month', ['bill month', 'billing month', 'month', 'period']),
    ('due_date', ['due date', 'last date', 'due']),
    ('previous_reading', ['opening meter reading', 'previous reading', 'prev reading', 'opening reading', 'last reading']),
    ('current_reading', ['current reading', 'curr reading', 'closing reading', 'present reading', 'new reading']),
    ('unit_rate', ['rate per unit', 'rate unit', 'unit rate', 'price per unit', 'rate']),
    ('meter_no', ['meter number', 'meter no', 'meter #', 'meter']),
    ('amount', ['bill amount', 'utility amount', 'maintenance amount', 'monthly charges', 'total amount', 'charges', 'amount', 'total']),
]


def _header_key(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower()).strip()


def _auto_map_target(header_text, already_used):
    hk = _header_key(header_text)
    if not hk:
        return False
    # Pass 1: exact alias match
    for target, aliases in AUTO_MAP_ALIASES:
        if target in already_used:
            continue
        if hk in aliases:
            return target
    # Pass 2: phrase containment match
    for target, aliases in AUTO_MAP_ALIASES:
        if target in already_used:
            continue
        for alias in aliases:
            if len(alias) >= 4 and re.search(r'\b' + re.escape(alias) + r'\b', hk):
                return target
    return False


class MaintenanceExcelImportMapping(models.TransientModel):
    _name = 'maintenance.excel.import.mapping'
    _description = 'Excel Import Column Mapping'
    _order = 'column_index, id'

    wizard_id = fields.Many2one('maintenance.excel.import', required=True, ondelete='cascade')
    column_index = fields.Integer(readonly=True)
    excel_column = fields.Char(string='Excel Column', readonly=True)
    sample_value = fields.Char(string='Sample (Row 2)', readonly=True)
    target_field = fields.Selection(MAPPING_FIELDS, string='Map To')


class MaintenanceExcelImportLine(models.TransientModel):
    _name = 'maintenance.excel.import.line'
    _description = 'Excel Import Preview Line'
    _order = 'row_number, id'

    wizard_id = fields.Many2one('maintenance.excel.import', required=True, ondelete='cascade')
    row_number = fields.Integer(string='Row', readonly=True)

    # Raw Excel values
    raw_society = fields.Char(string='Excel Society', readonly=True)
    raw_phase = fields.Char(string='Excel Phase', readonly=True)
    raw_sector = fields.Char(string='Excel Sector', readonly=True)
    raw_file_no = fields.Char(string='Excel File No', readonly=True)
    raw_tracking_id = fields.Char(string='Excel Tracking ID', readonly=True)
    raw_plot_no = fields.Char(string='Excel Plot / House', readonly=True)
    raw_member_name = fields.Char(string='Excel Member', readonly=True)
    raw_unit_class = fields.Char(string='Excel Type', readonly=True)

    # Resolved Odoo records
    society_id = fields.Many2one('society', string='Society', readonly=True)
    phase_id = fields.Many2one('society', string='Phase', readonly=True)
    sector_id = fields.Many2one('sector', string='Sector', readonly=True)
    file_id = fields.Many2one('file', string='Matched File', readonly=True)
    plot_id = fields.Many2one('plot.inventory', string='Matched Plot', readonly=True)
    member_id = fields.Many2one('res.member', string='Matched Member', readonly=True)
    previous_unit_class_id = fields.Many2one('unit.class', string='Previous Type', readonly=True)
    new_unit_class_id = fields.Many2one('unit.class', string='Target Type', readonly=True)

    # Society member check
    is_society_member = fields.Selection([
        ('yes', 'Yes (Member)'),
        ('other_society', 'Other Society'),
        ('no', 'No (Not Member)'),
    ], string='Society Member?', readonly=True)
    member_status_note = fields.Char(string='Member Details', readonly=True)

    # Draft Bill / Invoice payload
    bill_type = fields.Selection([
        ('utility', 'Utility / Maintenance'),
        ('electricity', 'Electricity'),
    ], string='Bill Type', readonly=True)
    bill_month = fields.Date(string='Bill Month', readonly=True)
    due_date = fields.Date(string='Due Date', readonly=True)
    amount = fields.Float(string='Amount', readonly=True)
    meter_no = fields.Char(readonly=True)
    previous_reading = fields.Float(readonly=True)
    current_reading = fields.Float(readonly=True)
    unit_rate = fields.Float(readonly=True)

    # Validation / Result
    status = fields.Selection([
        ('ready', 'Ready'),
        ('warning', 'Warning'),
        ('error', 'Error'),
    ], string='Status', readonly=True)
    message = fields.Char(string='Notes / Issues', readonly=True)
    created_bill_id = fields.Many2one('maintenance.bill', string='Draft Bill', readonly=True)
    created_invoice_id = fields.Many2one('account.move', string='Draft Invoice', readonly=True)
    created_conversion_id = fields.Many2one('change.unit.type', string='Unit Conversion', readonly=True)


def _norm(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().lower()


def _name_key(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').lower())


def _text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.strftime('%Y-%m-%d')
    return re.sub(r'\s+', ' ', str(value)).strip()


def _number(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(',', '').strip())
    except ValueError:
        return False


def _date(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, (int, float)) and 20000 < value < 80000:
        return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(value))
    return _date_text(str(value).strip()) or _month(str(value)) or False


def _date_text(text):
    for fmt in (
        '%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%d.%m.%Y',
        '%Y/%m/%d', '%d-%b-%Y', '%d %b %Y', '%Y-%m-%d %H:%M:%S',
    ):
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _month(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, (datetime.datetime, datetime.date)) or isinstance(value, (int, float)):
        d = _date(value)
        return d.replace(day=1) if d else False
    text = str(value).strip().replace('_', '-').replace('/', '-').replace(' ', '-').replace('.', '-')
    m = re.match(r'^([A-Za-z]{3})[A-Za-z]*-(\d{2}|\d{4})$', text)
    if m and m.group(1).lower() in MONTHS:
        year = int(m.group(2))
        return datetime.date(year + 2000 if year < 100 else year, MONTHS[m.group(1).lower()], 1)
    m = re.match(r'^(\d{4})-(\d{1,2})$', text) or re.match(r'^(\d{1,2})-(\d{4})$', text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        year, month = (a, b) if a > 12 else (b, a)
        if 1 <= month <= 12:
            return datetime.date(year, month, 1)
    d = _date_text(str(value).strip())
    return d.replace(day=1) if d else False


def _same(current, new, field=None):
    if isinstance(new, str) or isinstance(current, str):
        a, b = str(current or ''), str(new or '')
        if field in (None, 'cnic', 'kin_cnic', 'mobile', 'kin_mobile', 'phone'):
            da, db = re.sub(r'\D', '', a), re.sub(r'\D', '', b)
            if da and (da == db or field in (None, 'mobile') and _mobile(a) and _mobile(a) == _mobile(b)):
                return True
        return _norm(a) == _norm(b)
    return (current or False) == (new or False)


def _mobile(value):
    digits = re.sub(r'\D', '', value or '')
    if digits.startswith('92') and len(digits) == 12:
        digits = '0' + digits[2:]
    elif len(digits) == 10 and digits.startswith('3'):
        digits = '0' + digits
    formatted = _format_mobile(digits)
    return formatted if formatted and MOBILE_RE.match(formatted) else ''


class MaintenanceExcelImport(models.TransientModel):
    _name = 'maintenance.excel.import'
    _description = 'Maintenance Excel Import'

    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company,
        domain=lambda self: [('id', 'in', self.env.user.company_ids.ids)],
    )
    society_ids = fields.Many2many(
        'society', string='Societies', domain="[('is_society', '=', True)]",
        compute='_compute_society_ids', store=True, readonly=False,
        help='Societies of the company. Houses of other societies are refused.',
    )
    with_data = fields.Boolean(
        'Fill With Current Data', default=True,
        help='Download the template with every house and bill row already in Odoo. Untick for an empty template.',
    )
    template_file = fields.Binary(readonly=True, attachment=False)
    template_name = fields.Char()
    update_existing = fields.Boolean(
        'Overwrite Bill Rows Already in Odoo', default=False,
        help='Off: existing rows keep Odoo amounts. On: Excel values replace non-invoiced rows.',
    )
    import_mode = fields.Selection([
        ('mapping', 'Smart Column Mapping & Draft Bills / Invoices'),
        ('template', 'Standard Template (Houses & Bill History)'),
    ], string='Import Mode', default='mapping', required=True)
    sheet_name = fields.Char(string='Sheet Name', help='Leave empty to read the first sheet.')
    available_sheets = fields.Char(string='Sheets Found', readonly=True)
    header_row = fields.Integer(string='Header Row', default=1)
    mapping_line_ids = fields.One2many('maintenance.excel.import.mapping', 'wizard_id', string='Column Mapping')
    preview_line_ids = fields.One2many('maintenance.excel.import.line', 'wizard_id', string='Preview & Verification')
    create_draft_mode = fields.Selection([
        ('bill', 'Draft Monthly Bills (Utility / Electricity)'),
        ('invoice', 'Draft Customer Invoices (Accounting)'),
        ('none', 'Verification / Conversion Only (No Bills)'),
    ], string='Create Draft As', default='bill', required=True)
    default_bill_type = fields.Selection([
        ('utility', 'Utility / Maintenance'),
        ('electricity', 'Electricity'),
    ], string='Default Bill Type', default='utility', required=True)
    default_bill_month = fields.Date(
        string='Default Bill Month',
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    default_due_date = fields.Date(
        string='Default Due Date',
        default=lambda self: fields.Date.context_today(self).replace(day=1) + relativedelta(days=9),
    )
    create_unit_conversions = fields.Boolean(
        string='Create Draft Plot → House Conversions',
        default=False,
        help='When Excel Unit Type differs from Odoo (e.g. Plot → House), create a Draft Unit Type Conversion preserving Previous Type.',
    )
    preview_total = fields.Integer(string='Total Rows', readonly=True)
    preview_members = fields.Integer(string='Society Members', readonly=True)
    preview_non_members = fields.Integer(string='Not Members / Other', readonly=True)
    preview_ready = fields.Integer(string='Ready', readonly=True)
    bill_ids = fields.Many2many('maintenance.bill', string='Created Draft Bills', readonly=True)
    invoice_ids = fields.Many2many('account.move', string='Created Draft Invoices', readonly=True)
    conversion_ids = fields.Many2many('change.unit.type', string='Created Conversions', readonly=True)

    import_file = fields.Binary('Excel File', attachment=False)
    import_name = fields.Char()
    state = fields.Selection([
        ('draft', 'Upload'),
        ('mapping', 'Map Columns'),
        ('checked', 'Checked'),
        ('done', 'Imported'),
    ], default='draft')
    result_html = fields.Html(readonly=True, sanitize=False)
    error_count = fields.Integer(readonly=True)
    file_ids = fields.Many2many('file', string='Imported Houses', readonly=True)

    @api.depends('company_id')
    def _compute_society_ids(self):
        for rec in self:
            rec.society_ids = self.env['society'].search(
                [('is_society', '=', True), ('company_id', '=', rec.company_id.id)]
            )

    @api.onchange('import_file', 'update_existing', 'import_mode')
    def _onchange_import_file(self):
        self.state = 'draft'
        self.result_html = False
        self.error_count = 0
        self.available_sheets = False
        self.preview_line_ids = [(5, 0, 0)]
        self.mapping_line_ids = [(5, 0, 0)]
        self.preview_total = 0
        self.preview_members = 0
        self.preview_non_members = 0
        self.preview_ready = 0

    def _lists(self):
        env = self.env
        societies = self.society_ids
        phases = env['society'].search([('is_society', '=', False), ('society_id', 'in', societies.ids)])
        sectors = env['sector'].search([('society_id', 'in', societies.ids)])
        agents = env['res.users'].search([('maintenance_recovery_agent', '=', True)])
        relation = dict(env['res.member']._fields['kin_member_relation']._description_selection(env))
        ownership = dict(env['file']._fields['file_ownership_type']._description_selection(env))

        def by_name(records):
            out = {}
            for r in records.sorted('id'):
                out.setdefault(_norm(r.display_name if r._name == 'res.users' else r.name), r)
            return out

        return collections.OrderedDict([
            ('Society', by_name(societies)),
            ('Phase', by_name(phases)),
            ('Sector', by_name(sectors)),
            ('Category', by_name(env['plot.category'].search([]))),
            ('Product', by_name(env['unit.category.type'].search([]))),
            ('Unit Class', by_name(env['unit.class'].search([]))),
            ('Ownership', {_norm(v): k for k, v in ownership.items()}),
            ('Relation', {_norm(v): k for k, v in relation.items()}),
            ('Recovery Agent', by_name(agents)),
            ('Charge Type', {'utility': 'utility', 'electricity': 'electricity'}),
            ('Yes/No', {'yes': True, 'no': False}),
        ]), phases, sectors

    def _houses(self):
        return self.env['file'].with_context(active_test=False).search(
            [
                ('society_id', 'in', self.society_ids.ids),
                ('unit_number', '!=', False),
                ('file_status', 'not in', ('cancel', 'merged_and_cancel')),
            ],
            order='society_id, unit_number, id',
        )

    def _all_company_self(self):
        return self.with_context(allowed_company_ids=self.env.user.company_ids.ids)

    def action_download_template(self):
        self = self._all_company_self()
        self.ensure_one()
        if not openpyxl:
            raise UserError(_('The Python library openpyxl is missing on the server.'))
        if not self.society_ids:
            raise UserError(_('%s has no society. Pick the societies to put in the template.', self.company_id.name))
        lists, phases, _sectors = self._lists()
        wb = openpyxl.Workbook()
        head_fill = PatternFill('solid', fgColor='1F4E78')
        need_fill = PatternFill('solid', fgColor='C00000')
        head_font = Font(bold=True, color='FFFFFF')

        ws_l = wb.active
        ws_l.title = LISTS
        list_ranges = {}
        labels = {
            'Ownership': [v for _k, v in self.env['file']._fields['file_ownership_type']._description_selection(self.env)],
            'Relation': [v for _k, v in self.env['res.member']._fields['kin_member_relation']._description_selection(self.env)],
            'Charge Type': ['Utility', 'Electricity'],
            'Yes/No': ['Yes', 'No'],
        }
        for col, (name, values) in enumerate(lists.items(), 1):
            items = labels.get(name) or sorted({
                r.display_name if r._name == 'res.users' else r.name for r in values.values()
            })
            cell = ws_l.cell(1, col, name)
            cell.fill, cell.font = head_fill, head_font
            for row, item in enumerate(items, 2):
                ws_l.cell(row, col, item)
            letter = get_column_letter(col)
            ws_l.column_dimensions[letter].width = 22
            list_ranges[name] = "'%s'!$%s$2:$%s$%s" % (LISTS, letter, letter, max(len(items) + 1, 2))

        def build_sheet(title, cols, rows, date_cols=(), month_cols=(), money_cols=()):
            ws = wb.create_sheet(title, index=len(wb.sheetnames) - 1)
            for c, (key, header, width, _l) in enumerate(cols, 1):
                cell = ws.cell(1, c, header)
                cell.font = head_font
                cell.fill = need_fill if header.endswith('*') else head_fill
                cell.alignment = Alignment(wrap_text=True, vertical='center')
                ws.column_dimensions[get_column_letter(c)].width = width
            ws.row_dimensions[1].height = 32
            ws.freeze_panes = 'A2'
            for r, values in enumerate(rows, 2):
                for c, (key, *_x) in enumerate(cols, 1):
                    value = values.get(key)
                    if value in (None, False, ''):
                        continue
                    cell = ws.cell(r, c, value)
                    if key in date_cols:
                        cell.number_format = 'DD-MM-YYYY'
                    elif key in month_cols:
                        cell.number_format = 'MMM-YYYY'
                    elif key in money_cols:
                        cell.number_format = '#,##0'
            last = max(len(rows) + 1, 2) + 3000
            for c, (key, header, width, list_name) in enumerate(cols, 1):
                letter = get_column_letter(c)
                if list_name:
                    dv = DataValidation(
                        type='list', formula1=list_ranges[list_name], allow_blank=True,
                        showErrorMessage=True, errorTitle=header,
                        error=_('Pick a value from the list (sheet "%s").', LISTS),
                    )
                    ws.add_data_validation(dv)
                    dv.add('%s2:%s%s' % (letter, letter, last))
                elif key in date_cols or key in month_cols:
                    for r in range(len(rows) + 2, last + 1):
                        ws.cell(r, c).number_format = 'MMM-YYYY' if key in month_cols else 'DD-MM-YYYY'
            ws.auto_filter.ref = 'A1:%s%s' % (get_column_letter(len(cols)), max(len(rows) + 1, 2))
            return ws

        house_rows, history_rows = [], []
        if self.with_data:
            houses = self._houses()
            relation = dict(self.env['res.member']._fields['kin_member_relation']._description_selection(self.env))
            ownership = dict(self.env['file']._fields['file_ownership_type']._description_selection(self.env))
            for f in houses:
                m = f.membership_id
                house_rows.append({
                    'company': f.society_id.company_id.name,
                    'society': f.society_id.name,
                    'phase': f.phase_id.name,
                    'sector': f.sector_id.name,
                    'plot': f.unit_number,
                    'file_no': f.name,
                    'tracking': m.ref or f.tracking_id,
                    'member': m.name,
                    'cnic': m.cnic,
                    'mobile': m.mobile,
                    'phone': m.phone,
                    'email': m.email,
                    'address': m.street,
                    'city': m.city,
                    'kin_name': m.kin_name,
                    'kin_cnic': m.kin_cnic,
                    'kin_mobile': m.kin_mobile,
                    'kin_relation': relation.get(m.kin_member_relation),
                    'category': f.category_id.name,
                    'product': f.unit_category_type_id.name,
                    'unit_class': f.unit_class_id.name,
                    'area': f.standard_area or None,
                    'booking_date': f.booking_date,
                    'ownership': ownership.get(f.file_ownership_type),
                    'agent': f.maintenance_recovery_agent_id.name,
                    'exemption': 'Yes' if f.exemption else 'No',
                    'service_charge': 'Yes' if f.service_charge else 'No',
                    'meter_no': f.meter_no,
                    'meter_reading': f.opening_meter_reading or None,
                    'notes': f.notes,
                })
            history = self.env['maintenance.charges.history'].search([('file_id', 'in', houses.ids)]).sorted(
                lambda h: (h.file_id.society_id.name or '', h.file_id.unit_number or '', h.charge_type, h.date, h.id)
            )
            for h in history:
                history_rows.append({
                    'society': h.file_id.society_id.name,
                    'plot': h.file_id.unit_number,
                    'member': h.file_id.membership_id.name,
                    'charge_type': CHARGE_LABEL.get(h.charge_type),
                    'month': h.date,
                    'amount': h.amount,
                    'paid': h.amount_paid,
                    'payment_date': h.payment_date,
                    'balance': h.residual,
                    'status': STATUS_LABEL.get(h.payment_status, h.payment_status),
                    'invoice': h.invoice_id.name,
                })
        build_sheet(HOUSES, HOUSE_COLS, house_rows, date_cols=('booking_date',))
        build_sheet(
            HISTORY, HISTORY_COLS, history_rows, date_cols=('payment_date',),
            month_cols=('month',), money_cols=('amount', 'paid', 'balance'),
        )
        self._instructions_sheet(wb, phases, head_font)
        wb.active = 0

        out = io.BytesIO()
        wb.save(out)
        name = 'Maintenance Import - %s%s.xlsx' % (
            self.company_id.name.replace('/', '-'), '' if self.with_data else ' (empty)'
        )
        self.write({'template_file': base64.b64encode(out.getvalue()), 'template_name': name})
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/template_file/%s?download=true' % (self._name, self.id, name),
            'target': 'self',
        }

    def _instructions_sheet(self, wb, phases, head_font):
        ws = wb.create_sheet('Instructions')
        lines = [
            ('Maintenance Excel Import - %s' % self.company_id.name, True),
            ('Societies: %s' % ', '.join(self.society_ids.mapped('name')), False),
            ('Phases: %s' % ', '.join(phases.mapped('name')), False),
            ('', False),
            ('Sheet "Houses" - one row per house (plot)', True),
            ('Red columns (*) are required: Society, Plot No, Member Name.', False),
            ('A house is matched by Society + Plot No; missing plots create a new file.', False),
            ('Empty cells never clear data in Odoo: only filled cells are written.', False),
            ('', False),
            ('Sheet "Bill History" - one row per house + charge type + month', True),
            ('Required: Society, Plot No, Charge Type (Utility / Electricity), Month (e.g. Sep-2026), Bill Amount.', False),
            ('Rows with an Invoice come from posted Monthly Bills and are never overwritten.', False),
        ]
        ws.column_dimensions['A'].width = 130
        for r, (text, bold) in enumerate(lines, 1):
            cell = ws.cell(r, 1, text)
            if bold:
                cell.font = Font(bold=True, size=12)

    def _read_sheet(self, wb, title, cols):
        ws = next((s for s in wb.worksheets if _norm(s.title) == _norm(title)), None)
        if ws is None:
            return None, []
        by_header = {_norm(h.rstrip('*')): k for k, h, _w, _l in cols}
        rows = ws.iter_rows(values_only=True)
        header = next(rows, ())
        index = {}
        for i, h in enumerate(header):
            key = by_header.get(_norm(str(h or '').rstrip('*')))
            if key and key not in index:
                index[key] = i
        out = []
        for n, row in enumerate(rows, 2):
            values = {k: row[i] if i < len(row) else None for k, i in index.items()}
            if all(_text(v) == '' for v in values.values()):
                continue
            out.append((n, values))
        return index, out

    def _open_workbook(self):
        self.ensure_one()
        if not self.import_file:
            raise UserError(_('Upload the Excel file first.'))
        if not openpyxl:
            raise UserError(_('The Python library openpyxl is missing on the server.'))
        try:
            return openpyxl.load_workbook(
                io.BytesIO(base64.b64decode(self.import_file)), data_only=True, read_only=True
            )
        except Exception as e:
            raise UserError(_('This is not an Excel (.xlsx) file: %s', e))

    def _get_target_sheet(self, wb):
        if self.sheet_name:
            ws = next((s for s in wb.worksheets if _norm(s.title) == _norm(self.sheet_name)), None)
            if ws is None:
                raise UserError(
                    _('Sheet "%(sheet)s" not found. Available sheets: %(avail)s',
                      sheet=self.sheet_name, avail=', '.join(s.title for s in wb.worksheets))
                )
            return ws
        return wb.worksheets[0]

    def action_download_mapping_sample(self):
        self = self._all_company_self()
        self.ensure_one()
        if not openpyxl:
            raise UserError(_('The Python library openpyxl is missing on the server.'))
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Bills Import'
        headers = [
            'Society', 'Phase', 'Sector', 'Plot No', 'File No', 'Tracking ID',
            'Member Name', 'Unit Type', 'Bill Type', 'Bill Month', 'Due Date',
            'Bill Amount', 'Meter No', 'Previous Reading', 'Current Reading', 'Rate / Unit',
        ]
        head_fill = PatternFill('solid', fgColor='1F4E78')
        head_font = Font(bold=True, color='FFFFFF')
        for c, h in enumerate(headers, 1):
            cell = ws.cell(1, c, h)
            cell.fill = head_fill
            cell.font = head_font
            cell.alignment = Alignment(wrap_text=True, vertical='center')
            ws.column_dimensions[get_column_letter(c)].width = 17
        ws.row_dimensions[1].height = 28
        ws.freeze_panes = 'A2'
        sample_files = self.env['file'].search([
            ('society_id', 'in', self.society_ids.ids),
            ('file_status', 'not in', ('cancel', 'merged_and_cancel')),
        ], limit=5, order='id')
        month_str = (self.default_bill_month or fields.Date.context_today(self).replace(day=1)).strftime('%b-%Y')
        due_str = (self.default_due_date or fields.Date.context_today(self).replace(day=10)).strftime('%d-%m-%Y')
        for r, f in enumerate(sample_files, 2):
            values = [
                f.society_id.name or '',
                f.phase_id.name or '',
                f.sector_id.name or '',
                f.unit_number or '',
                f.name or '',
                f.tracking_id or f.membership_id.ref or '',
                f.membership_id.name or '',
                f.unit_class_id.name or '',
                'Utility' if self.default_bill_type == 'utility' else 'Electricity',
                month_str,
                due_str,
                5000 if self.default_bill_type == 'utility' else '',
                f.meter_no or '',
                f.opening_meter_reading or 0,
                (f.opening_meter_reading or 0) + 200 if self.default_bill_type == 'electricity' else '',
                '',
            ]
            for c, val in enumerate(values, 1):
                if val != '':
                    ws.cell(r, c, val)
        out = io.BytesIO()
        wb.save(out)
        name = 'Maintenance Mapping Sample - %s.xlsx' % self.company_id.name.replace('/', '-')
        self.write({'template_file': base64.b64encode(out.getvalue()), 'template_name': name})
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/template_file/%s?download=true' % (self._name, self.id, name),
            'target': 'self',
        }

    def action_load_columns(self):
        self = self._all_company_self()
        self.ensure_one()
        wb = self._open_workbook()
        sheet_names = [s.title for s in wb.worksheets]
        ws = self._get_target_sheet(wb)
        hrow = max(self.header_row or 1, 1)
        rows = list(ws.iter_rows(min_row=hrow, max_row=hrow + 1, values_only=True))
        if not rows or not any(_text(v) for v in rows[0]):
            raise UserError(_('Header row %s is empty in sheet "%s".', hrow, ws.title))
        headers = rows[0]
        sample = rows[1] if len(rows) > 1 else ()
        used = set()
        commands = [(5, 0, 0)]
        for idx, h in enumerate(headers):
            htext = _text(h)
            if not htext:
                continue
            target = _auto_map_target(htext, used)
            if target:
                used.add(target)
            sval = _text(sample[idx]) if idx < len(sample) else ''
            commands.append((0, 0, {
                'column_index': idx,
                'excel_column': htext,
                'sample_value': sval[:120],
                'target_field': target,
            }))
        self.write({
            'sheet_name': ws.title,
            'available_sheets': ', '.join(sheet_names),
            'mapping_line_ids': commands,
            'preview_line_ids': [(5, 0, 0)],
            'result_html': False,
            'error_count': 0,
            'state': 'mapping',
        })
        return self._reopen()

    def _build_mapping_preview(self):
        self.ensure_one()
        wb = self._open_workbook()
        ws = self._get_target_sheet(wb)
        hrow = max(self.header_row or 1, 1)
        col_map = {}
        for m in self.mapping_line_ids.filtered('target_field'):
            if m.target_field in col_map:
                raise UserError(
                    _('Multiple columns are mapped to "%s". Keep only one column per field.',
                      dict(MAPPING_FIELDS)[m.target_field])
                )
            col_map[m.target_field] = m.column_index
        if not col_map:
            raise UserError(_('Map at least one column (Society, File No, Tracking ID, or Plot No) before checking.'))
        if not ({'file_no', 'tracking_id', 'plot_no', 'member_name', 'cnic'} & set(col_map)):
            raise UserError(
                _('Map at least one identifier column: File No, Tracking ID, Plot / House No, Member Name, or CNIC.')
            )

        env = self.env
        all_societies = env['society'].sudo().search([('is_society', '=', True)])
        soc_by_name = {}
        for s in all_societies.sorted('id'):
            soc_by_name.setdefault(_norm(s.name), s)
        all_phases = env['society'].sudo().search([('is_society', '=', False)])
        all_sectors = env['sector'].sudo().search([])
        uc_by_name = {}
        for uc in env['unit.class'].sudo().search([]):
            uc_by_name.setdefault(_norm(uc.name), uc)
            if uc.code:
                uc_by_name.setdefault(_norm(uc.code), uc)

        File = env['file'].sudo().with_context(active_test=False)
        Member = env['res.member'].sudo().with_context(active_test=False)
        Plot = env['plot.inventory'].sudo()
        Bill = env['maintenance.bill'].sudo()
        Move = env['account.move'].sudo()
        UtilityRule = env['utility.charges'].sudo()
        ElectricityRule = env['electricity.charges'].sudo()

        # Pre-index files & members for fast lookup
        all_files = File.search([('file_status', 'not in', ('cancel', 'merged_and_cancel'))], order='id')
        files_by_name = collections.defaultdict(list)
        files_by_tracking = collections.defaultdict(list)
        files_by_soc_unit = {}
        files_by_member = collections.defaultdict(list)
        for f in all_files:
            if f.name:
                files_by_name[f.name.strip().upper()].append(f)
            if f.tracking_id:
                files_by_tracking[f.tracking_id.strip().upper()].append(f)
            if f.society_id and f.unit_number:
                files_by_soc_unit[(f.society_id.id, f.unit_number.strip().upper())] = f
            if f.membership_id:
                files_by_member[f.membership_id.id].append(f)

        members_by_ref = {}
        members_by_cnic = collections.defaultdict(list)
        members_by_name = collections.defaultdict(list)
        for m in Member.search([]):
            if m.ref:
                members_by_ref[m.ref.strip().upper()] = m
            if m.cnic:
                members_by_cnic[re.sub(r'\D', '', m.cnic)].append(m)
            if m.name:
                members_by_name[_name_key(m.name)].append(m)

        preview_cmds = [(5, 0, 0)]
        stats = collections.Counter()
        errors = []
        warnings = []
        seen_bill_keys = set()

        for row_num, row in enumerate(ws.iter_rows(min_row=hrow + 1, values_only=True), hrow + 1):
            def cell(key):
                idx = col_map.get(key)
                return row[idx] if idx is not None and idx < len(row) else None

            raw_soc = _text(cell('society'))
            raw_phase = _text(cell('phase'))
            raw_sector = _text(cell('sector'))
            raw_file_no = _text(cell('file_no'))
            raw_tracking = _text(cell('tracking_id'))
            raw_plot = _text(cell('plot_no'))
            raw_member = _text(cell('member_name'))
            raw_cnic = _text(cell('cnic'))
            raw_uc = _text(cell('unit_class'))
            raw_btype = _text(cell('bill_type'))
            raw_month = cell('bill_month')
            raw_due = cell('due_date')
            raw_amount = cell('amount')
            raw_meter = _text(cell('meter_no'))
            raw_prev = cell('previous_reading')
            raw_cur = cell('current_reading')
            raw_rate = cell('unit_rate')

            if not any([raw_soc, raw_phase, raw_sector, raw_file_no, raw_tracking, raw_plot, raw_member, raw_cnic]):
                continue

            row_errors = []
            row_warnings = []

            # 1. Resolve Society / Phase / Sector
            soc = soc_by_name.get(_norm(raw_soc)) if raw_soc else env['society']
            if raw_soc and not soc:
                row_errors.append(_('Society "%s" not found in Odoo.', raw_soc))
            if not soc and len(self.society_ids) == 1 and not raw_soc:
                soc = self.society_ids

            phase = env['society']
            if raw_phase:
                candidates = all_phases.filtered(lambda p: _norm(p.name) == _norm(raw_phase))
                if soc:
                    phase = candidates.filtered(lambda p: p.society_id == soc)[:1]
                else:
                    phase = candidates[:1]
                if not phase:
                    row_warnings.append(_('Phase "%s" not found%s.', raw_phase, f' in {soc.name}' if soc else ''))

            sector = env['sector']
            if raw_sector:
                candidates = all_sectors.filtered(lambda s: _norm(s.name) == _norm(raw_sector))
                if phase:
                    sector = candidates.filtered(lambda s: s.phase_id == phase)[:1]
                if not sector and soc:
                    sector = candidates.filtered(lambda s: s.society_id == soc)[:1]
                if not sector:
                    sector = candidates[:1]
                if not sector:
                    row_warnings.append(_('Sector "%s" not found.', raw_sector))

            # 2. Match File (priority: File No > Tracking ID > Society + Plot No)
            file_rec = env['file']
            match_reason = ''
            if raw_file_no:
                cands = files_by_name.get(raw_file_no.upper(), [])
                if soc:
                    same_soc = [f for f in cands if f.society_id == soc]
                    file_rec = same_soc[0] if same_soc else (cands[0] if cands else env['file'])
                elif cands:
                    file_rec = cands[0]
                if file_rec:
                    match_reason = 'File No'
            if not file_rec and raw_tracking:
                cands = files_by_tracking.get(raw_tracking.upper(), [])
                if soc:
                    same_soc = [f for f in cands if f.society_id == soc]
                    file_rec = same_soc[0] if same_soc else (cands[0] if cands else env['file'])
                elif cands:
                    file_rec = cands[0]
                if file_rec:
                    match_reason = 'Tracking ID'
            if not file_rec and raw_plot:
                plot_u = raw_plot.upper()
                if soc and (soc.id, plot_u) in files_by_soc_unit:
                    file_rec = files_by_soc_unit[(soc.id, plot_u)]
                    match_reason = 'Society + Plot'
                else:
                    cands = [f for (_sid, u), f in files_by_soc_unit.items() if u == plot_u]
                    if len(cands) == 1:
                        file_rec = cands[0]
                        match_reason = 'Plot No'

            # 3. Validate Society / Phase / Sector consistency against matched File
            target_soc = soc
            if file_rec:
                if target_soc and file_rec.society_id and file_rec.society_id != target_soc:
                    row_errors.append(
                        _('File %(fn)s belongs to "%(fsoc)s", not "%(esoc)s".',
                          fn=file_rec.name, fsoc=file_rec.society_id.name, esoc=target_soc.name)
                    )
                if not soc and file_rec.society_id:
                    soc = file_rec.society_id
                if not phase and file_rec.phase_id:
                    phase = file_rec.phase_id
                elif phase and file_rec.phase_id and file_rec.phase_id != phase:
                    row_warnings.append(
                        _('Phase mismatch: Excel "%(ep)s" vs Odoo "%(op)s".',
                          ep=phase.name, op=file_rec.phase_id.name)
                    )
                if not sector and file_rec.sector_id:
                    sector = file_rec.sector_id
                elif sector and file_rec.sector_id and file_rec.sector_id != sector:
                    row_warnings.append(
                        _('Sector mismatch: Excel "%(es)s" vs Odoo "%(os)s".',
                          es=sector.name, os=file_rec.sector_id.name)
                    )
                if raw_tracking and file_rec.tracking_id and raw_tracking.upper() != file_rec.tracking_id.upper():
                    row_warnings.append(
                        _('Tracking ID mismatch: Excel "%(et)s" vs Odoo "%(ot)s".',
                          et=raw_tracking, ot=file_rec.tracking_id)
                    )
                if raw_file_no and file_rec.name and raw_file_no.upper() != file_rec.name.upper():
                    row_warnings.append(
                        _('File No mismatch: Excel "%(ef)s" vs Odoo "%(of)s".',
                          ef=raw_file_no, of=file_rec.name)
                    )
            else:
                row_errors.append(_('No matching File found in Odoo for File No / Tracking ID / Plot No.'))

            # 4. Match Plot inventory
            plot_rec = file_rec.inventory_id if file_rec else env['plot.inventory']
            if not plot_rec and (raw_plot or (file_rec and file_rec.unit_number)):
                pname = raw_plot or file_rec.unit_number
                pdom = [('name', '=ilike', pname)]
                if soc:
                    pdom.append(('society_id', '=', soc.id))
                plot_rec = Plot.search(pdom, limit=1)

            # 5. Match Member & Check Society Membership
            member = file_rec.membership_id if file_rec else env['res.member']
            if not member and raw_tracking:
                member = members_by_ref.get(raw_tracking.upper()) or env['res.member']
            if not member and raw_cnic:
                digits = re.sub(r'\D', '', raw_cnic)
                cands = members_by_cnic.get(digits, [])
                if raw_member:
                    member = next((m for m in cands if _name_key(m.name) == _name_key(raw_member)), False) or (cands[0] if cands else env['res.member'])
                elif cands:
                    member = cands[0]
            if not member and raw_member:
                cands = members_by_name.get(_name_key(raw_member), [])
                if soc:
                    in_soc = [m for m in cands if any(f.society_id == soc for f in files_by_member.get(m.id, []))]
                    member = in_soc[0] if len(in_soc) == 1 else (cands[0] if len(cands) == 1 else env['res.member'])
                elif len(cands) == 1:
                    member = cands[0]

            effective_soc = target_soc or soc
            status_labels = dict(env['file']._fields['file_status']._description_selection(env))
            if file_rec and file_rec.membership_id and (not target_soc or file_rec.society_id == target_soc):
                is_member = 'yes'
                fst = status_labels.get(file_rec.file_status, file_rec.file_status or '-')
                member_note = _('Member of %(soc)s (%(fn)s / %(tr)s, Status: %(st)s, via %(by)s)',
                                soc=file_rec.society_id.name,
                                fn=file_rec.name,
                                tr=file_rec.tracking_id or file_rec.membership_id.ref or '-',
                                st=fst,
                                by=match_reason)
                stats['members'] += 1
            elif member:
                m_files = files_by_member.get(member.id, [])
                same_soc_files = [f for f in m_files if effective_soc and f.society_id == effective_soc]
                if same_soc_files:
                    is_member = 'yes'
                    sf = same_soc_files[0]
                    fst = status_labels.get(sf.file_status, sf.file_status or '-')
                    member_note = _('Member of %(soc)s via %(fn)s (%(tr)s, Status: %(st)s)',
                                    soc=sf.society_id.name, fn=sf.name,
                                    tr=member.ref or '-', st=fst)
                    stats['members'] += 1
                else:
                    is_member = 'other_society'
                    other_socs = ', '.join(sorted({f.society_id.name for f in m_files if f.society_id})) or _('No Society File')
                    member_note = _('Exists (%(ref)s), NOT member of %(soc)s (In: %(other)s)',
                                    ref=member.ref or member.name,
                                    soc=effective_soc.name if effective_soc else '-',
                                    other=other_socs)
                    row_warnings.append(member_note)
                    stats['non_members'] += 1
            else:
                is_member = 'no'
                member_note = _('Not a member of %s', effective_soc.name if effective_soc else _('society'))
                stats['non_members'] += 1

            # 6. Previous / Target Unit Type
            prev_uc = (plot_rec.unit_class_id if plot_rec else False) or (file_rec.unit_class_id if file_rec else False)
            new_uc = uc_by_name.get(_norm(raw_uc)) if raw_uc else env['unit.class']
            if raw_uc and not new_uc:
                row_warnings.append(_('Unit Type "%s" not found in Odoo.', raw_uc))

            # 7. Parse Bill / Invoice fields
            btype = CHARGE_TYPES.get(_norm(raw_btype)) if raw_btype else self.default_bill_type
            if raw_btype and not btype:
                row_warnings.append(_('Bill Type "%s" unknown; using default.', raw_btype))
                btype = self.default_bill_type
            bmonth = _month(raw_month) if raw_month not in (None, '') else self.default_bill_month
            if bmonth is False:
                row_warnings.append(_('Month "%s" invalid; using default.', _text(raw_month)))
                bmonth = self.default_bill_month
            due_date = _date(raw_due) if raw_due not in (None, '') else (
                bmonth + relativedelta(days=9) if bmonth else self.default_due_date
            )
            if due_date is False:
                due_date = self.default_due_date

            amount_num = _number(raw_amount)
            if amount_num is False:
                row_warnings.append(_('Amount "%s" is not a number.', _text(raw_amount)))
                amount_num = 0.0
            amount_val = amount_num or 0.0

            prev_num = _number(raw_prev)
            cur_num = _number(raw_cur)
            rate_num = _number(raw_rate)
            meter_no = raw_meter
            prev_reading = 0.0
            cur_reading = 0.0
            unit_rate = 0.0

            if file_rec and self.create_draft_mode in ('bill', 'invoice'):
                if btype == 'utility' and amount_val <= 0:
                    u_rule = UtilityRule._rule_for(file_rec)
                    if u_rule and u_rule.amount:
                        amount_val = u_rule.amount
                elif btype == 'electricity':
                    m_no, last_prev, _last = Bill._previous_reading_for(file_rec, month=bmonth)
                    meter_no = meter_no or m_no or file_rec.meter_no
                    prev_reading = prev_num if isinstance(prev_num, float) else (last_prev or 0.0)
                    cur_reading = cur_num if isinstance(cur_num, float) else 0.0
                    phase_sel = file_rec.meter_phase or file_rec._default_meter_phase() or 'single'
                    unit_rate = rate_num if isinstance(rate_num, float) and rate_num > 0 else Bill._electricity_tariff_for(file_rec, phase_sel)
                    if cur_reading and cur_reading < prev_reading:
                        row_errors.append(
                            _('Current reading (%(cur)s) < Previous reading (%(prev)s).',
                              cur=cur_reading, prev=prev_reading)
                        )
                    elif cur_reading and unit_rate > 0 and amount_val <= 0:
                        amount_val = round(max(cur_reading - prev_reading, 0.0) * unit_rate)

                if self.create_draft_mode == 'invoice' and not file_rec.membership_id.partner_id:
                    row_errors.append(_('Matched File %s has no accounting partner for invoice.', file_rec.name))
                if btype == 'utility' and amount_val <= 0:
                    row_warnings.append(_('Amount is 0 and no Utility rule matched (draft skipped).'))
                if btype == 'electricity' and self.create_draft_mode == 'bill' and (not cur_reading or unit_rate <= 0):
                    row_warnings.append(_('Electricity bill will be drafted without complete reading/rate.'))
                if btype == 'electricity' and self.create_draft_mode == 'invoice' and amount_val <= 0:
                    row_warnings.append(_('Electricity invoice amount is 0 (draft skipped).'))

                # Duplicate detection
                if bmonth:
                    dkey = (file_rec.id, btype, bmonth)
                    if dkey in seen_bill_keys:
                        row_warnings.append(_('Duplicate row in Excel for same File + Month + Bill Type.'))
                    else:
                        seen_bill_keys.add(dkey)
                        if self.create_draft_mode == 'bill':
                            existing_bill = Bill.search([
                                ('file_id', '=', file_rec.id),
                                ('bill_month', '=', bmonth),
                                ('bill_type', 'in', (btype, 'combined')),
                                ('state', '!=', 'cancel'),
                            ], limit=1)
                            if existing_bill:
                                row_warnings.append(_('Bill already exists: %s (%s).', existing_bill.name, existing_bill.state))
                        elif self.create_draft_mode == 'invoice':
                            prop_type = 'maintenance_charges' if btype == 'utility' else 'society_charges'
                            existing_inv = Move.search([
                                ('file_ids', '=', file_rec.id),
                                ('invoice_date', '=', bmonth),
                                ('property_invoice_type', '=', prop_type),
                                ('state', '!=', 'cancel'),
                            ], limit=1)
                            if existing_inv:
                                row_warnings.append(_('Invoice already exists: %s (%s).', existing_inv.name, existing_inv.state))

            if row_errors:
                status = 'error'
                stats['errors'] += 1
                for msg in row_errors:
                    errors.append((ws.title, row_num, msg))
            elif row_warnings:
                status = 'warning'
                stats['warnings'] += 1
            else:
                status = 'ready'
                stats['ready'] += 1
            for msg in row_warnings:
                warnings.append((ws.title, row_num, msg))
            stats['total'] += 1

            preview_cmds.append((0, 0, {
                'row_number': row_num,
                'raw_society': raw_soc,
                'raw_phase': raw_phase,
                'raw_sector': raw_sector,
                'raw_file_no': raw_file_no,
                'raw_tracking_id': raw_tracking,
                'raw_plot_no': raw_plot,
                'raw_member_name': raw_member,
                'raw_unit_class': raw_uc,
                'society_id': soc.id if soc else False,
                'phase_id': phase.id if phase else False,
                'sector_id': sector.id if sector else False,
                'file_id': file_rec.id if file_rec else False,
                'plot_id': plot_rec.id if plot_rec else False,
                'member_id': member.id if member else False,
                'previous_unit_class_id': prev_uc.id if prev_uc else False,
                'new_unit_class_id': new_uc.id if new_uc else False,
                'is_society_member': is_member,
                'member_status_note': member_note,
                'bill_type': btype,
                'bill_month': bmonth,
                'due_date': due_date,
                'amount': amount_val,
                'meter_no': meter_no or False,
                'previous_reading': prev_reading,
                'current_reading': cur_reading,
                'unit_rate': unit_rate,
                'status': status,
                'message': ' | '.join(row_errors + row_warnings) if (row_errors or row_warnings) else _('OK - Ready'),
            }))

        return preview_cmds, stats, errors, warnings

    def _mapping_report_html(self, stats, errors, warnings, created=None, done=False):
        head = _('Imported') if done else _('Preview & Verification - nothing is saved yet')
        rows = [
            (_('Total Excel Rows'), stats['total']),
            (_('Society Members (Yes)'), stats['members']),
            (_('Not Members / Other Society'), stats['non_members']),
            (_('Ready Rows'), stats['ready']),
            (_('Warning Rows'), stats['warnings']),
            (_('Error Rows (skipped)'), stats['errors']),
        ]
        if created:
            rows.extend([
                (_('Draft Monthly Bills Created'), created.get('bills', 0)),
                (_('Draft Customer Invoices Created'), created.get('invoices', 0)),
                (_('Draft Unit Type Conversions Created'), created.get('conversions', 0)),
                (_('Rows Skipped (duplicate / 0 amount / error)'), created.get('skipped', 0)),
            ])
        html = Markup(
            '<h4 class="o_mei_head">%s</h4><table class="table table-sm table-bordered o_mei_summary" style="width:auto">'
        ) % head
        for label, value in rows:
            html += Markup('<tr><td>%s</td><td class="text-end" data-count="%s"><b>%s</b></td></tr>') % (
                label, value, value
            )
        html += Markup('</table>')
        for title, items, cls in (
            (_('Errors (skipped)'), errors, 'text-danger'),
            (_('Warnings'), warnings, 'text-warning'),
        ):
            if not items:
                continue
            html += Markup(
                '<h5 class="%s">%s (%s)</h5><table class="table table-sm table-striped">'
                '<tr><th>Sheet</th><th>Row</th><th>Details</th></tr>'
            ) % (cls, title, len(items))
            for sheet, row, msg in items[:200]:
                html += Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (sheet, row, msg)
            html += Markup('</table>')
        return html

    def _import_mapped(self):
        self.ensure_one()
        Bill = self.env['maintenance.bill']
        Move = self.env['account.move']
        Conv = self.env['change.unit.type']
        Gen = self.env['maintenance.bill.generate']
        MaintCharges = self.env['maintenance.charges']

        util_product = MaintCharges._get_maintenance_charges_product_id()
        elec_product = MaintCharges._get_society_charges_product_id()

        created_bills = self.env['maintenance.bill']
        created_invoices = self.env['account.move']
        created_convs = self.env['change.unit.type']
        touched_files = self.env['file']
        skipped = 0
        seen_keys = set()

        for line in self.preview_line_ids:
            if line.status == 'error' or not line.file_id:
                skipped += 1
                continue
            f = line.file_id
            company, journal = Gen._society_journal(f.society_id)
            company = company or self.company_id
            journal = journal or Bill._default_journal_id()
            if not journal:
                skipped += 1
                continue
            month = line.bill_month or self.default_bill_month
            due = line.due_date or self.default_due_date or (month + relativedelta(days=9))
            btype = line.bill_type or self.default_bill_type

            # Optional Draft Unit Type Conversion (preserves Previous Type e.g. Plot → House)
            if (
                self.create_unit_conversions
                and line.new_unit_class_id
                and line.previous_unit_class_id
                and line.new_unit_class_id != line.previous_unit_class_id
            ):
                existing_conv = Conv.search([
                    ('unit_change_typy_line_ids.file_id', '=', f.id),
                    ('state', 'in', ('draft', 'submit')),
                ], limit=1)
                if not existing_conv:
                    conv = Conv.create({
                        'date': fields.Date.context_today(self),
                        'society_id': f.society_id.id,
                        'phase_id': f.phase_id.id,
                        'sector_id': f.sector_id.id,
                        'street_id': f.street_id.id,
                        'unit_change_typy_line_ids': [(0, 0, {
                            'inventory_id': line.plot_id.id or f.inventory_id.id,
                            'file_id': f.id,
                            'membership_id': f.membership_id.id,
                            'tracking_id': f.tracking_id,
                            'previous_unit_class_id': line.previous_unit_class_id.id,
                            'new_unit_class_id': line.new_unit_class_id.id,
                        })],
                    })
                    line.created_conversion_id = conv.id
                    created_convs |= conv
                    touched_files |= f

            if self.create_draft_mode == 'none':
                touched_files |= f
                continue

            # Only create Utility/Electricity draft bills or invoices for constructed units (House/Shop/etc., not plain Plot)
            target_uc = (
                line.new_unit_class_id
                or line.previous_unit_class_id
                or f.unit_class_id
                or f.inventory_id.unit_class_id
            )
            is_plot_only = (
                not target_uc
                or (target_uc.code or '').upper() == 'PT'
                or (target_uc.name or '').strip().lower() == 'plot'
            )
            if is_plot_only and not f.is_constructed_unit:
                skipped += 1
                continue

            dkey = (f.id, btype, month)
            if dkey in seen_keys:
                skipped += 1
                continue
            seen_keys.add(dkey)

            if self.create_draft_mode == 'bill':
                dup = Bill.search([
                    ('file_id', '=', f.id),
                    ('bill_month', '=', month),
                    ('bill_type', 'in', (btype, 'combined')),
                    ('state', '!=', 'cancel'),
                ], limit=1)
                if dup:
                    skipped += 1
                    continue
                if btype == 'utility' and line.amount <= 0:
                    skipped += 1
                    continue
                vals = {
                    'bill_type': btype,
                    'file_id': f.id,
                    'society_id': f.society_id.id,
                    'phase_id': f.phase_id.id,
                    'sector_id': f.sector_id.id,
                    'journal_id': journal.id,
                    'bill_month': month,
                    'due_date': due,
                }
                if btype == 'utility':
                    vals.update({
                        'utility_amount': line.amount,
                        'arrears_utility': f._maintenance_arrears('utility', month),
                    })
                else:
                    vals.update({
                        'meter_no': line.meter_no or f.meter_no,
                        'meter_phase': f.meter_phase or f._default_meter_phase() or 'single',
                        'previous_reading': line.previous_reading,
                        'current_reading': line.current_reading,
                        'unit_rate': line.unit_rate,
                        'arrears_electricity': f._maintenance_arrears('electricity', month),
                    })
                bill = Bill.with_company(company).create(vals)
                line.created_bill_id = bill.id
                created_bills |= bill
                touched_files |= f

            elif self.create_draft_mode == 'invoice':
                partner = f.membership_id.partner_id
                if not partner or line.amount <= 0:
                    skipped += 1
                    continue
                prop_type = 'maintenance_charges' if btype == 'utility' else 'society_charges'
                dup_inv = Move.search([
                    ('file_ids', '=', f.id),
                    ('invoice_date', '=', month),
                    ('property_invoice_type', '=', prop_type),
                    ('state', '!=', 'cancel'),
                ], limit=1)
                if dup_inv:
                    skipped += 1
                    continue
                product = util_product if btype == 'utility' else elec_product
                if not product:
                    raise UserError(_('Configure the %s product in Maintenance Settings first.', btype.title()))
                mlabel = month.strftime('%b %Y')
                desc = (
                    _('Utility / Maintenance Charges %s', mlabel)
                    if btype == 'utility'
                    else _('Electricity Charges %s', mlabel)
                )
                inv = Move.with_company(company).create({
                    'move_type': 'out_invoice',
                    'partner_id': partner.id,
                    'journal_id': journal.id,
                    'invoice_date': month,
                    'invoice_date_due': due,
                    'property_invoice_type': prop_type,
                    'ref': _('Excel Import (%s)', self.import_name or self.sheet_name or 'Import'),
                    'invoice_line_ids': [(0, 0, {
                        'product_id': product.id,
                        'name': desc,
                        'quantity': 1,
                        'price_unit': line.amount,
                        'tax_ids': [(6, 0, [])],
                    })],
                })
                inv.file_ids = f
                line.created_invoice_id = inv.id
                created_invoices |= inv
                touched_files |= f

        return created_bills, created_invoices, created_convs, touched_files, skipped

    def _plan(self):
        wb = self._open_workbook()
        house_index, house_rows = self._read_sheet(wb, HOUSES, HOUSE_COLS)
        history_index, history_rows = self._read_sheet(wb, HISTORY, HISTORY_COLS)
        if house_index is None and history_index is None:
            raise UserError(
                _('The file has no "%s" or "%s" sheet. Use Download Template to get the format.', HOUSES, HISTORY)
            )
        for title, index, needed in (
            (HOUSES, house_index, ('society', 'plot', 'member')),
            (HISTORY, history_index, ('society', 'plot', 'charge_type', 'month', 'amount')),
        ):
            if index is not None:
                missing = [
                    h for k, h, _w, _l in (HOUSE_COLS if title == HOUSES else HISTORY_COLS)
                    if k in needed and k not in index
                ]
                if missing:
                    raise UserError(
                        _('Sheet "%(sheet)s" misses the column(s): %(cols)s', sheet=title, cols=', '.join(missing))
                    )

        lists, phases, sectors = self._lists()
        plan = {
            'errors': [], 'warnings': [], 'stats': collections.Counter(),
            'members_new': collections.OrderedDict(),
            'members_write': collections.defaultdict(dict),
            'files_new': collections.OrderedDict(),
            'files_write': collections.defaultdict(dict),
            'history_new': [], 'history_write': [],
        }
        plan['file_map'] = file_map = {}

        def err(sheet, row, msg):
            plan['errors'].append((sheet, row, msg))

        def warn(sheet, row, msg):
            plan['warnings'].append((sheet, row, msg))

        Member = self.env['res.member'].with_context(active_test=False)
        files = self.env['file'].with_context(active_test=False).search(
            [('society_id', 'in', self.society_ids.ids), ('unit_number', '!=', False)], order='id'
        )
        for f in files:
            key = (f.society_id.id, f.unit_number.strip().upper())
            if key not in file_map or file_map[key].file_status in ('cancel', 'merged_and_cancel'):
                file_map[key] = f
        default_society = self.society_ids if len(self.society_ids) == 1 else self.env['society']

        def society_of(sheet, row, value):
            name = _norm(_text(value))
            if not name:
                if default_society:
                    return default_society
                err(sheet, row, _('Society is empty.'))
                return None
            soc = lists['Society'].get(name)
            if not soc:
                err(sheet, row, _('Society "%s" is not a society of %s.', _text(value), self.company_id.name))
            return soc

        def pick(sheet, row, list_name, value, label, records=None):
            text = _text(value)
            if not text:
                return None
            if list_name == 'Yes/No':
                if _norm(text) in YES:
                    return True
                if _norm(text) in NO:
                    return False
                warn(sheet, row, _('%(col)s "%(v)s" is not Yes or No: ignored.', col=label, v=text))
                return None
            options = records if records is not None else lists[list_name]
            found = options.get(_norm(text))
            if found is None and list_name in ('Ownership', 'Relation'):
                code = _norm(text).replace(' ', '_')
                found = code if code in options.values() else None
            if found is None:
                warn(sheet, row, _('%(col)s "%(v)s" is not in the list: ignored.', col=label, v=text))
            return found

        members_by_ref = {}
        members_by_cnic = collections.defaultdict(list)
        all_members = Member.search([])
        for m in all_members:
            if m.ref:
                members_by_ref[m.ref.strip().upper()] = m
            if m.cnic:
                members_by_cnic[re.sub(r'\D', '', m.cnic)].append(m)
        emails = {_norm(m.email): m for m in all_members if m.email}
        new_member_by_ref, new_member_by_cnic = {}, {}
        seen_plots = {}
        plan['house_keys'] = set()

        for row, v in house_rows:
            sheet = HOUSES
            soc = society_of(sheet, row, v.get('society'))
            plot = _text(v.get('plot')).upper()
            if not plot:
                err(sheet, row, _('Plot No is empty.'))
            if not soc or not plot:
                continue
            key = (soc.id, plot)
            if key in seen_plots:
                err(sheet, row, _('Plot %(plot)s is already on row %(row)s.', plot=plot, row=seen_plots[key]))
                continue
            seen_plots[key] = row
            file_rec = file_map.get(key)

            soc_phases = {_norm(p.name): p for p in phases.sorted('id', reverse=True) if p.society_id == soc}
            phase = pick(sheet, row, 'Phase', v.get('phase'), 'Phase', soc_phases)
            if phase is None and not file_rec and len(soc_phases) == 1:
                phase = next(iter(soc_phases.values()))
            soc_sectors = {_norm(s.name): s for s in sectors.sorted('id', reverse=True) if s.society_id == soc}
            sector = pick(sheet, row, 'Sector', v.get('sector'), 'Sector', soc_sectors)

            name = _text(v.get('member'))
            ref = _text(v.get('tracking')).upper()
            cnic = _format_cnic(_text(v.get('cnic'))) if _text(v.get('cnic')) else ''
            mvals = {}
            if name:
                mvals['name'] = name
            if cnic:
                mvals['cnic'] = cnic
            mobile_text = _text(v.get('mobile'))
            mobile_digits = re.sub(r'[^1-9]', '', mobile_text)
            if len(mobile_digits) >= 7:
                mobile = _mobile(mobile_text)
                if mobile:
                    mvals['mobile'] = mobile
                else:
                    mvals['_bad_mobile'] = mobile_text
            for col, field in (('phone', 'phone'), ('address', 'street'), ('city', 'city'), ('kin_name', 'kin_name')):
                if _text(v.get(col)):
                    mvals[field] = _text(v.get(col))
            if _text(v.get('kin_cnic')):
                mvals['kin_cnic'] = _format_cnic(_text(v.get('kin_cnic')))
            if _text(v.get('kin_mobile')):
                mvals['kin_mobile'] = _text(v.get('kin_mobile'))
            relation = pick(sheet, row, 'Relation', v.get('kin_relation'), 'Nominee Relation')
            if relation:
                mvals['kin_member_relation'] = relation
            email = _text(v.get('email'))
            if email:
                mvals['email'] = email

            member, member_key = None, None
            if ref and ref in members_by_ref:
                member = members_by_ref[ref]
            elif ref and ref in new_member_by_ref:
                member_key = new_member_by_ref[ref]
            elif not ref and file_rec and file_rec.membership_id:
                member = file_rec.membership_id
            elif cnic:
                digits = re.sub(r'\D', '', cnic)
                member = next(
                    (m for m in members_by_cnic.get(digits, []) if _name_key(m.name) == _name_key(name)), None
                )
                if (
                    not member and digits in new_member_by_cnic
                    and _name_key(plan['members_new'][new_member_by_cnic[digits]].get('name')) == _name_key(name)
                ):
                    member_key = new_member_by_cnic[digits]

            if member and name and _name_key(member.name) != _name_key(name):
                if file_rec and file_rec.membership_id == member:
                    warn(sheet, row, _('Member name changes from "%(old)s" to "%(new)s".', old=member.name, new=name))
                else:
                    err(sheet, row, _(
                        'Tracking ID %(ref)s belongs to "%(old)s", not "%(new)s".',
                        ref=member.ref, old=member.name, new=name,
                    ))
                    continue

            if 'email' in mvals:
                owner = emails.get(_norm(email))
                if owner and owner != member:
                    warn(sheet, row, _('Email %(e)s is used by member %(m)s: not saved.', e=email, m=owner.name))
                    del mvals['email']
                elif member:
                    emails[_norm(email)] = member

            if '_bad_mobile' in mvals:
                bad = mvals.pop('_bad_mobile')
                if not member or (not _same(member.mobile, bad) and not _same(member.phone, bad)):
                    warn(sheet, row, _('Mobile "%s" is not like 0300-1234567: saved as Phone.', bad))
                    mvals.setdefault('phone', bad)

            if member:
                changes = {f: val for f, val in mvals.items() if not _same(member[f], val, f)}
                if changes:
                    plan['members_write'][member].update(changes)
            elif member_key:
                plan['members_new'][member_key].update(
                    {f: val for f, val in mvals.items() if not plan['members_new'][member_key].get(f)}
                )
            else:
                if not name:
                    err(sheet, row, _('Member Name is empty.'))
                    continue
                member_key = 'new-%s' % row
                if ref:
                    mvals['ref'] = ref
                    new_member_by_ref[ref] = member_key
                if cnic:
                    new_member_by_cnic[re.sub(r'\D', '', cnic)] = member_key
                mvals['company_type'] = 'person'
                plan['members_new'][member_key] = mvals

            fvals = {}
            if phase:
                fvals['phase_id'] = phase.id
            if sector:
                fvals['sector_id'] = sector.id
            for col, field, list_name in (
                ('category', 'category_id', 'Category'),
                ('product', 'unit_category_type_id', 'Product'),
                ('unit_class', 'unit_class_id', 'Unit Class'),
                ('agent', 'maintenance_recovery_agent_id', 'Recovery Agent'),
            ):
                rec = pick(sheet, row, list_name, v.get(col), dict((k, h) for k, h, _w, _l in HOUSE_COLS)[col])
                if rec:
                    fvals[field] = rec.id
            ownership = pick(sheet, row, 'Ownership', v.get('ownership'), 'Ownership Type')
            if ownership:
                fvals['file_ownership_type'] = ownership
            for col, field in (('exemption', 'exemption'), ('service_charge', 'service_charge')):
                yes = pick(sheet, row, 'Yes/No', v.get(col), col.replace('_', ' ').title())
                if yes is not None:
                    fvals[field] = yes
            for col, field in (('area', 'standard_area'), ('meter_reading', 'opening_meter_reading')):
                num = _number(v.get(col))
                if num is False:
                    warn(sheet, row, _('%(col)s "%(v)s" is not a number: ignored.', col=col, v=_text(v.get(col))))
                elif num is not None:
                    fvals[field] = num
            booking = _date(v.get('booking_date'))
            if booking is False:
                warn(sheet, row, _('Booking Date "%s" is not a date: ignored.', _text(v.get('booking_date'))))
            elif booking:
                fvals['booking_date'] = booking
            for col, field in (('meter_no', 'meter_no'), ('notes', 'notes')):
                if _text(v.get(col)):
                    fvals[field] = _text(v.get(col))

            if file_rec:
                if _text(v.get('file_no')) and _text(v.get('file_no')).upper() != (file_rec.name or '').upper():
                    warn(sheet, row, _(
                        'File No %(x)s differs from Odoo (%(o)s): File No is never changed.',
                        x=_text(v.get('file_no')), o=file_rec.name,
                    ))
                if (member and member != file_rec.membership_id) or member_key:
                    warn(sheet, row, _(
                        'Plot %(plot)s changes member from "%(old)s" to "%(new)s".',
                        plot=plot, old=file_rec.membership_id.name or '-', new=name,
                    ))
                    fvals['_member'] = member or member_key
                changes = {}
                for f, val in fvals.items():
                    if f == '_member':
                        changes[f] = val
                        continue
                    cur = file_rec[f]
                    cur = cur.id if isinstance(cur, models.BaseModel) else cur
                    if (cur or False) != (val or False):
                        changes[f] = val
                if changes:
                    plan['files_write'][file_rec].update(changes)
                    plan['stats']['houses_updated'] += 1
                else:
                    plan['stats']['houses_unchanged'] += 1
            else:
                fvals.update({
                    'society_id': soc.id,
                    'unit_number': plot,
                    '_member': member or member_key,
                    'project_type': soc.project_type or 'housing_society',
                    'type': 'normal',
                })
                inventory = self.env['plot.inventory'].search(
                    [('society_id', '=', soc.id), ('name', '=ilike', plot), ('file_id', '=', False)], limit=1
                )
                if inventory:
                    fvals['inventory_id'] = inventory.id
                plan['files_new'][key] = fvals
                plan['stats']['houses_new'] += 1
            plan['house_keys'].add(key)

        plan['stats']['members_new'] = len(plan['members_new'])
        plan['stats']['members_updated'] = len(plan['members_write'])

        file_ids = [f.id for f in file_map.values()]
        existing = collections.defaultdict(list)
        for h in self.env['maintenance.charges.history'].search([('file_id', 'in', file_ids)], order='id'):
            existing[(h.file_id.id, h.charge_type, h.date.replace(day=1))].append(h)
        seen_rows = {}
        for row, v in history_rows:
            sheet = HISTORY
            soc = society_of(sheet, row, v.get('society'))
            plot = _text(v.get('plot')).upper()
            if not plot:
                err(sheet, row, _('Plot No is empty.'))
            if not soc or not plot:
                continue
            key = (soc.id, plot)
            file_rec = file_map.get(key)
            if not file_rec and key not in plan['files_new']:
                err(sheet, row, _('Plot %(plot)s of %(soc)s is not in Odoo and not in sheet Houses.', plot=plot, soc=soc.name))
                continue
            ctype = CHARGE_TYPES.get(_norm(_text(v.get('charge_type'))))
            month = _month(v.get('month'))
            amount = _number(v.get('amount'))
            paid = _number(v.get('paid'))
            balance = _number(v.get('balance'))
            pay_date = _date(v.get('payment_date'))
            problems = []
            if not ctype:
                problems.append(_('Charge Type must be Utility or Electricity (is "%s").', _text(v.get('charge_type'))))
            if not month:
                problems.append(_('Month "%s" is not a month like Sep-2026.', _text(v.get('month'))))
            if amount is None or amount is False:
                problems.append(_('Bill Amount "%s" is not a number.', _text(v.get('amount'))))
            if paid is False or balance is False:
                problems.append(_('Paid Amount / Balance must be numbers.'))
            if problems:
                for p in problems:
                    err(sheet, row, p)
                continue
            if pay_date is False:
                warn(sheet, row, _('Payment Date "%s" is not a date: ignored.', _text(v.get('payment_date'))))
                pay_date = None
            paid = paid or 0.0
            if balance is None:
                balance = max(amount - paid, 0.0)
            hkey = (key, ctype, month)
            occurrence = seen_rows.get(hkey, 0)
            seen_rows[hkey] = occurrence + 1
            status = 'paid' if balance <= 0.005 and amount > 0 else ('partial' if paid > 0 else 'not_paid')
            vals = {
                'charge_type': ctype, 'date': month, 'amount': amount, 'amount_paid': paid,
                'residual': balance, 'payment_status': status, 'payment_date': pay_date or False,
            }
            old = existing.get((file_rec.id, ctype, month), []) if file_rec else []
            if old and any(h.invoice_id for h in old):
                plan['stats']['history_from_bill'] += 1
                continue
            if occurrence < len(old) and not self.update_existing:
                plan['stats']['history_kept'] += 1
            elif occurrence < len(old):
                h = old[occurrence]
                changes = {
                    f: val for f, val in vals.items()
                    if (f in ('amount', 'amount_paid', 'residual') and abs((h[f] or 0.0) - val) > 0.005)
                    or (f == 'payment_status' and h[f] != val)
                    or (f == 'payment_date' and (h[f] or False) != val)
                }
                if changes:
                    changes['payment_date'] = vals['payment_date']
                    plan['history_write'].append((h, changes))
                    plan['stats']['history_updated'] += 1
                else:
                    plan['stats']['history_unchanged'] += 1
            else:
                plan['history_new'].append((key, vals))
                plan['stats']['history_new'] += 1
        plan['stats']['house_rows'] = len(house_rows)
        plan['stats']['history_rows'] = len(history_rows)
        return plan

    def _report(self, plan, done=False):
        s = plan['stats']
        head = _('Imported') if done else _('Check result - nothing is saved yet')
        rows = [
            (_('Houses (rows in sheet)'), s['house_rows']),
            (_('New houses (files)'), s['houses_new']),
            (_('Houses updated'), s['houses_updated']),
            (_('Houses unchanged'), s['houses_unchanged']),
            (_('New members'), s['members_new']),
            (_('Members updated'), s['members_updated']),
            (_('Bill rows (rows in sheet)'), s['history_rows']),
            (_('New bill rows'), s['history_new']),
            (_('Bill rows updated'), s['history_updated']),
            (_('Bill rows unchanged'), s['history_unchanged']),
            (_('Bill rows already in Odoo (kept, not overwritten)'), s['history_kept']),
            (_('Rows from real bills (kept as they are)'), s['history_from_bill']),
            (_('Rows with errors (skipped)'), len(plan['errors'])),
            (_('Warnings'), len(plan['warnings'])),
        ]
        html = Markup(
            '<h4 class="o_mei_head">%s</h4><table class="table table-sm table-bordered o_mei_summary" style="width:auto">'
        ) % head
        for label, value in rows:
            html += Markup('<tr><td>%s</td><td class="text-end" data-count="%s"><b>%s</b></td></tr>') % (
                label, value, value
            )
        html += Markup('</table>')
        for title, items, cls in (
            (_('Errors (these rows are skipped)'), plan['errors'], 'text-danger o_mei_errors'),
            (_('Warnings'), plan['warnings'], 'text-warning o_mei_warnings'),
        ):
            if not items:
                continue
            html += Markup(
                '<h5 class="%s">%s (%s)</h5><table class="table table-sm table-striped %s">'
                '<tr><th>Sheet</th><th>Row</th><th>Problem</th></tr>'
            ) % (cls, title, len(items), cls)
            for sheet, row, msg in items[:500]:
                html += Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (sheet, row, msg)
            if len(items) > 500:
                html += Markup('<tr><td colspan="3">%s</td></tr>') % _('... and %s more', len(items) - 500)
            html += Markup('</table>')
        return html

    def action_check(self):
        self = self._all_company_self()
        self.ensure_one()
        if self.import_mode == 'mapping':
            if not self.mapping_line_ids:
                self.action_load_columns()
            preview_cmds, stats, errors, warnings = self._build_mapping_preview()
            self.write({
                'state': 'checked',
                'preview_line_ids': preview_cmds,
                'preview_total': stats['total'],
                'preview_members': stats['members'],
                'preview_non_members': stats['non_members'],
                'preview_ready': stats['ready'],
                'error_count': stats['errors'],
                'result_html': self._mapping_report_html(stats, errors, warnings, done=False),
            })
            return self._reopen()
        plan = self._plan()
        self.write({'state': 'checked', 'result_html': self._report(plan), 'error_count': len(plan['errors'])})
        return self._reopen()

    def action_import(self):
        self = self._all_company_self()
        self.ensure_one()
        if self.import_mode == 'mapping':
            if not self.preview_line_ids:
                self.action_check()
            created_bills, created_invoices, created_convs, touched_files, skipped = self._import_mapped()
            stats = collections.Counter({
                'total': self.preview_total,
                'members': self.preview_members,
                'non_members': self.preview_non_members,
                'ready': self.preview_ready,
                'warnings': len(self.preview_line_ids.filtered(lambda l: l.status == 'warning')),
                'errors': len(self.preview_line_ids.filtered(lambda l: l.status == 'error')),
            })
            created = {
                'bills': len(created_bills),
                'invoices': len(created_invoices),
                'conversions': len(created_convs),
                'skipped': skipped,
            }
            self.write({
                'state': 'done',
                'bill_ids': [(6, 0, created_bills.ids)],
                'invoice_ids': [(6, 0, created_invoices.ids)],
                'conversion_ids': [(6, 0, created_convs.ids)],
                'file_ids': [(6, 0, touched_files.ids)],
                'result_html': self._mapping_report_html(stats, [], [], created=created, done=True),
            })
            return self._reopen()
        plan = self._plan()
        company = self.company_id
        Member = self.env['res.member'].with_company(company)
        File = self.env['file'].with_company(company)

        new_members = {}
        if plan['members_new']:
            keys = list(plan['members_new'])
            created = Member.create([plan['members_new'][k] for k in keys])
            new_members = dict(zip(keys, created))
        for member, vals in plan['members_write'].items():
            member.with_company(company).write(vals)

        def member_of(token):
            return new_members[token] if isinstance(token, str) else token

        touched = self.env['file']
        new_files = {}
        if plan['files_new']:
            keys = list(plan['files_new'])
            vals_list = []
            for k in keys:
                vals = dict(plan['files_new'][k])
                member = member_of(vals.pop('_member'))
                vals.update({'membership_id': member.id, 'tracking_id': member.ref})
                vals_list.append(vals)
            created = File.create(vals_list)
            for k, rec, vals in zip(keys, created, vals_list):
                if not vals.get('inventory_id') and rec.unit_number != vals['unit_number']:
                    rec.unit_number = vals['unit_number']
                new_files[k] = rec
            touched |= created
        for file_rec, vals in plan['files_write'].items():
            vals = dict(vals)
            if '_member' in vals:
                member = member_of(vals.pop('_member'))
                vals.update({'membership_id': member.id, 'tracking_id': member.ref})
            file_rec.with_company(company).write(vals)
            touched |= file_rec

        History = self.env['maintenance.charges.history']
        renumber = set()
        new_vals = []
        for key, vals in plan['history_new']:
            file_rec = new_files.get(key) or plan['file_map'][key]
            new_vals.append(dict(vals, file_id=file_rec.id))
            renumber.add((file_rec.id, vals['charge_type']))
            touched |= file_rec
        if new_vals:
            History.create(new_vals)
        for h, vals in plan['history_write']:
            h.write(vals)
            touched |= h.file_id
        for file_id, ctype in renumber:
            rows = History.search([('file_id', '=', file_id), ('charge_type', '=', ctype)], order='date, id')
            for n, h in enumerate(rows, 1):
                if h.installment_number != n:
                    h.installment_number = n

        self.write({
            'state': 'done',
            'result_html': self._report(plan, done=True),
            'error_count': len(plan['errors']),
            'file_ids': [(6, 0, touched.ids)],
        })
        return self._reopen()

    def action_show_files(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Imported Houses'),
            'res_model': 'file',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.file_ids.ids)],
            'context': {'active_test': False},
        }

    def action_show_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Created Draft Bills'),
            'res_model': 'maintenance.bill',
            'view_mode': 'list,form',
            'views': [
                (self.env.ref('society_maintenance.maintenance_bill_list_all').id, 'list'),
                (self.env.ref('society_maintenance.maintenance_bill_form').id, 'form'),
            ],
            'domain': [('id', 'in', self.bill_ids.ids)],
        }

    def action_show_invoices(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Created Draft Invoices'),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.invoice_ids.ids)],
        }

    def action_show_conversions(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Created Unit Type Conversions'),
            'res_model': 'change.unit.type',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.conversion_ids.ids)],
        }

    def action_reset(self):
        self.write({
            'state': 'draft', 'import_file': False, 'import_name': False,
            'sheet_name': False, 'available_sheets': False,
            'mapping_line_ids': [(5, 0, 0)], 'preview_line_ids': [(5, 0, 0)],
            'preview_total': 0, 'preview_members': 0, 'preview_non_members': 0, 'preview_ready': 0,
            'result_html': False, 'error_count': 0,
            'file_ids': [(5,)], 'bill_ids': [(5,)], 'invoice_ids': [(5,)], 'conversion_ids': [(5,)],
        })
        return self._reopen()

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
            'name': _('Import from Excel'),
        }
