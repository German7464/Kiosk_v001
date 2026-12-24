VERSION = 1
STEPS = {
    "edit": {"page": "list", "check": "edit", "target": "[data-training-edit]"},
    "search": {"page": "edit", "check": "search", "target": "[data-tag-search]"},
    "order": {"page": "edit", "check": "read", "target": "input[name=sort_order]"},
    "hide": {"page": "list", "check": "hide", "target": "[data-training-toggle]"},
    "show": {"page": "list", "check": "show", "target": "[data-training-toggle]"},
    "delete": {"page": "list", "check": "delete", "target": "[data-training-delete]"},
}
