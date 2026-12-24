VERSION = 1
STEPS = {
    "create": {"page": "list", "check": "open", "target": "[data-training-create]"},
    "text": {"page": "editor", "check": "text", "target": "textarea[name=short_description]"},
    "photo": {"page": "editor", "check": "photo", "target": "[data-stage-add]"},
    "save": {"page": "editor", "check": "save", "target": "[data-editor-save]"},
    "preview": {"page": "editor", "check": "preview", "target": "[data-editor-preview]"},
    "close": {"page": "editor", "check": "close", "target": "[data-admin-preview-modal] form button"},
    "targets": {"page": "editor", "check": "targets", "target": "[data-screen-list]"},
    "send": {"page": "editor", "check": "publish", "target": "[data-publish-button]"},
    "delivery": {"page": "list", "check": "delivery", "target": "[data-training-result]"},
}
