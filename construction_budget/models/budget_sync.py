# -*- coding: utf-8 -*-
"""Keeps two line tables in step (Cost Sheet <-> Task Budget <-> Project Budget).

Lines are paired by their description (then in order); a paired line is written only
when a value really differs, a new line is created, a line no longer there is removed.
Every sync runs with the context key SYNC_KEY so the writes it makes do not start
another sync back the other way."""
from collections import defaultdict

SYNC_KEY = 'cc_budget_sync'
DIM_FIELDS = ('number', 'length', 'width', 'height')


def line_key(line, name_field='name'):
    return ((line[name_field] or line.product_id.name or '').strip())


def _differs(line, fname, value):
    field = line._fields[fname]
    current = line[fname]
    if field.type == 'many2one':
        return (current.id or False) != (value or False)
    if field.type in ('float', 'monetary', 'integer'):
        return abs((current or 0.0) - (value or 0.0)) > 1e-6
    return (current or False) != (value or False)


def sync_budget_lines(model, existing, vals_list, extra=None, keep=None):
    """Make `existing` (lines of `model`) match `vals_list`.

    A vals may carry 'quantity': the target quantity. When the paired line already has
    it, its Number / Length / Width / Height are kept (so dimensions entered on the
    budget are not flattened to Number x 1 x 1 x 1).
    `keep(line)` -> True keeps an unpaired existing line instead of removing it."""
    env_model = model.with_context(**{SYNC_KEY: True})
    existing = existing.with_context(**{SYNC_KEY: True})
    pool = defaultdict(list)
    for line in existing.sorted('id'):
        pool[line_key(line)].append(line)
    to_create = []
    for vals in vals_list:
        vals = dict(vals, **(extra or {}))
        qty = vals.pop('quantity', None)
        match = pool[(vals.get('name') or '').strip()]
        if not match:
            to_create.append(vals)
            continue
        line = match.pop(0)
        if qty is not None and abs(line.quantity - qty) <= 1e-6:
            for f in DIM_FIELDS:
                vals.pop(f, None)
        # a value the source does not have (no product / UoM / category) is not blanked
        for f in ('product_id', 'uom_id', 'category_id'):
            if not vals.get(f):
                vals.pop(f, None)
        upd = {f: v for f, v in vals.items() if f in line._fields and _differs(line, f, v)}
        if upd:
            line.write(upd)
    left = env_model.browse([l.id for lines in pool.values() for l in lines])
    if keep:
        left = left.filtered(lambda l: not keep(l))
    left.unlink()
    if to_create:
        env_model.create(to_create)
