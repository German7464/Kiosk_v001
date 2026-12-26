VERSION = 2
STEPS = {
    "edit": {"page": "list", "check": "edit", "target": "[data-training-edit]", "version": 1},
    "change": {"page": "edit", "check": "change", "target": "textarea[name=short_description]"},
    "search": {"page": "edit", "check": "search", "target": "[data-tag-search]"},
    "assign": {"page": "edit", "check": "assign", "target": "[data-tag-name=expo] input"},
    "order": {"page": "edit", "check": "order", "target": "input[name=sort_order]", "gesture": "type"},
    "revise": {"page": "edit", "check": "revise", "target": "[data-publish-button]"},
    "verify": {"page": "list", "check": "verify", "target": "[data-training-order]"},
    "hide": {"page": "list", "check": "hide", "target": "[data-training-toggle]", "version": 1},
    "show": {"page": "list", "check": "show", "target": "[data-training-toggle]", "version": 1},
    "delete": {"page": "list", "check": "delete", "target": "[data-training-delete]", "version": 1},
}
