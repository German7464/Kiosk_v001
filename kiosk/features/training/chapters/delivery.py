VERSION = 1
STEPS = {
    "check": {"page": "list", "check": "delivery", "target": "[data-training-result]"},
    "offline": {"page": "list", "check": "read", "target": None},
    "restore": {"page": "list", "check": "read", "target": "[data-training-create]"},
}
