(() => {
    const data = JSON.parse(document.getElementById("training-data").textContent);
    const labels = data.labels;
    const menu = document.querySelector(".training-menu");
    const list = menu.querySelector(".training-chapters");
    let completed = 0;
    let total = 0;
    for (const [i, chapter] of data.chapters.entries()) {
        const results = chapter.steps.map(step => data.marks[chapter.id + "." + step.id]);
        const count = results.filter(value => value === "done" || value === "read").length;
        completed += count;
        total += results.length;
        const status = count === results.length ? (results.includes("done") ? "done" : "read") :
            ["interrupted", "pending", "unavailable", "skipped"].find(key => results.includes(key)) || (count ? "interrupted" : "new");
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
        detail.textContent = labels.steps + " " + count + " / " + results.length + " · " + labels[status];
        button.append(number, title, description, detail);
        list.append(button);
    }
    if (data.resume) {
        menu.querySelector("[data-training-summary]").textContent += " " + labels.remaining + " " + (total - completed) + ".";
    }
    menu.addEventListener("click", async event => {
        const button = event.target.closest("[data-training-action]");
        if (!button || menu.hasAttribute("aria-busy")) return;
        menu.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(data.contents, {
                method: "POST", headers: { "X-CSRF-Token": document.querySelector('meta[name=csrf-token]').content },
                body: new URLSearchParams({ action: button.dataset.trainingAction, chapter: button.dataset.chapter || "welcome" }),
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
