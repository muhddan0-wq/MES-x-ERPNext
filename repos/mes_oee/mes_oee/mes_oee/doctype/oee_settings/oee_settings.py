import frappe
from frappe.model.document import Document


class OEESettings(Document):
    def validate(self):
        if bool(self.default_shift_start) != bool(self.default_shift_end):
            frappe.throw("Set both Default Shift Start and Default Shift End, or neither")
        for f in ("target_oee", "target_availability", "target_performance", "target_quality"):
            if self.get(f) is not None and not 0 <= float(self.get(f)) <= 100:
                frappe.throw(f"{self.meta.get_label(f)} must be between 0 and 100")
