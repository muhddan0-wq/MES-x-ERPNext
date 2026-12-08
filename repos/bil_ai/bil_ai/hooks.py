app_name = "bil_ai"
app_title = "BIL AI"
app_publisher = "SHRDC"
app_description = "BIL AI (Business Intelligence Labourer): ERPNext operations agents on Frappe Flow"
app_email = "mes@example.com"
app_license = "MIT"
required_apps = ["erpnext"]

# Roles and the restricted trigger user (bil_ai/install.py). Both are idempotent.
after_install = "bil_ai.install.after_install"
after_migrate = "bil_ai.install.after_migrate"

# Frappe Flow reads these after migrate and app install (frappe.flow.lib.agent.sync_agents / sync_tools).
# The agents are the BIL Coordinator and its five specialists (bil_ai/agents/registry.py). They are synced only
# when the site has a Flow Model; without one the function returns no agents and logs why. After adding a model,
# run `bench --site <site> execute bil_ai.setup.sync` (or `bench migrate`).
flow_agents = ["bil_ai.agents.registry.agents"]
# The READ discovery tools are also offered to agents built in the desk.
flow_tools = [
    "bil_ai.tools.discovery_tools.list_companies",
    "bil_ai.tools.discovery_tools.list_warehouses",
    "bil_ai.tools.discovery_tools.list_workstations",
    "bil_ai.tools.discovery_tools.search_items",
    "bil_ai.tools.discovery_tools.search_suppliers",
]
