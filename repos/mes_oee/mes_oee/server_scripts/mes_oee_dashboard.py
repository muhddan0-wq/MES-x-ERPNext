# managed by mes_oee: `bench migrate` rewrites this script while this first line is unchanged.
# Delete this line to keep local edits.
#
# API Server Script `mes_oee_dashboard`: the bridge from the AppSmith MES widgets, which may only
# call /api/method/mes_[a-z_]+, to the whitelisted mes_oee.api.get_oee. frappe.call runs the
# method with the caller's permissions. Body: {days} or {from_date, to_date}, optional workstations.
args = frappe.form_dict
frappe.response["message"] = frappe.call(
    "mes_oee.api.get_oee",
    from_date=args.get("from_date"),
    to_date=args.get("to_date"),
    days=args.get("days"),
    workstations=args.get("workstations"),
)
