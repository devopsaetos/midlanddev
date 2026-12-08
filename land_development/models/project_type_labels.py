# -*- coding: utf-8 -*-
"""Project-type aware labels (Housing Society vs Skyscraper).

The real_estate models were written for housing societies, so their field
labels say Society / Phase / Sector / Plot.  For a Skyscraper project the same
fields mean Project / Building / Floor / Unit.

Two cases are handled here, on every model, while the view architecture is
built (``_get_view``), so no view has to repeat the same field twice by hand:

1. Building app: every label in form, list and search views is rewritten to
   the Skyscraper wording.  The Building actions put
   ``'project_labels_view_ref': 'skyscraper'`` in their context: the web client
   only sends ``lang`` and ``*_view_ref`` keys to ``get_views`` (and drops
   ``*_view_ref`` keys for related records), and Odoo itself only reads
   ``form_view_ref`` / ``list_view_ref`` / ... so this key reaches the server
   for the action's own views, is part of the view cache key, and does
   nothing else.  ``current_view`` = building is honoured too for server-side
   callers.

2. Any other form view of a model that has a ``project_type`` field (Deal
   Management, Real Estate, ...): each field / label whose text uses the
   Housing Society wording is shown twice - the original one when the record
   is not a Skyscraper, a renamed copy when it is.  Inside one2many / many2many
   lists the copy is a column switched with ``column_invisible`` on
   ``parent.project_type``, so the column header follows the selection too.
"""
import re

from odoo import api, models

BUILDING_CONTEXT_VALUES = ('building', 'buildings', 'landdevelopment')
LABELS_CONTEXT_KEY = 'project_labels_view_ref'

_WORDS = {
    'Society': 'Project', 'Societies': 'Projects',
    'Phase': 'Building', 'Phases': 'Buildings',
    'Sector': 'Floor', 'Sectors': 'Floors',
    'Plot': 'Unit', 'Plots': 'Units',
}
_WORD_RE = re.compile(r'\b(%s)\b' % '|'.join(sorted(_WORDS, key=len, reverse=True)))
_BLOCK_RE = re.compile(r'\b(Blocks?)\b')

# x2many / container tags whose label we rename but never duplicate
_LABEL_TAGS = ('group', 'page', 'separator', 'filter', 'button')
_VIEW_TAGS = ('form', 'list', 'kanban', 'search')


def skyscraper_label(text, field_name=None):
    """Return ``text`` in Skyscraper wording (unchanged if nothing applies)."""
    if not text:
        return text
    # the project type itself ("Housing Society") is a name, not a level
    new = _WORD_RE.sub(lambda m: _WORDS[m.group(1)], text.replace('Housing Society', '\x00'))
    new = new.replace('\x00', 'Housing Society')
    if field_name and _BLOCK_RE.search(new):
        # "Block" is used for both levels in the old views: keep the meaning of
        # the field it labels (phase -> Building, sector -> Floor).
        if 'phase' in field_name:
            new = _BLOCK_RE.sub(lambda m: 'Buildings' if m.group(1) == 'Blocks' else 'Building', new)
        elif 'sector' in field_name:
            new = _BLOCK_RE.sub(lambda m: 'Floors' if m.group(1) == 'Blocks' else 'Floor', new)
    # neutral labels such as "Society / Project" become "Project / Project"
    parts = [p.strip() for p in new.split('/')]
    if len(parts) == 2 and parts[0] and parts[0] == parts[1]:
        new = parts[0]
    return new


def _is_true(value):
    return (value or '').strip() in ('1', 'True', 'true')


def _or(expr, extra):
    expr = (expr or '').strip()
    if not expr or expr in ('0', 'False', 'false'):
        return extra
    if _is_true(expr):
        return expr
    return '(%s) or %s' % (expr, extra)


