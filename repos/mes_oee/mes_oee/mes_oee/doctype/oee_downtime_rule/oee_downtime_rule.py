import frappe
from frappe.model.document import Document


class OEEDowntimeRule(Document):
    def validate(self):
        self.reason = (self.reason or "").strip()
        if not self.planned:
            self.max_planned_minutes = None
        elif self.max_planned_minutes is not None and self.max_planned_minutes < 0:
            frappe.throw("Max Planned Minutes cannot be negative")
