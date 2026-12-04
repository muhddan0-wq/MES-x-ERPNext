// Colour the workflow step in the list (Phase 5, erpsim_session). Desk-only; no API is called.
const ERPSIM_STEP_COLOURS = {
	load: "gray", check_materials: "blue", transfer_materials: "purple", start_operation: "green",
	produce: "green", complete_operation: "darkgrey", manufacture: "orange", complete_work_order: "darkgrey",
	job_paused: "red", job_resumed: "yellow",
};
frappe.listview_settings["Simulation Workflow Event"] = {
	add_fields: ["step", "work_order"],
	get_indicator(doc) {
		return [__(doc.step), ERPSIM_STEP_COLOURS[doc.step] || "gray", "step,=," + doc.step];
	},
};
