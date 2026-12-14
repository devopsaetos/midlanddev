# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import ValidationError


class ConstructionLinkMixin(models.AbstractModel):
    """Keeps a record's Cost Sheet / Project / Stage / Task consistent.

    * a Task Cost Sheet belongs to one task (and so one project and that task's stage);
    * a Stage Cost Sheet to a project and one of its task stages, no task;
    * a Project Cost Sheet to a project, no stage and no task.

    Picking any of them fills or clears the others: a task gets its task's sheet (and its
    stage); a stage without a task gets the stage's sheet and limits the tasks to that stage;
    a project alone gets the project's own sheet.
    Used by vendor bills, bill lines, purchase orders and PO lines - each names its own fields."""
    _name = 'construction.link.mixin'
    _description = 'Cost Sheet / Project / Stage / Task links'

    _cc_sheet_field = 'task_cost_sheet_id'
    _cc_project_field = 'construction_project_id'
    _cc_task_field = 'construction_task_id'
    _cc_stage_field = 'construction_stage_id'

    @api.model
    def _cc_sheet_project(self, sheet):
        return sheet.project_id or sheet.task_id.project_id

    @api.model
    def _cc_sheet_stage(self, sheet):
        """The stage a Cost Sheet stands for: a Stage sheet's own stage, a Task sheet's task stage."""
        return sheet.stage_id if sheet.sheet_type == 'stage' else sheet.task_id.stage_id

    @api.model
    def _cc_sheet_of_task(self, task):
        if not task:
            return self.env['task.cost.sheet']
        return self.env['task.cost.sheet']._sheet_for(task.project_id, task)

    def _cc_use_project_sheet(self):
        """Whether a project picked without a task books on the Project / Stage Cost Sheet."""
        return True

    def _cc_has_stage(self):
        return self._cc_stage_field in self._fields

    def _cc_stage(self):
        return self[self._cc_stage_field] if self._cc_has_stage() else self.env['project.task.type']

    def _cc_set_stage(self, stage):
        if self._cc_has_stage():
            self[self._cc_stage_field] = stage

    # ── onchange helpers (the concrete models bind them to their own fields) ──

    def _cc_apply_sheet(self):
        sheet = self[self._cc_sheet_field]
        if sheet:
            self[self._cc_project_field] = self._cc_sheet_project(sheet)
            self[self._cc_task_field] = sheet.task_id
            self._cc_set_stage(self._cc_sheet_stage(sheet))

    def _cc_apply_task(self):
        task = self[self._cc_task_field]
        if task:
            self[self._cc_project_field] = task.project_id
            self._cc_set_stage(task.stage_id)
            if self[self._cc_sheet_field].task_id != task:
                self[self._cc_sheet_field] = self._cc_sheet_of_task(task)
        elif self[self._cc_sheet_field].task_id:
            # task cleared: back to the stage's / project's own sheet
            self[self._cc_sheet_field] = self._cc_default_sheet()

    def _cc_apply_stage(self):
        stage = self._cc_stage()
        task, sheet = self[self._cc_task_field], self[self._cc_sheet_field]
        if task and stage and task.stage_id != stage:
            # the task is in another stage: the user is booking on the stage, not that task
            self[self._cc_task_field] = task = False
        if not task and not (stage and sheet.sheet_type == 'stage' and sheet.stage_id == stage):
            self[self._cc_sheet_field] = self._cc_default_sheet()

    def _cc_apply_project(self):
        project = self[self._cc_project_field]
        task, sheet = self[self._cc_task_field], self[self._cc_sheet_field]
        stage = self._cc_stage()
        if task and task.project_id != project:
            self[self._cc_task_field] = False
        if stage and project not in stage.project_ids:
            self._cc_set_stage(False)
        if sheet and self._cc_sheet_project(sheet) != project:
            self[self._cc_sheet_field] = sheet = False
        if not sheet and not self[self._cc_task_field]:
            self[self._cc_sheet_field] = self._cc_default_sheet()

    def _cc_default_sheet(self):
        """Sheet of a record with no task: its stage's sheet, else the Project Cost Sheet."""
        if not self._cc_use_project_sheet():
            return self.env['task.cost.sheet']
        Sheet = self.env['task.cost.sheet']
        project = self[self._cc_project_field]
        stage = self._cc_stage()
        return (stage and Sheet._stage_sheet(project, stage)) or Sheet._project_sheet(project)

    def _cc_project_sheet(self):
        """Kept for callers of the former name: the sheet a task-less record books on."""
        return self._cc_default_sheet()

    # ── create / write: fill the missing links so imports and the API get them too ──

    @api.model
    def _cc_complete_vals(self, vals):
        sf, pf, tf, gf = self._cc_sheet_field, self._cc_project_field, self._cc_task_field, self._cc_stage_field
        has_stage = gf in self._fields
        if vals.get(sf):
            sheet = self.env['task.cost.sheet'].browse(vals[sf])
            if not vals.get(tf):
                vals[tf] = sheet.task_id.id
            if not vals.get(pf):
                vals[pf] = self._cc_sheet_project(sheet).id
            if has_stage and not vals.get(gf):
                vals[gf] = self._cc_sheet_stage(sheet).id or False
        elif vals.get(tf):
            task = self.env['project.task'].browse(vals[tf])
            if sf not in vals:
                vals[sf] = self._cc_sheet_of_task(task).id
            if not vals.get(pf):
                vals[pf] = task.project_id.id
            if has_stage and not vals.get(gf):
                vals[gf] = task.stage_id.id or False
        return vals

    def _cc_check_links(self):
        for rec in self:
            sheet = rec[self._cc_sheet_field]
            project = rec[self._cc_project_field]
            task = rec[self._cc_task_field]
            stage = rec._cc_stage()
            if task and project and task.project_id != project:
                raise ValidationError(_('Task "%(task)s" does not belong to Project "%(project)s".',
                                        task=task.display_name, project=project.display_name))
            if sheet and project and self._cc_sheet_project(sheet) != project:
                raise ValidationError(_('Cost Sheet "%(sheet)s" does not belong to Project "%(project)s".',
                                        sheet=sheet.display_name, project=project.display_name))
            if sheet and task and sheet.task_id != task:
                raise ValidationError(_('Cost Sheet "%(sheet)s" is not the Cost Sheet of Task "%(task)s".',
                                        sheet=sheet.display_name, task=task.display_name))
            if sheet and stage and sheet.sheet_type == 'stage' and sheet.stage_id != stage:
                raise ValidationError(_('Cost Sheet "%(sheet)s" is not the Cost Sheet of Stage "%(stage)s".',
                                        sheet=sheet.display_name, stage=stage.display_name))
            if stage and project and project not in stage.project_ids:
                raise ValidationError(_('Stage "%(stage)s" is not a stage of Project "%(project)s".',
                                        stage=stage.display_name, project=project.display_name))
