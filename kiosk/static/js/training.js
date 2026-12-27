(() => {
    const data = JSON.parse(document.getElementById("training-data").textContent);
    const t = data.labels;
    const find = (selector, root = document) => root.querySelector(selector);
    const form = find("form[data-story-editor][data-practice]");
    const editor = form?.practice;
    const snapshot = () => editor?.snapshot();
    const main = find("main");
    const fallback = find(".training-fallback");
    const csrf = find("meta[name=csrf-token]").content;
    const chapters = data.chapters;
    const steps = chapters.flatMap(chapter => chapter.steps.map((step, index) => ({ ...step, chapter, index })));
    const locate = (chapter, step) => steps.findIndex(item => item.chapter.id === chapter && (!step || item.id === step));
    const visible = node => node?.isConnected && node.getClientRects().length;
    const materialAction = kind => ["hide", "show", "delete"].includes(kind);
    const preview = find("[data-admin-preview-modal]");
    const crop = find("[data-crop-dialog]");
    const storage = "training:" + data.run + ":" + data.epoch;
    const empty = () => {};
    let current = locate(data.chapter, data.step);
    let release = empty;
    let active;
    let card;
    let note;
    let message;
    let locked = false;
    let stopped = false;
    let state = data.state;
    let recovered = false;
    let lost = 0;
    let deferred = [];
    let pending = Promise.resolve();
    let generation = 0;
    let returning;
    let reviewing = false;
    let hintScope;
    try {
        deferred = JSON.parse(sessionStorage.getItem(storage) || "[]")
            .filter(item => locate(item.chapter, item.step) >= 0);
        returning = sessionStorage.getItem(storage + ":return");
    } catch {}
    if (current < 0) {
        const first = Math.max(0, locate(data.chapter));
        current = first + Math.min(data.ordinal, steps[first].chapter.steps.length - 1);
    }

    function element(tag, text = "") {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    }

    function button(parent, id, label, action, primary = false) {
        const control = element("button", label);
        control.type = "button";
        control.dataset.command = id;
        if (primary) control.dataset.primary = "";
        control.addEventListener("click", () => run(action));
        parent.append(control);
        return control;
    }

    function run(action) {
        if (stopped) return;
        Promise.resolve().then(action).catch(() => failure("offline"));
    }

    function remember() {
        try {
            if (deferred.length) sessionStorage.setItem(storage, JSON.stringify(deferred));
            else sessionStorage.removeItem(storage);
        } catch {}
    }

    async function send() {
        while (deferred.length) {
            const response = await fetch(data.prefix + "/event", {
                method: "POST", headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
                body: new URLSearchParams(deferred[0]), signal: AbortSignal.timeout(6000),
            });
            if ([400, 403, 409, 410].includes(response.status)) {
                deferred.shift();
                remember();
                throw new Error("rejected");
            }
            if (!response.ok || !(await response.json()).ok) throw new Error();
            deferred.shift();
            remember();
        }
    }

    function record(action, reason = "", target = steps[current]) {
        if (deferred.length >= 100) return Promise.reject(new Error());
        deferred.push({ id: adminWorkId(), chapter: target.chapter.id, step: target.id, action, reason });
        remember();
        pending = pending.catch(empty).then(send);
        return pending;
    }

    function log(action, reason) {
        record(action, reason).catch(empty);
    }

    function removeCopies() {
        return new Promise(resolve => {
            const open = indexedDB.open("axis-training-recovery", 1);
            open.onupgradeneeded = () => open.result.createObjectStore("work", { keyPath: "key" });
            open.onblocked = open.onerror = resolve;
            open.onsuccess = () => {
                const db = open.result;
                const tx = db.transaction("work", "readwrite");
                const prefix = "training-" + data.run + "-";
                tx.objectStore("work").delete(IDBKeyRange.bound(prefix, prefix + "\uffff"));
                tx.oncomplete = tx.onabort = () => { db.close(); resolve(); };
            };
        });
    }

    function clear() {
        generation++;
        hintScope?.abort();
        active?.abort();
        release();
        release = empty;
        card?.remove();
        active = new AbortController();
    }

    function listen(node, name, fn, capture = false) {
        node?.addEventListener(name, fn, { signal: active.signal, capture });
    }

    function timer(fn, delay) {
        const signal = active.signal;
        const value = setTimeout(() => run(async () => {
            if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
            if (!signal.aborted) return fn();
        }), delay);
        active.signal.addEventListener("abort", () => clearTimeout(value), { once: true });
    }

    function navigate(path) {
        stopped = true;
        clear();
        main.inert = true;
        fallback.hidden = false;
        location.replace(path);
    }

    async function exit(kind = "exit") {
        if (stopped) return;
        locked = true;
        clear();
        main.inert = true;
        for (const dialog of [preview, crop]) if (dialog?.open) dialog.close();
        fallback.hidden = false;
        await editor?.pause();
        try {
            const write = record(kind, kind === "exit" ? "user" : "");
            await (kind === "exit" ? Promise.race([write, new Promise(resolve => setTimeout(resolve, 1800))]) : write);
        }
        catch {
            if (kind !== "exit") return failure("offline");
        }
        if (kind === "finish") await removeCopies().catch(empty);
        navigate(["contents", "finish"].includes(kind) ? data.contents : data.exit);
    }

    async function go(index, action = "complete") {
        if (locked || stopped) return;
        locked = true;
        const signal = active.signal;
        if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
        if (signal.aborted) return;
        const previous = steps[current];
        reviewing = action === "back" && index < current;
        if (action) await record(action, action === "error" ? "unavailable" : "");
        if (action === "skip_step") {
            if (previous.check === "hide" && state.active && steps[index]?.check === "show") {
                await record("skip_step", "", steps[index++]);
            }
            if (previous.check === "crop" || previous.dialog === "crop") {
                while (steps[index]?.dialog === "crop" || steps[index]?.check === "apply") {
                    await record("skip_step", "", steps[index++]);
                }
            }
            while (["apply", "tv", "close"].includes(steps[index]?.check) &&
                    ["crop", "preview", "tv"].includes(previous.check)) {
                if (previous.check === "tv" && steps[index].check === "close") break;
                await record("skip_step", "", steps[index++]);
            }
        }
        if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
        if (stopped || signal.aborted) return;
        if (returning && previous.check === "delivery" && state.post && action !== "back") {
            index = locate(returning);
            returning = null;
            try { sessionStorage.removeItem(storage + ":return"); } catch {}
        }
        if (!state.lab && index > current && previous.check === "delivery" && steps[index]?.check === "delivery") {
            await record("error", "unavailable", steps[index++]);
            if (stopped || signal.aborted) return;
        }
        if (index >= steps.length) return exit("finish");
        current = Math.max(0, index);
        const next = steps[current];
        if (action === "back" && (next.dialog === "crop" || ["apply", "close", "tv"].includes(next.check))) {
            current = locate(next.chapter.id, next.check === "apply" || next.dialog === "crop" ? "crop" : "preview");
        }
        await record("enter");
        if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
        if (stopped || signal.aborted) return;
        if (!["close", "tv"].includes(steps[current].check) && preview?.open) preview.close();
        if (steps[current].check !== "apply" && steps[current].dialog !== "crop" && crop?.open) crop.close();
        locked = false;
        lost = 0;
        show();
    }

    function forward() {
        return go(current + 1);
    }

    function makeCard(step) {
        card = element("section");
        card.className = "training-card";
        card.dataset.step = step.id;
        card.dataset.lesson = step.chapter.id;
        card.setAttribute("aria-label", t.title + " · " + step.chapter.title);
        const head = element("header");
        const progress = step.number === null ? t.requiresScreens :
            t.step.replace("{n}", step.number).replace("{total}", step.chapter.total);
        head.append(element("span", t.title + " · " + progress));
        button(head, "exit", t.stop, () => exit());
        message = element("p", step.label);
        note = element("p");
        note.dataset.note = "";
        note.hidden = true;
        note.setAttribute("role", "status");
        const foot = element("footer");
        button(foot, "back", t.back, () => go(current - 1, "back")).disabled = current === 0;
        const menu = element("div");
        menu.dataset.extra = "";
        menu.hidden = true;
        const more = button(foot, "more", t.more, () => {
            menu.hidden = !menu.hidden;
            if (step.check === "customize") card.dataset.settingsPrompt = menu.hidden ? "more" : "settings";
            more.setAttribute("aria-expanded", String(!menu.hidden));
        });
        more.setAttribute("aria-expanded", "false");
        if (step.check === "customize") card.dataset.settingsPrompt = "more";
        button(menu, "settings", data.appearanceLabels.title, async () => {
            if (locked || window.TrainingSettings?.isOpen) return;
            const signal = active.signal;
            const result = await TrainingSettings.open();
            if (signal.aborted) return;
            menu.hidden = true;
            more.setAttribute("aria-expanded", "false");
            more.focus({ preventScroll: true });
            if (result.changed) log("customize");
            if (step.check === "customize") {
                if (result.changed) return forward();
                card.dataset.settingsPrompt = "more";
                explain(t.settingsTry);
            }
        });
        button(menu, "contents", t.contents, () => exit("contents"));
        button(menu, "skip", t.skip, () => go(current + 1, "skip_step"));
        button(menu, "section", t.section, () => go(current + step.chapter.steps.length - step.index, "skip_chapter"));
        button(menu, "later", t.later, () => exit());
        button(menu, "all", t.all, () => exit("skip_all"));
        card.append(head, element("h2", step.chapter.title), message, note, foot, menu);
        return foot;
    }

    function explain(value) {
        note.textContent = value;
        note.hidden = !value;
    }

    function failure(reason) {
        if (stopped) return;
        locked = false;
        clear();
        log("error", reason);
        for (const modal of [crop, preview]) if (modal?.open) modal.close();
        main.inert = true;
        fallback.hidden = true;
        card = element("section");
        card.className = "training-error training-card";
        card.setAttribute("role", "alert");
        card.append(element("h2", t.title), element("p", reason === "offline" ? t.failed : t.missing));
        button(card, "retry", t.repeat, async () => {
            if (locked || stopped) return;
            locked = true;
            const signal = active.signal;
            await record("retry");
            if (signal.aborted) return;
            if (materialAction(steps[current].check)) {
                const fresh = await status();
                if (signal.aborted) return;
                if (fresh.post !== state.post || fresh.version !== state.version) {
                    return navigate(data.prefix + "/admin/posts");
                }
            }
            locked = false;
            lost = 0;
            show();
        }, true);
        button(card, "contents", t.contents, () => exit("contents"));
        button(card, "exit", t.later, () => exit());
        document.body.append(card);
        find("button", card).focus();
    }

    function spotlight(anchor, targets = []) {
        release();
        main.inert = false;
        fallback.hidden = true;
        try {
            release = window.TrainingSpotlight.show({
                anchor, targets, card, pending: () => locked,
                onExit: () => run(() => exit()),
                onLost: () => run(() => ++lost <= 2 ? show() : failure("target")),
            });
        } catch {
            failure("target");
            return;
        }
        hintScope?.abort();
        hintScope = new AbortController();
        const signal = hintScope.signal;
        window.TrainingHelp?.watch({ card, anchor, targets, step: steps[current], signal, log });
    }

    function need(foot, index, info = t.need) {
        message.textContent = info;
        button(foot, "prepare", t.prepare, () => {
            if (steps[current].chapter.id !== "publish" && steps[index].chapter.id === "publish") {
                returning = steps[current].chapter.id;
                try { sessionStorage.setItem(storage + ":return", returning); } catch {}
            }
            return go(index, "back");
        }, true);
        log("error", "unavailable");
        spotlight(null);
    }

    async function status() {
        const reply = await fetch(data.prefix + "/status", { cache: "no-store", signal: AbortSignal.timeout(8000) });
        if (!reply.ok) throw new Error();
        return reply.json();
    }

    function receipt(step, foot, anchor) {
        if (!state.lab) {
            message.textContent = (state.active ? t.practiceSaved + " " : "") + t.empty;
            if (anchor) anchor.textContent = t.empty;
            explain(t.receiptHelp);
            button(foot, "next", returning ? t.resume : t.tryOffline, () => go(current + 1, null), true);
            spotlight(anchor);
            log("error", "unavailable");
            return;
        }
        const token = generation;
        const { post, version } = state;
        let last = -1;
        function render() {
            message.textContent = step.label.replace("{count}", state.applied).replace("{total}", state.selected);
            if (anchor) anchor.textContent = t.status + " " + state.applied + " / " + state.selected;
            card.dataset.received = state.applied;
            const names = state.screens.filter(screen => !screen.received);
            explain(names.length ? (names.every(item => !item.online) ? t.waiting : t.updating)
                .replace("{names}", names.map(item => "«" + item.name + "»").join(", ")) + " " + t.laterCheck : "");
            if (last !== state.applied && names.length) log("wait");
            last = state.applied;
        }
        async function refresh() {
            let value;
            try { value = await status(); }
            catch {
                if (generation === token) {
                    explain(t.failed);
                    log("error", "offline");
                    button(foot, "retry", t.retryResult, () => show());
                }
                return;
            }
            if (generation !== token) return;
            if (value.post !== post || value.version !== version || value.selected !== 2 || !value.active) {
                return failure("conflict");
            }
            state = value;
            render();
            if (state.applied < 2 && ++polls < 90) timer(refresh, 2000);
            else if (state.applied < 2) button(foot, "retry", t.retryResult, () => show());
        }
        let polls = 0;
        render();
        button(foot, "next", t.ok, () => go(current + 1, state.applied < state.selected ? "wait" : "complete"), true);
        spotlight(anchor);
        timer(refresh, 600);
    }

    function practice(step, foot, anchor, reuse = false) {
        const kind = step.check;
        let targets = reuse ? [] : [anchor];
        let confirmReuse;
        const token = generation;
        const initial = snapshot()?.state.revision;
        const same = () => !locked && token === generation && !stopped;
        let acted = false;
        const attempt = () => {
            if (!acted) log("attempt");
            acted = true;
        };
        function clickOpen(event) {
            event.preventDefault();
            attempt();
            try { sessionStorage.setItem(storage + ":opened", step.chapter.id + "." + step.id); } catch {}
            run(() => go(current + 1, null));
        }
        const ctx = {data, t, form, editor, snapshot, main, find, visible, preview, crop, card, note, message,
            step, foot, anchor, targets, state, signal: active.signal, button, log, record, go, forward, show,
            locate, listen, run, timer, explain, spotlight, failure, need, status, attempt, same, navigate, csrf, reuse, reviewing};
        if (window.TrainingBasics.start(ctx) || window.TrainingEditor?.start(ctx) ||
            window.TrainingScenarios?.start(ctx)) return;
        if (kind === "read") {
            button(foot, "next", t.ok, forward, true);
            return spotlight(anchor);
        }
        if (kind === "delivery") return receipt(step, foot, anchor);
        if (reuse) {
            message.textContent = kind === "photo" ? t.photoReady : t.storyReady;
            if (reviewing) {
                confirmReuse = button(foot, "done", t.next, attempt, true);
                confirmReuse.disabled = true;
            }
        } else if (kind === "open" || kind === "edit") listen(anchor, "click", clickOpen);
        else if (kind === "text") {
            const done = button(foot, "done", t.next, () => {
                if (!anchor.value.trim()) return explain(t.field);
                attempt();
                return forward();
            }, true);
            done.disabled = !anchor.value.trim();
            listen(anchor, "input", () => { done.disabled = !anchor.value.trim(); });
        } else if (kind === "photo") {
            const picker = find("[data-photo-picker]");
            targets.push(picker);
            listen(picker, "cancel", () => { log("cancel", "user"); acted = false; });
            const example = button(foot, "example", t.example, async () => {
                if (example.disabled) return;
                example.disabled = true;
                attempt();
                const response = await fetch(data.prefix + "/sample", { signal: AbortSignal.timeout(8000) });
                if (!response.ok) throw new Error();
                const file = new File([await response.blob()], "example.jpg", { type: "image/jpeg" });
                if (same()) {
                    if (snapshot().unknown) explain(t.waitingSave);
                    editor.example(file);
                }
            }, true);
        } else if (kind === "targets") {
            targets = [...anchor.querySelectorAll("input[data-screen-mode]")].filter(item => state.targets.includes(item.value));
            if (targets.length !== 2 || targets.some(input => input.disabled)) return failure("permission");
            message.textContent = step.label.replace("{names}", state.screens.map(screen => "«" + screen.name + "»").join(", "));
            listen(anchor, "change", attempt);
            if (reviewing && targets.every(input => input.checked)) {
                const done = button(foot, "done", t.next, attempt, true);
                listen(anchor, "change", () => { done.disabled = !targets.every(input => input.checked); });
            }
        } else if (kind === "apply") {
            targets = [anchor];
            listen(crop, "close", () => {
                release();
                main.inert = true;
                fallback.hidden = false;
                if (crop.returnValue !== "apply") {
                    log("cancel", "user");
                    run(() => go(current - 1, "back"));
                } else attempt();
            });
            crop.returnValue = "";
        } else if (kind === "close") {
            listen(preview, "close", () => { if (same()) run(forward); });
        } else if (kind === "search") {
            listen(anchor, "input", () => {
                if (anchor.value.trim() && find("[data-tag-item]:not([hidden])")) run(forward);
            });
        } else if (materialAction(kind)) {
            listen(anchor, "click", async event => {
                event.preventDefault();
                if (acted) return;
                if (kind === "delete") {
                    if (!window.confirmTrainingRemoval) return failure("target");
                    hintScope?.abort();
                    release();
                    const confirmed = await window.confirmTrainingRemoval(anchor);
                    if (!same()) return;
                    spotlight(anchor, targets);
                    if (!confirmed) {
                        log("cancel", "user");
                        anchor.focus({ preventScroll: true });
                        return;
                    }
                }
                attempt();
                anchor.disabled = true;
                active.signal.addEventListener("abort", () => { anchor.disabled = false; }, { once: true });
                run(async () => {
                    const response = await fetch(anchor.form.action, {
                        method: "POST", body: new FormData(anchor.form), signal: AbortSignal.timeout(15000),
                    });
                    const value = await status();
                    if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
                    if (!same()) return;
                    if (!response.ok || (kind === "delete" ? value.deleted !== state.post :
                        value.post !== state.post || value.version <= state.version ||
                        value.active !== (kind === "show") || kind === "show" && !value.shown)) return failure("conflict");
                    await record("complete");
                    if (current + 1 >= steps.length) return exit("finish");
                    await record("enter", "", steps[current + 1]);
                    if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
                    if (same()) navigate(data.prefix + "/admin/posts");
                });
            });
        }
        if (anchor && !["text", "open", "edit", "hide", "show", "delete"].includes(kind)) listen(anchor, "click", attempt);
        spotlight(anchor, targets);
        if (!form) return;
        let tries = 0;
        async function watch() {
            if (!same()) return;
            const { state: model, busy, pending, dirty, failed, unknown } = snapshot();
            const settled = !busy && !pending.length && !dirty && !unknown && model.revision;
            if (failed && !busy) {
                const retry = find("[data-editor-retry]");
                if (visible(retry)) {
                    release();
                    explain(t.rescue + " " + find("[data-editor-status]").textContent);
                    log("error", "offline");
                    const cancel = find("[data-editor-cancel]");
                    const restart = () => timer(show, 150);
                    listen(retry, "click", restart);
                    listen(cancel, "click", restart);
                    spotlight(retry, [retry, cancel]);
                } else failure("invalid");
                return;
            }
            if (confirmReuse) confirmReuse.disabled = !settled;
            if (reuse && !settled && ++tries > 650) return failure("timeout");
            if (reuse && (!settled || (confirmReuse && !acted))) return timer(watch, 140);
            if (kind === "photo" && model.frames.length && settled) return forward();
            if (kind === "save" && acted && settled) return forward();
            if (kind === "story" && model.mode === "story" && settled) return forward();
            if (kind === "crop" && crop.open) return forward();
            if (kind === "apply" && acted && !crop.open && settled && initial !== model.revision) return forward();
            if (kind === "apply" && acted && !crop.open && ++tries > 180) return failure("timeout");
            if (kind === "targets" && (!reviewing || acted) && targets.every(input => input.checked) && settled) return forward();
            if (kind === "preview" || kind === "tv") {
                const frame = find("iframe", preview);
                if (preview.open && !preview.contains(card)) {
                    release();
                    explain(t.waitingSave);
                    spotlight(find("[data-preview-screen=kiosk]", preview), []);
                }
                if (preview.open && !frame.hasAttribute("aria-busy") && frame.contentDocument?.querySelector("[data-preview-snapshot]")
                        && (kind === "preview" || preview.dataset.screen === "tv")) return forward();
            }
            if (acted && (busy || unknown || pending.length || (kind === "preview" && preview.open))) {
                if (++tries > 650) return failure("timeout");
            } else if (kind !== "apply") tries = 0;
            timer(watch, 140);
        }
        if (!["text", "close", "search"].includes(kind)) timer(watch, 130);
    }

    function show() {
        clear();
        const step = steps[current];
        const foot = makeCard(step);
        const kind = step.check;
        const model = snapshot()?.state;
        if (step.check === "revise" && !form && state.revised) return run(forward);
        if (kind === "publish" && state.post && !form && !reviewing) return run(forward);
        if (kind === "delete" && state.deleted) {
            if (!reviewing) return run(forward);
            message.textContent = t.postDeleted;
            button(foot, "next", t.next, forward, true);
            return spotlight(null);
        }
        const missingPost = !state.active && ["delivery", "offline"].includes(kind);
        const standalone = missingPost && !state.lab && step.chapter.id === "delivery";
        if (missingPost && !standalone && kind === "delivery" && state.post) {
            return need(foot, locate("materials", "show"), t.rescue);
        }
        if (missingPost && !standalone || step.chapter.id === "materials" && !state.post) {
            return need(foot, locate("publish"));
        }
        if (step.chapter.id === "publish" && state.post && kind !== "delivery") {
            message.textContent = t.prepared;
            button(foot, "review", t.status, () => go(locate("publish", "delivery"), "enter"), true);
            return spotlight(null);
        }
        const desired = step.page === "list" ? "/admin/posts" : step.page === "edit" ?
            "/admin/posts/" + state.post + "/edit" : "/admin/posts/create";
        if (location.pathname !== data.prefix + desired) return navigate(data.prefix + desired);
        if (standalone) return practice(step, foot, null);
        if (form && !editor) return failure("target");
        if (model && kind !== "restore" && !recovered && visible(find("[data-restore-copy]"))) {
            const restore = find("[data-restore-copy]");
            message.textContent = t.recover;
            listen(form, "practice-restored", () => { recovered = true; log("recover"); show(); });
            button(foot, "next", t.resume, () => { recovered = true; show(); });
            return spotlight(restore, [restore]);
        }
        if (model && (kind === "photo" && model.frames.length || kind === "story" && model.mode === "story")) {
            return practice(step, foot, null, true);
        }
        if (window.TrainingEditor?.prepare({ step, model, find, crop, run, go, locate, foot, need,
            visible, state, data, navigate, show, editor })) return;
        if (model && step.chapter.id === "media" && ["timeline", "sound"].includes(step.id) && model.mode !== "story") {
            return need(foot, locate("media", "story"), steps[locate("media", "story")].label);
        }
        if (model && ["crop", "preview", "publish", "save"].includes(kind) && !model.frames.length) {
            return need(foot, locate(step.chapter.id, "photo"), t["example"]);
        }
        if (model && kind === "publish" && !model.text.trim()) return need(foot, locate("publish", "text"), t.field);
        if (model && kind === "publish" && model.recipients.devices.length !== 2) {
            return need(foot, locate("publish", "targets"), t.rescue);
        }
        if (["close", "tv"].includes(kind) && !preview?.open) return run(() => go(locate(step.chapter.id, "preview"), "back"));
        if ((kind === "apply" || step.dialog === "crop") && !crop?.open) {
            return run(() => go(locate("media", "crop"), "back"));
        }
        if (kind === "customize" || kind === "restore" && !visible(find(step.target))) {
            return practice(step, foot, null);
        }
        if (kind === "show" && state.active && !state.shown) {
            return need(foot, locate("materials", "hide"), steps[locate("materials", "hide")].label);
        }
        if (["hide", "show"].includes(kind) && state.active === (kind === "show")) return run(forward);
        const root = ["edit", "hide", "show", "delete", "delivery", "offline"].includes(kind)
            ? find('[data-training-post="' + state.post + '"]') : document;
        const anchor = step.target && root ? find(step.target, root) : null;
        const details = anchor?.closest("details");
        if (details) details.open = true;
        if (step.target && !visible(anchor) && kind !== "scenario") {
            if (kind === "delivery" && !state.lab) return receipt(step, foot, null);
            if (lost++ >= 12) return failure("target");
            main.inert = true;
            fallback.hidden = false;
            return timer(show, 160);
        }
        practice(step, foot, anchor);
    }

    window.addEventListener("pagehide", () => { stopped = true; clear(); });
    window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
    window.addEventListener("online", () => { if (!stopped && deferred.length) log("recover"); });
    window.addEventListener("popstate", () => {
        if (!window.TrainingSettings?.isOpen) run(() => exit());
    });
    history.pushState({ training: true }, "", location.href);
    run(async () => {
        if (editor) {
            await Promise.race([editor.ready, new Promise(resolve => setTimeout(resolve, 1800))]);
            let opened;
            try {
                opened = sessionStorage.getItem(storage + ":opened");
                sessionStorage.removeItem(storage + ":opened");
            } catch {}
            const prior = steps[current - 1];
            if (prior && opened === prior.chapter.id + "." + prior.id && ["open", "edit"].includes(prior.check)) {
                await record("complete", "", prior);
            }
        }
        log("enter");
        show();
    });
})();
