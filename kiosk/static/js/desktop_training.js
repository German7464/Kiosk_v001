(() => {
    const { byId, make, text, show } = Desktop;
    if (text.trainingHold) {
        const guide = byId("guide");
        guide.disabled = true;
        guide.title = guide.ariaLabel = text.title + " · " + text.trainingHold;
        guide.append(make("small", text.trainingHold, "training-hold"));
        byId("tourOffer").hidden = true;
        window.DesktopTraining = { initialize() {}, stop() {}, refreshEditor() {}, dismissed: true };
        return;
    }
    const definitions = JSON.parse(byId("training-data").textContent).chapters;
    const steps = Object.fromEntries(["site", "pairing", "launcher", "playback", "support"]
        .map(chapter => [chapter, definitions[chapter]]));
    const pool = Object.entries(steps).flatMap(([chapter, ids]) => ids.map(step => ({ chapter, step })));
    const real = new Set(["style", "window", "role", "site_name", "login", "practice_password", "reveal",
        "local_display", "display_mode", "level", "join_display", "settings_panel", "status"]);
    const sample = text.north + "-Demo-1234";
    const site = { name: text.north, login: "admin", volume: 50 };
    let completed, skipped, current, dismissed, cursor;
    let active, release;
    const pending = [];
    let sending = false;
    let saveFailed = false;
    let leaving = false;
    let targetFailure = false;
    const status = make("p", "", "muted");
    status.setAttribute("role", "status");
    status.tabIndex = -1;
    const retry = make("button", text.lessonRetry, "primary");
    retry.type = "button";
    retry.dataset.command = "retry-save";
    retry.addEventListener("click", flush);

    function available() {
        const { configured, portableOnly } = Desktop.state;
        const role = Desktop.role;
        const local = ["combined", "server"].includes(role);
        const items = pool.filter(({ chapter, step }) => {
            if ((portableOnly || role === "portable") && ["startup", "settings_panel", "join_display"].includes(step)) return false;
            if ((portableOnly || role && !local) && (chapter === "site" || step === "publish")) return false;
            if (configured && role === "server" && (chapter === "playback" || step === "outage")) return false;
            return true;
        });
        return DesktopPresentation.lessonOrder(items, current);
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
        const { chapter, step } = cursor || target;
        const training = { chapter, step, done: [...completed], skipped: [...skipped], dismissed };
        const operation = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
        pending.push({ operation, training, event, target: { chapter: target.chapter, step: target.step } });
        if (!saveFailed) flush();
    }

    async function flush() {
        if (sending || !pending.length) return;
        sending = true;
        saveFailed = false;
        refreshSave();
        while (pending.length) {
            const ok = await Promise.resolve().then(() => axisAction("lesson", pending[0])).catch(() => false);
            if (!ok) {
                saveFailed = true;
                break;
            }
            pending.shift();
        }
        sending = false;
        if (saveFailed && current) {
            cleanup();
            catalogue();
        } else if (leaving && !saveFailed) stop();
        else refreshSave();
    }

    function refreshEditor() {
        byId("editorCourse").disabled = pending.length > 0 || Boolean(Desktop.state.trial);
    }

    function refreshSave() {
        const waiting = pending.length > 0;
        status.hidden = !waiting;
        status.textContent = saveFailed ? text.lessonSaveFailed : waiting ? text.lessonSaving : "";
        retry.hidden = !saveFailed;
        if (byId("lessons").hidden) {
            if (!current && !Desktop.state.form) byId("tourOffer").after(status, retry);
            return;
        }
        byId("leave").disabled = sending;
        for (const id of ["continue", "trainingStyle", "skipAll"]) byId(id).disabled = waiting;
        refreshEditor();
        show("chapters", !waiting);
        show("courseStats", !waiting);
        const finished = !waiting && !unfinished();
        show("courseResult", finished);
        show("realSetup", finished && !Desktop.state.configured);
        if (waiting) (saveFailed ? retry : status).focus();
        else byId(finished ? "leave" : "continue").focus();
    }

    function cleanup() {
        active?.abort();
        active = null;
        release?.();
        release = null;
        current = null;
    }

    function stop() {
        if (current) save("pause");
        cleanup();
        leaving = sending && !Desktop.state.form;
        if (leaving) return catalogue();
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

    function chapterTitle(chapter) {
        const portable = Desktop.state.portableOnly || Desktop.role === "portable";
        return chapter === "playback" && portable ? text.portablePlayback : text[chapter];
    }

    function catalogue() {
        if (current) save("contents");
        cleanup();
        Desktop.course(true);
        show("catalogue", true);
        byId("courseResult").before(status, retry);
        const sequence = available();
        const list = sequence.filter(item => !item.repeat);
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
            const review = sequence.some(item => item.chapter === chapter && item.repeat);
            const name = chapterTitle(chapter) + " · " + score + "/" + group.length +
                (review ? " + " + text.practiceRepeat : "");
            button(chapters, name, () => start(group[0]), chapter);
        }
        const { configured, role, registered } = Desktop.state;
        const canPublish = configured && (registered || ["combined", "server"].includes(role));
        show("editorCourse", canPublish);
        byId("courseResult").textContent = done.length === list.length ? text.completedCourse : text.savedPractice;
        const display = Desktop.state.portableOnly || ["display", "portable"].includes(Desktop.role);
        const after = display ? text.afterDisplay : text.after;
        byId("onDevice").textContent = targetFailure ? text.failed : next || configured ? text.beforeLogin : after;
        refreshSave();
    }

    function start(item) {
        if (!item || pending.length) return catalogue();
        targetFailure = false;
        Desktop.course(true);
        show("catalogue", false);
        const event = item === cursor ? "resume" : "start";
        cursor = item;
        save(event);
        draw(item);
    }

    function skipAll() {
        const target = current || unfinished() || pool[0];
        for (const item of available()) if (!completed.has(item.step)) skipped.add(item.step);
        save("all", target);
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
        save(result, target);
        cleanup();
        if (next) draw(next);
        else catalogue();
    }

    function page(item) {
        const { chapter, step } = item;
        const siteStep = steps.site.indexOf(step);
        const after = key => siteStep > steps.site.indexOf(key);
        const role = Desktop.role;
        const local = !role || ["combined", "server"].includes(role);
        const host = role === "server" && Desktop.state.configured ? "server" : local ? "combined" : role;
        if (step === "role" || step === "join_display") return { role: "" };
        if (chapter === "site" && step !== "device_requests") {
            return { role: after("local_display") ? "combined" : "server", fields: {
                siteName: step === "site_name" ? "" : site.name, username: site.login,
                password: after("practice_password") ? sample : "", mode: step === "display_mode" ? "kiosk" : "tv",
                volume: after("level") ? site.volume : 75, lan: after("network"), serverStartup: after("auto_start"),
            } };
        }
        if (chapter === "pairing") {
            const mobile = role === "portable" ? "portable" : "display";
            if (step === "verify" || step === "approval") {
                return { role: mobile, state: { pending: { name: text.north, verification: "7c2d9b164ae5d03c62fb2048",
                    remaining: 157, code: step === "verify" ? "K3D-WN7" : "Y5B-HX4" } } };
            }
            const servers = step === "search_site" ? [] : [
                { name: text.south, host: "192.0.2.20", port: 5443, lesson: "south" },
                { name: text.north, host: "192.0.2.10", port: 5443, lesson: "north" },
            ];
            return { role: mobile, state: { servers } };
        }
        const state = { name: site.name, diagnostics: [text.here + " · " + text.showing, text.sync + " · " + text.synced] };
        if (step === "play") state.playback = false;
        if (step === "outage") Object.assign(state, { synced: false, server: false, notice: text.offline_cached });
        if (step === "repair") Object.assign(state, { playback: false, server: false, synced: false });
        if (step === "publish") state.notice = text.recovered;
        return { page: "home", role: host, state, tab: step === "startup" ? "settings" : null };
    }

    function controls(item, signal, note, task) {
        let accepting = false;
        const listen = (node, kind, callback) => node.addEventListener(kind, callback, { signal });
        const feedback = value => {
            note.textContent = value;
            note.hidden = !value;
        };
        const accept = async (condition, hint = text.tryAgain) => {
            if (!condition) return feedback(hint);
            if (signal.aborted || accepting) return;
            accepting = true;
            if (TrainingSettings.isOpen) await TrainingSettings.whenClosed();
            if (!signal.aborted) advance(real.has(item.step) ? "done" : "demo");
        };
        const selector = {
            role: "#create", site_name: "#siteName", login: "#username", practice_password: "#password",
            reveal: "#showPassword", local_display: "#showHere", display_mode: "#mode", level: "#volume",
            network: "#lan", auto_start: "#serverStartup", finish_site: "#saveSite",
            device_requests: "[data-action=pending]", join_display: "#join", search_site: "#discover",
            find: "#servers", verify: "[data-action=cancel]", approval: "[data-action=confirm]",
            settings_panel: "[data-tab=settings]", startup: "#startup", play: "[data-action=open]",
            status: "[data-tab=diagnostics]", outage: "#metrics", repair: "#repairNow", publish: "[data-action=manage]",
        }[item.step];
        const node = selector && document.querySelector(selector);
        if (selector && (!node || !node.getClientRects().length)) return null;
        const comparison = item.step === "verify" || item.step === "approval";
        const anchor = comparison ? byId("verifyGroup") : item.step === "reveal" ? byId("passwordGroup")
            : node?.labels?.[0] || node || null;
        let targets = node ? [node] : [];
        switch (item.step) {
        case "window": {
            let initial = Desktop.state.maximized;
            listen(window, "axis-window-state", event => {
                if (typeof event.detail?.maximized !== "boolean") return;
                if (initial !== undefined && event.detail.maximized !== initial && !TrainingSettings.isOpen) accept(true);
                else initial = event.detail.maximized;
            });
            break;
        }
        case "style": break;
        case "site_name":
        case "login":
        case "practice_password": {
            const check = () => {
                if (item.step === "practice_password") return accept(node.value === sample);
                const value = node.value.trim();
                if (item.step === "site_name" && value) site.name = value;
                if (item.step === "login" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(value)) site.login = value;
                accept(!!value && value === (item.step === "site_name" ? site.name : site.login));
            };
            if (item.step === "practice_password") {
                button(task, text.insertSample, () => {
                    if (signal.aborted || !Desktop.practicing) return;
                    node.value = sample;
                    node.dispatchEvent(new Event("input", { bubbles: true }));
                    node.focus({ preventScroll: true });
                }, "sample");
            }
            const next = button(task, item.step === "login" ? text.continueLogin : text.check, check, "next");
            next.dataset.primary = "";
            listen(node, "input", () => feedback(""));
            window.addEventListener("keydown", event => {
                if (event.target === node && event.key === "Enter" && !event.isComposing && !event.repeat) {
                    event.preventDefault();
                    check();
                }
            }, { capture: true, signal });
            break;
        }
        case "reveal": {
            let revealed = false;
            listen(node, "change", () => {
                const input = byId("password");
                if (input.value !== sample) return accept(false);
                if (node.checked && input.type === "text") {
                    revealed = true;
                    feedback(text.mask);
                } else accept(revealed && !node.checked && input.type === "password");
            });
            break;
        }
        case "network":
        case "auto_start":
        case "local_display":
        case "startup":
            listen(node, "change", () => accept(node.checked));
            break;
        case "display_mode":
            listen(node, "change", () => accept(node.value === "tv"));
            break;
        case "level":
            listen(node, "change", () => {
                const value = node.valueAsNumber;
                if (value < 40 || value > 60 || !Number.isFinite(value)) return accept(false);
                site.volume = value;
                accept(true);
            });
            break;
        case "find":
            targets = [...node.querySelectorAll("[data-training-id]")];
            for (const choice of targets) listen(choice, "click", () => accept(choice.dataset.trainingId === "north", text.wrongSite));
            break;
        case "verify":
        case "approval":
            targets = [...anchor.querySelectorAll("[data-action=confirm],[data-action=cancel]")];
            for (const choice of targets) listen(choice, "click", () => {
                if (choice !== node) node.focus({ preventScroll: true });
                accept(choice === node, item.step === "verify" ? text.differentGroups : text.equalGroups);
            });
            break;
        case "outage":
            targets = [];
            button(task, text.showing, () => accept(true), "playing");
            button(task, text.closed, () => accept(false), "closed");
            break;
        case "finish_site":
            listen(node, "click", event => {
                event.preventDefault();
                accept(byId("local").checkValidity() && byId("lan").checked && byId("password").value === sample);
            });
            break;
        case "settings_panel":
        case "status":
            listen(node, "click", () => accept(node.getAttribute("aria-expanded") === "true"));
            break;
        default:
            listen(node, "click", event => {
                event.preventDefault();
                accept(true);
            });
        }
        return { anchor, targets };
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
        card.setAttribute("aria-label", text.title + " · " + chapterTitle(item.chapter));
        const header = make("header", "");
        const number = item.repeat ? text.practiceRepeat : text.step.replace("{n}", group.indexOf(item) + 1)
            .replace("{total}", group.filter(entry => !entry.repeat).length);
        header.append(make("span", text.practiceTag + " · " + number));
        button(header, text.stop, stop, "exit");
        const foot = make("footer", "");
        const menu = make("div", "");
        menu.dataset.extra = "";
        menu.hidden = true;
        const note = make("p", "");
        note.hidden = true;
        note.dataset.note = "";
        note.setAttribute("role", "status");
        const task = make("div", "", "exerciseChoices");
        Desktop.practice(page(item));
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
        const instruction = DesktopPresentation.hint(item.step) || text[item.step + "Training"] || text[item.step];
        const caption = make("p", instruction.replace("{sample}", sample));
        card.append(header, make("h2", chapterTitle(item.chapter)), caption, note, task, menu, foot);
        if (item.step === "finish_site") caption.after(make("p", Desktop.setupSummary(), "exerciseReview"));
        const recovery = () => {
            if (signal.aborted) return;
            caption.textContent = text.targetMissing;
            task.replaceChildren();
            task.hidden = false;
            button(task, text.tryStep, () => draw(item), "retry");
            try {
                release = TrainingSpotlight.show({ card, onLost: catalogue, onExit: stop });
            } catch {
                targetFailure = true;
                catalogue();
            }
        };
        const locate = attempts => {
            if (signal.aborted) return;
            const result = controls(item, signal, note, task);
            if (!result) {
                if (attempts === 0) return recovery();
                setTimeout(() => locate(attempts - 1), 100);
                return;
            }
            const { anchor, targets } = result;
            task.hidden = !task.childElementCount;
            if (item.step === "practice_password") step.gesture = "type";
            if (item.step === "approval" || item.step === "verify") step.help = text.registration;
            try {
                release = TrainingSpotlight.show({ targets, anchor, card, onLost: recovery, onExit: stop });
                TrainingHelp.watch({ anchor, targets, card, step, signal, log: () => save("hint") });
                if (["site_name", "login", "practice_password"].includes(item.step)) {
                    targets[0].focus({ preventScroll: true });
                    targets[0].select();
                }
            } catch { recovery(); }
        };
        locate(12);
    }

    byId("guide").addEventListener("click", () => {
        const next = DesktopPresentation.resumeGuide && unfinished();
        if (next) start(next);
        else catalogue();
    });
    byId("realSetup").addEventListener("click", stop);
    byId("leave").addEventListener("click", stop);
    byId("takeTour").addEventListener("click", () => start(unfinished() || available()[0]));
    byId("continue").addEventListener("click", () => start(unfinished()));
    byId("skipAll").addEventListener("click", skipAll);
    byId("noTour").addEventListener("click", () => { save("pause"); Desktop.course(false); });
    byId("trainingStyle").addEventListener("click", async () => {
        if ((await TrainingSettings.open()).changed) save("settings");
    });
    window.DesktopTraining = { initialize, stop, refreshEditor, get dismissed() { return dismissed; } };
})();
