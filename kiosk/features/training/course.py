from .chapters import delivery, devices, display, materials, media, publish, service, welcome


CHAPTERS = {
    module.__name__.rsplit(".", 1)[1]: {"version": module.VERSION, "steps": module.STEPS}
    for module in (welcome, devices, publish, delivery, media, materials, display, service)
}
PASSED = {"done", "read", "demonstrated"}


def course_result(outcomes, has_screens):
    unavailable = []
    available = []
    for chapter, module in CHAPTERS.items():
        for step, definition in module["steps"].items():
            key = chapter + "." + step
            result = outcomes.get(key)
            if not has_screens and definition["check"] == "delivery" and result not in PASSED:
                unavailable.append(key)
            else:
                available.append(result)
    passed = sum(result in PASSED for result in available)
    skipped = available.count("skipped")
    status = "interrupted" if passed < len(available) else "unavailable" if unavailable else "done"
    return {
        "status": status, "unavailable": unavailable, "available": len(available), "passed": passed,
        "skipped": skipped, "missed": len(available) - passed - skipped,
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


def catalogue(t, unavailable=()):
    chapters = []
    for chapter, data in CHAPTERS.items():
        steps = []
        total = 0
        for name, definition in data["steps"].items():
            available = f"{chapter}.{name}" not in unavailable
            if available:
                total += 1
            steps.append(dict(definition, id=name, version=step_version(chapter, name),
                              label=t(f"training.{chapter}.{name}"), number=total if available else None))
        chapters.append({
            "id": chapter, "title": t("training." + chapter), "about": t("training." + chapter + ".about"),
            "version": data["version"], "total": total, "steps": steps,
        })
    return chapters
