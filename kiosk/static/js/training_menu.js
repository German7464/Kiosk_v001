(() => {
    const data = JSON.parse(document.getElementById("training-data").textContent);
    const labels = data.labels;
    const menu = document.querySelector(".training-menu");
    const list = menu.querySelector(".training-chapters");
    const complete = value => ["done", "read", "demonstrated"].includes(value);
    const result = data.result;
    const unavailable = new Set(result.unavailable);
    const resultsFor = (chapter, source) => chapter.steps.map(step => {
        const key = chapter.id + "." + step.id;
        return step.number === null ? "requiresScreens" : source[key];
    });
    const menuButton = key => menu.querySelector("[data-training-" + key + "]");
    const last = data.chapters.flatMap(chapter => resultsFor(chapter, data.current));
    const report = menuButton("result-list");
    const build = (tag, text) => {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    };
    function summarize() {
        const end = menu.querySelector(".training-finish");
        end.hidden = false;
        menuButton("start").hidden = true;
        end.querySelector("h2").textContent = result.status === "done" ? labels.finished :
            result.status === "unavailable" ? labels.availableFinished : labels.partial;
        const count = key => last.filter(value => value === key).length;
        const chapters = data.chapters.filter(chapter => resultsFor(chapter, data.current).every(complete));
        const totals = [
            unavailable.size ? [labels.availableSteps, result.passed + " / " + result.available] :
                [labels.completed, chapters.length + " / " + data.chapters.length],
            [labels.checked, count("done")], [labels.read, count("read")],
            [labels.demonstrated, count("demonstrated")], [labels.skipped, result.skipped],
            [labels.missed, result.missed],
        ];
        if (unavailable.size) totals.push([labels.requiresScreens, unavailable.size]);
        for (const [label, amount] of totals) {
            const item = document.createElement("div");
            item.append(build("dt", label), build("dd", amount));
            end.querySelector("dl").append(item);
        }
        menuButton("finish").onclick = () => location.assign(data.exit);
        menuButton("replay").onclick = () => {
            list.scrollIntoView({ block: "start" });
            list.querySelector("button")?.focus({ preventScroll: true });
        };
        menuButton("details").onclick = () => {
            report.hidden = !report.hidden;
            menuButton("details").setAttribute("aria-expanded", String(!report.hidden));
            if (!report.hidden) report.scrollIntoView({ block: "nearest" });
        };
    }
    if (data.finished) summarize();
    let completed = 0;
    let total = 0;
    for (const [i, chapter] of data.chapters.entries()) {
        const all = resultsFor(chapter, data.marks);
        const results = all.filter(value => value !== "requiresScreens");
        const limited = chapter.total !== all.length;
        const count = results.filter(complete).length;
        completed += count;
        total += results.length;
        const status = count === results.length ? (results.includes("done") ? "done" : "demonstrated") :
            results.includes("failed") ? "failedStep" :
            ["pending", "unavailable", "interrupted", "skipped"].find(key => results.includes(key)) || (count ? "progress" : "new");
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.chapter = chapter.id;
        button.dataset.trainingAction = "chapter";
        const number = document.createElement("span");
        number.textContent = String(i + 1).padStart(2, "0");
        const title = document.createElement("strong");
        title.textContent = chapter.title;
        const description = document.createElement("span");
        description.textContent = chapter.about;
        const detail = document.createElement("small");
        const progress = limited && count === results.length ? labels.availableFinished : labels[status];
        detail.textContent = labels.steps + " " + count + " / " + chapter.total + " · " + progress;
        if (limited) detail.textContent += " · " + labels.requiresScreens;
        button.append(number, title, description, detail);
        list.append(button);
        const details = document.createElement("details");
        details.append(build("summary", chapter.title));
        const values = resultsFor(chapter, data.current);
        chapter.steps.forEach((step, index) => {
            const value = values[index] || "new";
            const label = value === "requiresScreens" ? labels.status : step.label.replace(/\{[^}]+\}/g, "…");
            const row = build("p", step.number === null ? label : step.number + ". " + label);
            row.append(build("strong", labels[value === "failed" ? "failedStep" : value]));
            details.append(row);
        });
        report.append(details);
    }
    if (!data.finished && data.resume && result.passed < result.available) {
        menuButton("summary").textContent += " " + labels.remaining + " " + (result.available - result.passed) + ".";
    }
    if (data.finished || !data.resume && completed === total) menu.querySelector("[data-training-action=resume]")?.remove();
    if (data.finished) menuButton("summary").hidden = true;
    if (data.resume) menu.querySelector("#course-contents").textContent += " · " + labels.previousRun;
    menu.addEventListener("click", async event => {
        const button = event.target.closest("[data-training-action]");
        if (!button || menu.hasAttribute("aria-busy")) return;
        menu.setAttribute("aria-busy", "true");
        try {
            const action = button.dataset.trainingAction === "restart" ? "start" : button.dataset.trainingAction;
            const body = new URLSearchParams({ action, chapter: button.dataset.chapter || "welcome" });
            if (action !== "start") body.set("run", data.resume);
            const response = await fetch(data.contents, {
                method: "POST", headers: { "X-CSRF-Token": document.querySelector('meta[name=csrf-token]').content },
                body,
                signal: AbortSignal.timeout(12000),
            });
            if (!response.ok) throw new Error();
            const result = await response.json();
            location.assign(result.url);
        } catch {
            menu.removeAttribute("aria-busy");
            menu.querySelector("[data-training-error]").hidden = false;
        }
    });
})();
