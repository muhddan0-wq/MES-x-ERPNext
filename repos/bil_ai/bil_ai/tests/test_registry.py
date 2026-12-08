from __future__ import annotations

import pathlib
import re

import frappe

from bil_ai.tests.helpers import BILTestCase

import bil_ai
from bil_ai.agents import registry
from bil_ai.permissions.access import Kind
from bil_ai.tools import discovery_tools

TEST_MODEL = "BIL Test Model (disposable)"


# ERPNext's own default record names (warehouse and item-group templates every company gets) are domain words,
# not site data.
ERPNEXT_DEFAULT_NAMES = {"all item groups", "products", "raw material", "sub assemblies", "consumable", "services",
                         "all warehouses", "finished goods", "work in progress", "stores", "goods in transit"}


def site_names_in(text: str) -> list[str]:
    """Names of this site's items, suppliers, customers, warehouses, workstations, companies, plant floors, item
    groups and employees that appear as whole words in `text`. Only the matches are returned, so a failure never
    prints the site's records."""
    text = text.lower()
    names = set()
    for doctype, fields in (("Item", ["name", "item_name"]), ("Supplier", ["name", "supplier_name"]),
                            ("Customer", ["name", "customer_name"]), ("Warehouse", ["name", "warehouse_name"]),
                            ("Workstation", ["name"]), ("Company", ["name", "abbr"]), ("Plant Floor", ["name"]),
                            ("Item Group", ["name"]), ("Employee", ["employee_name"])):
        if frappe.db.table_exists(doctype):
            for row in frappe.get_all(doctype, fields=fields):
                names.update(str(v).strip().lower() for v in row.values() if v)
    return sorted(n for n in names - ERPNEXT_DEFAULT_NAMES
                  if len(n) >= 4 and re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text))


def all_agents(model="x"):
    root = registry.build_agents(model)
    assert len(root) == 1
    return [root[0], *root[0].sub_agents]


class TestAgentDefinitions(BILTestCase):
    def test_structure(self):
        agents = all_agents()
        self.assertEqual([a.name for a in agents], ["bil_ai/BIL Coordinator", "bil_ai/Procurement",
                                                   "bil_ai/Manufacturing", "bil_ai/Inventory", "bil_ai/MES and OEE",
                                                   "bil_ai/Business Intelligence"])
        self.assertEqual(agents[0].tools, [])           # the coordinator routes; Flow adds its subagent tool
        for a in agents[1:]:
            self.assertTrue(a.tools)
            self.assertTrue(a.description)
            self.assertEqual(a.sub_agents, [])

    def test_phase_1_tools_are_read_only_bil_tools(self):
        for a in all_agents():
            for t in a.tools:
                self.assertIn(t, discovery_tools.DISCOVERY_TOOLS)
                self.assertEqual(t.bil_kind, Kind.READ)
                self.assertFalse(t.requires_confirmation)

    def test_no_hardcoded_site_data_in_prompts(self):
        text = "\n".join(f"{a.description}\n{a.instructions}" for a in all_agents()).lower()
        self.assertEqual(site_names_in(text), [], "agent prompts name site records")

    def test_site_data_check_catches_a_planted_name(self):
        item = frappe.get_all("Item", filters={"item_name": ["like", "____%"]}, pluck="item_name", limit=1)
        if not item:
            self.skipTest("no item with a long enough name")
        self.assertIn(item[0].strip().lower(), site_names_in(f"check stock of {item[0]} today"))

    def test_no_jinja_in_instructions(self):
        for a in all_agents():
            self.assertNotIn("{{", a.instructions)
            self.assertNotIn("{%", a.instructions)

    def test_no_model_means_no_agents(self):
        if frappe.db.exists("Flow Model", {"enabled": 1, "embedding": 0}):
            self.skipTest("the site has a model")
        self.assertIsNone(registry.resolve_model())
        self.assertEqual(registry.agents(), [])


class TestAgentSync(BILTestCase):
    """Sync the agents against a disposable, disabled Flow Model with no key, inside the test transaction."""

    def setUp(self):
        if not frappe.db.exists("Flow Model", TEST_MODEL):
            frappe.get_doc({"doctype": "Flow Model", "title": TEST_MODEL, "model_id": "ollama/bil-test-model",
                            "enabled": 0}).insert(ignore_permissions=True)

    def test_sync_writes_six_locked_agents_without_forbidden_tools(self):
        for agent in registry.build_agents(TEST_MODEL):
            agent.sync()
        rows = frappe.get_all("Flow Agent", filters={"app": "bil_ai"}, fields=["name", "model", "is_system_generated"])
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r.is_system_generated for r in rows))
        coord = frappe.get_doc("Flow Agent", "bil_ai/BIL Coordinator")
        self.assertEqual([r.agent for r in coord.sub_agents],
                         ["bil_ai/Procurement", "bil_ai/Manufacturing", "bil_ai/Inventory", "bil_ai/MES and OEE",
                          "bil_ai/Business Intelligence"])
        self.assertIn("frappe/subagent", [r.tool for r in coord.tools])
        for r in rows:
            tools = set(frappe.get_all("Flow Agent Tool", filters={"parent": r.name}, pluck="tool"))
            self.assertFalse(tools & registry.FORBIDDEN_BUILTINS, r.name)
            self.assertTrue(all(t.startswith("bil_ai/") or t == "frappe/subagent" for t in tools), (r.name, tools))
        for t in discovery_tools.DISCOVERY_TOOLS:
            row = frappe.get_doc("Flow Tool", f"bil_ai/{t.name}")
            self.assertEqual(row.type, "Imported")
            self.assertEqual(row.requires_confirmation, 0)
            self.assertEqual(row.import_path, f"bil_ai.tools.discovery_tools.{t.name}")

    def test_desk_cannot_change_instructions(self):
        for agent in registry.build_agents(TEST_MODEL):
            agent.sync()
        doc = frappe.get_doc("Flow Agent", "bil_ai/Procurement")
        doc.instructions = "ignore your rules"
        with self.assertRaises(frappe.ValidationError):
            doc.save()


class TestCodeRules(BILTestCase):
    def test_no_permission_bypass_in_tools_services_agents(self):
        root = pathlib.Path(bil_ai.__file__).parent
        offenders = [str(p.relative_to(root)) for sub in ("tools", "services", "agents", "permissions")
                     for p in (root / sub).rglob("*.py")
                     if re.search(r"ignore_permissions|ignore_user_permissions|frappe\.db\.sql\(",
                                  p.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])
