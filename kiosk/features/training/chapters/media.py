VERSION = 1
STEPS = {
    "photo": {"page": "editor", "check": "photo", "target": "[data-stage-add]"},
    "crop": {"page": "editor", "check": "crop", "target": "[data-edit-crop]"},
    "apply": {"page": "editor", "check": "apply", "target": "[data-crop-stage]"},
    "story": {"page": "editor", "check": "story", "target": "input[name=mode][value=story]"},
    "timeline": {"page": "editor", "check": "read", "target": "[data-timeline]"},
    "sound": {"page": "editor", "check": "read", "target": "[data-select-audio]"},
    "preview": {"page": "editor", "check": "preview", "target": "[data-editor-preview]"},
    "tv": {"page": "editor", "check": "tv", "target": "[data-preview-screen=tv]"},
    "close": {"page": "editor", "check": "close", "target": "[data-admin-preview-modal] form button"},
}
