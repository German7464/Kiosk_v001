VERSION = 2
STEPS = {
    "check": {"page": "list", "check": "delivery", "target": "[data-training-result]"},
    "offline": {"page": "list", "check": "offline", "target": "[data-training-result]", "demo": True},
    "restore": {"page": "editor", "check": "restore", "target": "[data-restore-copy]"},
}
