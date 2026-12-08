from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


class BILSettings(Document):
    def validate(self):
        if (self.approval_token_ttl_minutes or 0) < 1:
            frappe.throw(_("Approval Token TTL must be at least 1 minute."))
        if not 1 <= (self.max_list_rows or 0) <= 500:
            frappe.throw(_("Max List Rows must be between 1 and 500."))
        if self.default_model and frappe.db.get_value("Flow Model", self.default_model, "embedding"):
            frappe.throw(_("Default Model must be a chat model, not an embedding model."))
