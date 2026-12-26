from .chapters import delivery, devices, display, materials, media, publish, service, welcome


CHAPTERS = {
    module.__name__.rsplit(".", 1)[1]: {"version": module.VERSION, "steps": module.STEPS}
    for module in (welcome, devices, publish, delivery, media, materials, display, service)
}


def step_version(chapter, step):
    module = CHAPTERS[chapter]
    return module["steps"][step].get("version", module["version"])


def position(chapter, step="", index=0):
    if chapter not in CHAPTERS:
        chapter = next(iter(CHAPTERS))
    steps = list(CHAPTERS[chapter]["steps"])
    if step not in steps:
        step = steps[min(max(index, 0), len(steps) - 1)]
    return chapter, step, steps.index(step)


def catalogue(t):
    return [{
        "id": chapter, "title": t("training." + chapter), "about": t("training." + chapter + ".about"),
        "version": data["version"],
        "steps": [dict(definition, id=name, version=step_version(chapter, name), label=t(f"training.{chapter}.{name}"))
                  for name, definition in data["steps"].items()],
    } for chapter, data in CHAPTERS.items()]
