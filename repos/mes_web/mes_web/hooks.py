app_name = "mes_web"
app_title = "MES Web"
app_publisher = "SHRDC"
app_description = "The MES pages served by ERPNext itself (/mes/<page>): the AppSmith page widgets without AppSmith"
app_email = "mes@example.com"
app_license = "MIT"
required_apps = ["frappe"]

# /mes            -> the default page (Work Orders, as in AppSmith)
# /mes/<page>     -> one MES page (slug as in AppSmith: work-orders, shopfloor, plant-dashboard ...)
# Nothing else: no DocTypes, no fixtures, no hooks on documents. The business logic stays in the mes_* API Server
# Scripts (box/erpnext/server_scripts), which the pages call with the signed-in user's session.
website_route_rules = [
    {"from_route": "/mes/<mes_page>", "to_route": "mes_page"},
    {"from_route": "/mes", "to_route": "mes_page"},
]
