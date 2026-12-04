// Colour the machine state in the list (Phase 4, erpsim_session). Desk-only; no API is called.
const ERPSIM_STATE_COLOURS = {
	RUNNING: "green", IDLE: "gray", DOWN: "red", REPAIRING: "orange", SETUP: "blue",
	STARVED: "yellow", BLOCKED: "purple", QUALITY_HOLD: "pink", OFFLINE: "darkgrey",
};
frappe.listview_settings["Simulation Machine Event"] = {
	add_fields: ["to_state", "from_state"],
	get_indicator(doc) {
		return [__(doc.to_state), ERPSIM_STATE_COLOURS[doc.to_state] || "gray", "to_state,=," + doc.to_state];
	},
};
