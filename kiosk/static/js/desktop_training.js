(() => {
    const { byId, make, text, show } = Desktop;
    const steps = {
        launcher: ["style", "window"],
        site: ["role", "site_name", "network", "display_mode"],
        pairing: ["find", "verify"],
        playback: ["startup", "play"],
        support: ["status", "outage", "repair", "publish"],
    };
    const pool = Object.entries(steps).flatMap(([chapter, ids]) => ids.map(step => ({ chapter, step })));
    const real = new Set(steps.launcher);
    const practice = byId("practice");
    let completed, skipped, current, dismissed, cursor;
    let active, release;
    let pending = Promise.resolve();
    let failure = false;

    function available() {
        const { role, configured, portableOnly } = Desktop.state;
        return pool.filter(({ chapter, step }) => {
            if (portableOnly && ["site", "startup"].includes(step)) return false;
            if (portableOnly && chapter === "site") return false;
            if (!configured) return true;
            if (role === "server" && chapter === "playback") return false;
            if (["display", "portable"].includes(role) && (chapter === "site" || step === "publish")) return false;
            return role !== "portable" || step !== "startup";
        });
    }

    function initialize(value) {
        const ids = new Set(pool.map(item => item.step));
        completed = new Set((value?.done || []).filter(key => ids.has(key)));
        skipped = new Set((value?.skipped || []).filter(key => ids.has(key) && !completed.has(key)));
        cursor = pool.find(item => item.step === value?.step);
        dismissed = Boolean(value?.dismissed);
    }

    function save(event, target = current || cursor || pool[0]) {
        dismissed = true;
        const training = { ...(cursor || target), done: [...completed], skipped: [...skipped], dismissed };
        pending = pending.then(() => axisAction("lesson", { training, event, target })).then(ok => {
            failure = !ok;
        });
    }

    function cleanup() {
        active?.abort();
        active = null;
        release?.();
        release = null;
        current = null;
        practice.replaceChildren();
    }

    function stop() {
        if (current) save("pause");
        cleanup();
        Desktop.course(false);
        byId("guide").focus();
    }

    function unfinished() {
        const list = available();
        const open = item => !completed.has(item.step) && !skipped.has(item.step);
        return (list.includes(cursor) && open(cursor) && cursor) || list.find(open);
    }

    function button(container, label, action, command) {
        const node = make("button", label);
        node.type = "button";
        if (command) node.dataset.command = command;
        node.addEventListener("click", action);
        container.append(node);
        return node;
    }

    function catalogue() {
        if (current) save("pause");
        cleanup();
        Desktop.course(true);
        show("catalogue", true);
        show("practice", false);
        const list = available();
        const next = unfinished();
        const done = list.filter(item => completed.has(item.step));
        const count = done.filter(item => real.has(item.step)).length;
        const stats = [text.checked + " · " + count, text.demonstrated + " · " + (done.length - count),
            text.skipped + " · " + list.filter(item => skipped.has(item.step)).length];
        byId("courseStats").textContent = stats.join("   /   ");
        show("continue", Boolean(next));
        show("skipAll", Boolean(next));
        byId("continue").textContent = done.length || skipped.size ? text.resume : text.learn;
        const chapters = byId("chapters");
        chapters.replaceChildren();
        for (const chapter of Object.keys(steps)) {
            const group = list.filter(item => item.chapter === chapter);
            if (!group.length) continue;
            const score = group.filter(item => completed.has(item.step)).length;
            const name = text[chapter] + " · " + score + "/" + group.length;
            button(chapters, name, () => start(group[0]), chapter);
        }
        const { configured, role, registered } = Desktop.state;
        show("editorCourse", configured && (registered || ["combined", "server"].includes(role)));
        byId("onDevice").textContent = failure ? text.failed : next || configured ? text.beforeLogin : text.after;
        byId(next ? "continue" : "leave").focus();
    }

    function start(item) {
        if (!item) return catalogue();
        Desktop.course(true);
        show("catalogue", false);
        show("practice", true);
        const event = item === cursor ? "resume" : "start";
        cursor = item;
        save(event);
        draw(item);
    }

    function skipAll() {
        const target = current || unfinished() || pool[0];
        for (const item of available()) if (!completed.has(item.step)) skipped.add(item.step);
        save("skip", target);
        cleanup();
        stop();
    }

    function advance(result) {
        const list = available();
        const target = current;
        const index = list.indexOf(target);
        if (!target || index < 0 || !active) return;
        let next = list[index + 1];
        if (result === "section") {
            for (const item of list.filter(item => item.chapter === target.chapter)) {
                if (!completed.has(item.step)) skipped.add(item.step);
            }
            next = list.slice(index + 1).find(item => item.chapter !== target.chapter);
        } else if (result === "skip") {
            if (!completed.has(target.step)) skipped.add(target.step);
        } else if (result === "back") {
            next = list[index - 1];
        } else {
            completed.add(target.step);
            skipped.delete(target.step);
        }
        cursor = next || target;
        save({ section: "skip", back: "resume" }[result] || result, target);
        cleanup();
        if (next) draw(next);
        else catalogue();
    }

    function controls(item, signal, note) {
        const area = make("div", "", "stack");
        const row = make("div", "", "row");
        area.append(row);
        const wrong = () => {
            note.textContent = text.tryAgain;
            note.hidden = false;
        };
        const accept = async condition => {
            if (!condition) return wrong();
            if (TrainingSettings.isOpen) await TrainingSettings.whenClosed();
            if (!signal.aborted) advance("demo");
        };
        const choice = (label, correct, code) => button(row, label, () => accept(correct), code);
        const check = (label, id) => {
            const holder = make("label", "", "toggle");
            const box = document.createElement("input");
            box.type = "checkbox";
            box.id = id;
            box.addEventListener("change", () => accept(box.checked), { signal });
            holder.append(box, label);
            row.append(holder);
        };
        if (item.step === "window") {
            let initial = Desktop.state.maximized;
            window.addEventListener("axis-window-state", event => {
                if (typeof event.detail?.maximized !== "boolean") return;
                if (initial !== undefined && event.detail.maximized !== initial && !TrainingSettings.isOpen) advance("done");
                else initial = event.detail.maximized;
            }, { signal });
        }
        if (real.has(item.step)) return null;
        practice.append(make("h2", text.demo, "demo"), area);
        switch (item.step) {
        case "role":
            choice(text.create, true, "create");
            choice(text.join, false, "join");
            break;
        case "site_name": {
            const name = document.createElement("input");
            name.type = "text";
            name.setAttribute("aria-label", text.name);
            name.maxLength = 80;
            name.placeholder = text.name;
            name.autocomplete = "off";
            row.append(name);
            button(row, text.apply, () => accept(Boolean(name.value.trim())), "apply");
            break;
        }
        case "network":
            check(text.network, "practiceNetwork");
            break;
        case "startup":
            check(text.autostart, "practiceStartup");
            break;
        case "display_mode":
            choice(text.kiosk, false, "kiosk");
            choice(text.tv, true, "tv");
            break;
        case "find":
            button(row, text.search, event => {
                event.currentTarget.disabled = true;
                choice(text.south, false, "south");
                choice(text.north, true, "north");
            }, "search");
            break;
        case "verify":
            area.prepend(make("p", text.connection + " · AXIS 2048"), make("p", text.here + " · AXIS 2084"));
            choice(text.confirm, false, "match");
            choice(text.wrong, true, "reject");
            area.append(make("p", text.registration, "muted"));
            break;
        case "play": {
            const slider = document.createElement("input");
            slider.type = "range";
            slider.value = 75;
            slider.step = 5;
            slider.setAttribute("aria-label", text.volume);
            const value = make("output", "75%");
            slider.addEventListener("input", () => { value.value = slider.value + "%"; }, { signal });
            slider.addEventListener("change", () => accept(slider.valueAsNumber === 50), { signal });
            button(row, text.open, event => {
                event.currentTarget.disabled = true;
                row.append(text.volume, slider, value);
                slider.focus();
            }, "open");
            break;
        }
        case "status":
            choice(text.foyer + " · " + text.synced, false, "foyer");
            choice(text.gallery + " · " + text.waiting, true, "gallery");
            break;
        case "outage":
            choice(text.offlineSend, false, "publish");
            choice(text.offlineKeep, true, "keep");
            break;
        case "repair":
            area.prepend(make("p", text.closed));
            button(row, text.repair, event => {
                event.currentTarget.disabled = true;
                area.firstElementChild.textContent = text.showing;
                choice(text.unavailable, false, "unavailable");
                choice(text.recovered, true, "recovered");
            }, "repair");
            break;
        case "publish":
            button(row, text.posts, event => {
                event.currentTarget.disabled = true;
                choice(text.first, true, "first");
                choice(text.pages_update, false, "updates");
            }, "posts");
            choice(text.attach, false, "attach");
            break;
        }
        return area;
    }

    function draw(item) {
        cleanup();
        current = item;
        active = new AbortController();
        const { signal } = active;
        const group = available().filter(target => target.chapter === item.chapter);
        const card = make("section", "", "training-card");
        card.dataset.lesson = item.chapter;
        card.dataset.step = item.step;
        card.setAttribute("aria-label", text.title + " · " + text[item.chapter]);
        const header = make("header", "");
        const number = text.step.replace("{n}", group.indexOf(item) + 1).replace("{total}", group.length);
        header.append(make("span", text.title + " · " + number));
        button(header, text.stop, stop, "exit");
        const foot = make("footer", "");
        const menu = make("div", "");
        menu.dataset.extra = "";
        menu.hidden = true;
        const note = make("p", "");
        note.hidden = true;
        note.dataset.note = "";
        note.setAttribute("role", "status");
        const anchor = controls(item, signal, note);
        const targets = anchor ? [anchor] : [];
        const custom = item.step === "style";
        const step = { check: custom ? "customize" : item.step };
        button(foot, text.back, () => advance("back"), "back").disabled = available()[0] === item;
        const more = button(foot, text.more, () => {
            menu.hidden = !menu.hidden;
            more.setAttribute("aria-expanded", String(!menu.hidden));
            if (custom) card.dataset.settingsPrompt = menu.hidden ? "more" : "settings";
        }, "more");
        more.setAttribute("aria-expanded", "false");
        if (custom) card.dataset.settingsPrompt = "more";
        button(menu, TrainingSettings.labels.title, async () => {
            const result = await TrainingSettings.open();
            if (signal.aborted) return;
            menu.hidden = true;
            more.setAttribute("aria-expanded", "false");
            more.focus();
            if (result.changed) save("settings");
            if (custom && result.changed) advance("done");
            else if (custom) card.dataset.settingsPrompt = "more";
        }, "settings");
        button(menu, text.contents, catalogue, "contents");
        button(menu, text.section, () => advance("section"), "section");
        button(menu, text.all, skipAll, "all");
        button(foot, text.skip, () => advance("skip"), "skip");
        const root = document.documentElement;
        const hint = getComputedStyle(root).getPropertyValue("--axis-hint-" + root.lang + "-" + item.step).trim();
        const instruction = hint.slice(1, -1) || text[item.step + "Training"] || text[item.step];
        card.append(header, make("h2", text[item.chapter]), make("p", instruction), note, menu, foot);
        const lost = () => { failure = true; catalogue(); };
        try {
            release = TrainingSpotlight.show({ targets, anchor, card, onLost: lost, onExit: stop });
            TrainingHelp.watch({ anchor, targets, card, step, signal, log: () => save("hint") });
        } catch { lost(); }
    }

    byId("guide").addEventListener("click", catalogue);
    byId("leave").addEventListener("click", stop);
    byId("takeTour").addEventListener("click", () => start(unfinished() || available()[0]));
    byId("continue").addEventListener("click", () => start(unfinished()));
    byId("skipAll").addEventListener("click", skipAll);
    byId("noTour").addEventListener("click", () => { save("pause"); Desktop.course(false); });
    byId("trainingStyle").addEventListener("click", async () => {
        if ((await TrainingSettings.open()).changed) save("settings");
    });
    window.DesktopTraining = { initialize, stop, get dismissed() { return dismissed; } };
})();
