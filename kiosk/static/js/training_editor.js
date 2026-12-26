(() => {
    const story = ["second", "sequence", "duration", "timeline", "sound", "music", "loop", "playback"];

    function prepare({ step, model, find, crop, run, go, locate, foot, need, visible, state, data, navigate }) {
        const name = step.chapter.id;
        const kind = step.check;
        if (name === "materials") {
            if (state.post && !state.nextOrder) {
                if (kind === "edit" && data.chapter !== name) {
                    navigate(data.prefix + "/admin/posts");
                    return true;
                }
                need(foot, locate("materials", "edit"));
                return true;
            }
            if (kind === "assign" && find("[data-tag-name=expo]")?.hidden) {
                need(foot, locate("materials", "search"), data.editorLabels.filter);
                return true;
            }
            if (kind === "verify" && !state.revised) {
                need(foot, locate("materials", "order"), data.editorLabels.checkOrder);
                return true;
            }
            if (kind === "revise" && !state.revised && model?.sort < state.nextOrder) {
                need(foot, locate("materials", "order"), data.editorLabels.checkOrder);
                return true;
            }
        }
        if (name !== "media") return false;
        if (step.dialog === "crop" && !crop?.open) {
            run(() => go(locate(name, "crop"), "back"));
            return true;
        }
        if (!model || !story.includes(kind)) return false;
        let prior;
        if (!model.frames.length) prior = "photo";
        else if (model.mode !== "story") prior = "story";
        else if (["sequence", "timeline"].includes(kind) && model.frames.length < 2) prior = "second";
        else if (["music", "loop"].includes(kind) && !model.audio) prior = "sound";
        else if (kind === "loop" && !visible(find("[data-loop-audio]"))) prior = "music";
        if (!prior) return false;
        need(foot, locate(name, prior), step.chapter.steps.find(item => item.id === prior).label);
        return true;
    }

    function start(ctx) {
        const { step, find, foot, anchor, editor, form, snapshot, t, data, state, message, listen,
                timer, run, forward, button, spotlight, attempt, failure, explain, crop, log } = ctx;
        const kind = step.check;
        const words = data.editorLabels;
        const model = snapshot()?.state;

        function observe(validate, { allowReuse = false, initial = false } = {}) {
            let waiting = 0;
            let touched = initial;
            function check() {
                if (ctx.signal.aborted) return;
                const current = snapshot();
                const pending = current.busy || current.unknown || current.pending.length || current.dirty;
                if (current.failed && !current.busy) return failure("offline");
                if (!pending && current.state.revision && (allowReuse || touched) && validate(current.state)) {
                    return forward();
                }
                if (pending && ++waiting > 700) return failure("timeout");
                if (!pending) waiting = 0;
                timer(check, 150);
            }
            timer(check, 150);
            return () => { touched = true; attempt(); };
        }

        function upload(music) {
            const picker = find(music ? "[data-audio-picker]" : "[data-photo-picker]");
            const mark = observe(value => music ? value.audio?.duration > 0 : value.frames.length >= 2,
                { allowReuse: true });
            listen(picker, "change", mark);
            listen(picker, "cancel", () => log("cancel", "user"));
            const example = button(foot, "example", music ? words.track : words.portrait, async () => {
                if (example.disabled) return;
                example.disabled = true;
                mark();
                const file = music ? "sample-audio" : "sample-portrait";
                const response = await fetch(data.prefix + "/" + file, { signal: AbortSignal.timeout(8000) });
                if (!response.ok) throw new Error();
                const upload = new File([await response.blob()], music ? "tune.mp3" : "lake.jpg",
                    { type: music ? "audio/mpeg" : "image/jpeg" });
                if (!ctx.signal.aborted) editor.example(upload, music ? "audio" : "photo");
            }, true);
            spotlight(anchor, [anchor, picker]);
        }

        function clip() {
            const area = find("[data-crop-stage]");
            const rotate = kind === "rotate";
            const initial = () => crop.practiceSelection?.();
            const read = () => rotate ? initial()?.rotation : initial()?.crop.join(",");
            let value;
            function before() {
                if (value === undefined) value = read();
            }
            function check() {
                const current = read();
                if (value === undefined || current === undefined || current === value) return;
                attempt();
                run(forward);
            }
            function interact(node) {
                listen(node, "click", before, true);
                listen(node, "click", check);
                listen(node, "keydown", before, true);
                listen(node, "keyup", check);
                listen(node, "pointerdown", before, true);
                listen(node, "pointerup", check);
            }
            const controls = rotate ? [anchor] : [anchor, area, find("[data-crop-zoom='-0.15']")];
            for (const control of controls) interact(control);
            listen(crop, "close", () => {
                log("cancel", "user");
                run(() => ctx.go(ctx.locate("media", "crop"), "back"));
            });
            spotlight(anchor, controls);
        }

        function editField(valid) {
            const done = button(foot, "done", t.next, () => {
                if (!valid()) return explain(words.valid);
                attempt();
                done.disabled = true;
                explain(words.waiting);
                observe(() => valid(), { initial: true });
            }, true);
            const check = () => { done.disabled = !valid(); };
            check();
            listen(anchor, "input", check);
            spotlight(anchor, [anchor]);
        }

        function inspectOrder() {
            const cards = [...anchor.querySelectorAll("[data-training-post]")];
            const first = cards.find(node => Number(node.dataset.trainingPost) === state.comparison);
            const second = cards.find(node => Number(node.dataset.trainingPost) === state.post);
            if (!first || !second || cards.indexOf(first) >= cards.indexOf(second)) return failure("conflict");
            explain(words.confirmOrder);
            button(foot, "own", words.original, () => {
                log("error", "invalid");
                explain(words.checkOrder);
            });
            button(foot, "poster", state.exampleTitle, () => {
                attempt();
                return forward();
            });
            spotlight(anchor, []);
        }

        if (ctx.reviewing && (
            (kind === "second" && model.frames.length >= 2)
            || (kind === "sound" && model.audio?.duration)
            || (kind === "music" && ctx.visible(find("[data-loop-audio]")) && anchor.getAttribute("aria-expanded") === "true")
            || (kind === "assign" && model.tags.includes(Number(anchor.value)))
        )) {
            message.textContent = t.done;
            button(foot, "done", t.next, forward, true);
            spotlight(anchor, []);
            return true;
        }
        switch (kind) {
        case "zoom":
        case "rotate":
            clip();
            break;
        case "second":
        case "sound":
            upload(kind === "sound");
            break;
        case "sequence": {
            const original = model.frames.map(frame => frame.source);
            listen(anchor, "click", observe(value => value.frames.some((frame, i) => original[i] !== frame.source)));
            spotlight(anchor, [anchor]);
            break;
        }
        case "duration": {
            const initial = anchor.valueAsNumber;
            editField(() => anchor.validity.valid && Number.isFinite(anchor.valueAsNumber) && anchor.valueAsNumber !== initial);
            break;
        }
        case "timeline": {
            const photo = find("[data-selected-photo]");
            const first = photo.src;
            const start = anchor.value;
            let moved = false;
            function check() {
                if (moved && photo.src !== first && photo.complete && photo.naturalWidth && !photo.hidden) {
                    moved = false;
                    attempt();
                    run(forward);
                }
            }
            listen(photo, "load", check);
            listen(anchor, "change", () => {
                moved = anchor.value !== start && photo.src !== first;
                if (moved) check();
                else explain(words.valid);
            });
            spotlight(anchor, [anchor]);
            break;
        }
        case "music": {
            const open = () => ctx.visible(find("[data-loop-audio]")) && anchor.getAttribute("aria-expanded") === "true";
            if (open()) run(forward);
            else {
                listen(anchor, "click", () => {
                    attempt();
                    if (open()) run(forward);
                });
                spotlight(anchor, [anchor]);
            }
            break;
        }
        case "loop":
            listen(anchor, "change", observe(value => value.audio?.loop !== model.audio.loop));
            spotlight(anchor, [anchor]);
            break;
        case "playback": {
            const slider = find("[data-story-cursor]");
            let waiting = false;
            listen(anchor, "click", () => {
                attempt();
                if (waiting) return;
                waiting = true;
                const initial = slider.valueAsNumber;
                let tries = 0;
                function check() {
                    if (slider.valueAsNumber > initial + 350 && ctx.visible(find("[data-selected-photo]"))) {
                        editor.stop();
                        return forward();
                    }
                    if (++tries > 70) return failure("timeout");
                    timer(check, 100);
                }
                timer(check, 100);
            });
            ctx.signal.addEventListener("abort", editor.stop, { once: true });
            spotlight(anchor, [anchor]);
            break;
        }
        case "change":
            editField(() => anchor.value.trim() && anchor.value.trim() !== model.text.trim());
            break;
        case "search":
            listen(anchor, "input", () => {
                const hits = form.querySelectorAll("[data-tag-item]:not([hidden])");
                if (anchor.value.trim().toLowerCase() === "expo" && hits.length === 1 && hits[0].dataset.tagName === "expo") {
                    attempt();
                    run(forward);
                } else if (anchor.value) explain(words.filter);
            });
            spotlight(anchor, [anchor]);
            break;
        case "assign":
            listen(anchor, "change", observe(value => value.tags.includes(Number(anchor.value)), { allowReuse: true }));
            spotlight(anchor, [anchor]);
            break;
        case "order":
            message.textContent = step.label.replace("{order}", state.nextOrder);
            editField(() => anchor.validity.valid && anchor.valueAsNumber >= state.nextOrder);
            break;
        case "revise":
            if (state.revised) {
                message.textContent = words.revised;
                button(foot, "next", t.next, forward, true);
                spotlight(null, []);
            } else {
                listen(anchor, "click", attempt);
                let waiting = 0;
                function check() {
                    const value = snapshot();
                    if (value.failed && !value.busy) return failure("conflict");
                    if (value.busy && ++waiting > 750) return failure("timeout");
                    timer(check, 160);
                }
                timer(check, 160);
                spotlight(anchor, [anchor]);
            }
            break;
        case "verify":
            inspectOrder();
            break;
        default:
            return false;
        }
        return true;
    }

    window.TrainingEditor = { start, prepare };
})();
