# -*- coding: utf-8 -*-
"""Fill the new Stage field of existing purchase orders, vendor bills and their lines from
their Cost Sheet (a Stage Cost Sheet's stage, else the task's stage) or their task.
Only empty Stage fields are filled; nothing else changes."""


def _column(cr, table, column):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, column))
    return bool(cr.fetchone())


def _fill(cr, table, sheet_col, task_col):
    if not (_column(cr, table, 'construction_stage_id') and _column(cr, table, sheet_col)):
        return
    cr.execute(f"""
        UPDATE {table} r
           SET construction_stage_id = COALESCE(
                   CASE WHEN cs.sheet_type = 'stage' THEN cs.stage_id END, st.stage_id)
          FROM task_cost_sheet cs
          LEFT JOIN project_task st ON st.id = cs.task_id
         WHERE r.{sheet_col} = cs.id
           AND r.construction_stage_id IS NULL
    """)
    if _column(cr, table, task_col):
        cr.execute(f"""
            UPDATE {table} r
               SET construction_stage_id = t.stage_id
              FROM project_task t
             WHERE r.{task_col} = t.id
               AND r.construction_stage_id IS NULL
               AND t.stage_id IS NOT NULL
        """)


def migrate(cr, version):
    _fill(cr, 'purchase_order', 'task_cost_sheet_id', 'task_id')
    _fill(cr, 'purchase_order_line', 'task_cost_sheet_id', 'construction_task_id')
    _fill(cr, 'account_move', 'task_cost_sheet_id', 'task_id')
    _fill(cr, 'account_move_line', 'task_cost_sheet_id', 'construction_task_id')