class Base(models.AbstractModel):
    _inherit = 'base'

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @api.model
    def _re_building_labels(self):
        ctx = self.env.context
        return ctx.get(LABELS_CONTEXT_KEY) == 'skyscraper' or ctx.get('current_view') in BUILDING_CONTEXT_VALUES

    @api.model
    def _re_has_project_type(self, model=None):
        model = model if model is not None else self
        field = model._fields.get('project_type')
        if not field or field.type != 'selection':
            return False
        selection = field.selection
        if callable(selection) or isinstance(selection, str):
            return True
        return any(key == 'skyscraper' for key, _label in selection)

    def _re_node_model(self, node, models_by_node):
        """Model of the record a node belongs to (walks up to the closest view tag)."""
        parent = node.getparent()
        while parent is not None:
            if parent in models_by_node:
                return models_by_node[parent]
            parent = parent.getparent()
        return self

    def _re_map_subviews(self, arch):
        """{view node: model} for the root view and every inline x2many subview."""
        models_by_node = {arch: self}

        def walk(node, model):
            for child in node:
                if not isinstance(child.tag, str):
                    continue
                sub_model = model
                if child.tag == 'field':
                    field = model._fields.get(child.get('name'))
                    if field is not None and field.relational and field.comodel_name in self.env:
                        for sub in child:
                            if isinstance(sub.tag, str) and sub.tag in _VIEW_TAGS:
                                comodel = self.env[field.comodel_name]
                                models_by_node[sub] = comodel
                                walk(sub, comodel)
                        continue
                walk(child, sub_model)

        walk(arch, self)
        return models_by_node

    @staticmethod
    def _re_field_label(model, node):
        if node.get('string'):
            return node.get('string')
        name = node.get('for') if node.tag == 'label' else node.get('name')
        field = model._fields.get(name or '')
        return field.string if field is not None else None

    # ------------------------------------------------------------------
    # 1. Building app: rename everything
    # ------------------------------------------------------------------
    def _re_apply_building_labels(self, arch):
        models_by_node = self._re_map_subviews(arch)
        for node in arch.iter():
            if not isinstance(node.tag, str):
                continue
            if node.tag in ('field', 'label'):
                model = self._re_node_model(node, models_by_node)
                label = self._re_field_label(model, node)
                name = node.get('for') if node.tag == 'label' else node.get('name')
                new = skyscraper_label(label, name)
                if label and new != label:
                    node.set('string', new)
            elif node.tag in _LABEL_TAGS and node.get('string'):
                node.set('string', skyscraper_label(node.get('string'), node.get('name')))
            elif node.tag in _VIEW_TAGS and node.get('string'):
                node.set('string', skyscraper_label(node.get('string')))

    # ------------------------------------------------------------------
    # 2. Forms of project-typed records: switch with the selection
    # ------------------------------------------------------------------
    def _re_apply_dynamic_labels(self, arch):
        models_by_node = self._re_map_subviews(arch)
        root_has_pt = self._re_has_project_type()
        need_pt = set()

        for view_node, model in list(models_by_node.items()):
            is_root = view_node is arch
            if view_node.tag not in ('form', 'list'):
                continue
            if view_node.tag == 'list':
                if is_root or not root_has_pt:
                    continue  # no single record to follow
                expr, column = 'parent.project_type', True
            elif self._re_has_project_type(model):
                expr, column = 'project_type', False
                need_pt.add(view_node)
            elif not is_root and root_has_pt:
                expr, column = 'parent.project_type', False
            else:
                continue

            for node in list(self._re_own_nodes(view_node, models_by_node)):
                if node.tag in ('field', 'label'):
                    if node.tag == 'field':
                        field = model._fields.get(node.get('name'))
                        if field is None or field.type in ('one2many', 'many2many'):
                            continue
                    # in a list, invisible="1" only blanks the cells - the
                    # column header is still shown, so it is renamed too
                    if _is_true(node.get('column_invisible')) or (not column and _is_true(node.get('invisible'))):
                        continue
                    label = self._re_field_label(model, node)
                    name = node.get('for') if node.tag == 'label' else node.get('name')
                    new = skyscraper_label(label, name)
                    if not label or new == label:
                        continue
                    copy = self._re_copy(node)
                    copy.set('string', new)
                    if column:
                        node.set('column_invisible', _or(node.get('column_invisible'), "%s == 'skyscraper'" % expr))
                        copy.set('column_invisible', _or(copy.get('column_invisible'), "%s != 'skyscraper'" % expr))
                    else:
                        node.set('invisible', _or(node.get('invisible'), "%s == 'skyscraper'" % expr))
                        copy.set('invisible', _or(copy.get('invisible'), "%s != 'skyscraper'" % expr))
                    node.addnext(copy)
                elif node.tag in ('group', 'page', 'separator') and node.get('string'):
                    label = node.get('string')
                    new = skyscraper_label(label, node.get('name'))
                    if new != label:
                        # containers can't be duplicated without their content
                        node.set('string', '%s / %s' % (label.strip(), new.strip()))

        for view_node in need_pt:
            has_pt = any(
                n.tag == 'field' and n.get('name') == 'project_type'
                for n in self._re_own_nodes(view_node, models_by_node)
            )
            if not has_pt:
                target = view_node.find('sheet') if view_node.find('sheet') is not None else view_node
                pt = target.makeelement('field', {'name': 'project_type', 'invisible': '1'})
                target.insert(0, pt)

    @staticmethod
    def _re_own_nodes(view_node, models_by_node):
        """Nodes of ``view_node`` that are not inside one of its subviews."""
        stack = list(view_node)
        while stack:
            node = stack.pop(0)
            if not isinstance(node.tag, str):
                continue
            if node in models_by_node:
                continue
            yield node
            stack[0:0] = list(node)

    @staticmethod
    def _re_copy(node):
        copy = node.makeelement(node.tag, dict(node.attrib))
        copy.text = node.text
        for child in node:
            copy.append(child.__copy__())
        copy.tail = node.tail
        return copy

    # ------------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------------
    @api.model
    def _get_view_cache_key(self, view_id=None, view_type='form', **options):
        key = super()._get_view_cache_key(view_id, view_type, **options)
        return key + (self._re_building_labels(),)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields, attributes)
        if self._re_building_labels():
            # field descriptions feed "Custom Group" / "Add Custom Filter" / exports
            for name, desc in res.items():
                if desc.get('string'):
                    desc['string'] = skyscraper_label(desc['string'], name)
        return res

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type not in ('form', 'list', 'search'):
            return arch, view
        if self._re_building_labels():
            self._re_apply_building_labels(arch)
        elif view_type == 'form' and self._re_has_project_type():
            self._re_apply_dynamic_labels(arch)
        return arch, view
