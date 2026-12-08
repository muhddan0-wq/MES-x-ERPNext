from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


class BILActionLog(Document):
    """The BIL audit trail, idempotency record and approval-token store.

    Rows are written only by bil_ai.utils.action_log (which sets flags.bil_writer). Nobody edits or deletes them
    through the desk or the API: no role has create, write or delete permission, and the guards below refuse a
    write that does not come from the writer, even one with ignore_permissions."""

    def before_insert(self):
        self._guard()

    def validate(self):
        self._guard()

    def on_trash(self):
        if not self.flags.bil_writer:
            frappe.throw(_("BIL Action Log rows cannot be deleted."), frappe.PermissionError)

    def _guard(self):
        if not self.flags.bil_writer:
            frappe.throw(_("BIL Action Log rows are written only by BIL AI."), frappe.PermissionError)
