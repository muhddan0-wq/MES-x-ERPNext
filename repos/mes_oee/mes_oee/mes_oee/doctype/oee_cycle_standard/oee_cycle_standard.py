import frappe
from frappe.model.document import Document
from frappe.utils import getdate


class OEECycleStandard(Document):
    def validate(self):
        if not self.ideal_cycle_time_s or self.ideal_cycle_time_s <= 0:
            frappe.throw("Ideal Cycle Time must be greater than zero")
        if self.effective_to and getdate(self.effective_to) < getdate(self.effective_from):
            frappe.throw("Effective To is before Effective From")
