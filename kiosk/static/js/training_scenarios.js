(() => {
    function view(ctx) {
        const { data, signal, step, anchor, find } = ctx;
        const text = data.scenario;
        const demo = step.demo || (step.staff_demo && data.staff);
        const area = find("[data-training-create]").closest("section");
        area.prepend(anchor);
        anchor.dataset.scene = step.id;
        signal.addEventListener("abort", () => {
            anchor.replaceChildren();
            delete anchor.dataset.scene;
            delete anchor.dataset.expanded;
        }, { once: true });

        function node(tag, label, parent) {
            const item = document.createElement(tag);
            item.textContent = label;
            parent.append(item);
            return item;
        }

        node("small", demo ? text.demo : text.practice, anchor);
        const body = node("div", "", anchor);
        const actions = node("div", "", anchor);
        actions.className = "scenario-actions";
        const line = label => node("p", label, body);
        let invalid = false;
        function attempt() {
            if (invalid) {
                ctx.log("retry");
                invalid = false;
            }
            ctx.attempt();
            ctx.explain("");
        }

        function wrong(info = text.check) {
            ctx.explain(info);
            ctx.log("error", "invalid");
            invalid = true;
        }

        function focus(...targets) {
            ctx.spotlight(anchor, targets);
        }

        function choose(id, label, action) {
            const button = node("button", label, actions);
            button.type = "button";
            button.dataset.sceneAction = id;
            button.className = "workspace-button";
            ctx.listen(button, "click", () => {
                if (!ctx.same() || button.disabled) return;
                attempt();
                ctx.run(() => ctx.same() && action(button));
            });
            return button;
        }

        function entry(selector, open) {
            const link = find(selector);
            const select = event => {
                event.preventDefault();
                event.stopImmediatePropagation();
                if (event.type !== "click" || !ctx.same() || anchor.hasAttribute("data-opened")) return;
                anchor.dataset.opened = "";
                attempt();
                ctx.run(() => ctx.same() && open());
            };
            for (const type of ["click", "auxclick", "contextmenu", "dragstart"]) ctx.listen(link, type, select, true);
            signal.addEventListener("abort", () => { delete anchor.dataset.opened; }, { once: true });
            ctx.spotlight(link, [link]);
        }

        function advance() {
            if (ctx.same()) return ctx.forward();
        }

        function review(info) {
            ctx.explain(info);
            actions.replaceChildren();
            focus(choose("continue", ctx.t.next, advance));
        }
        return { anchor, text, body, actions, node, line, focus, choose, wrong, entry, advance, review, attempt };
    }

    function devices(ctx, scene) {
        const { text, body, actions, node, line, focus, choose, wrong, entry, advance, review } = scene;

        function compare(management) {
            const expected = management ? text.words : "DEMO · 7214 · 3518";
            const mismatch = management ? text.otherWords : "DEMO · 7214 · 3516";
            line(text.display);
            node("strong", expected, body);
            line(text.server);
            actions.replaceChildren();
            const groups = management ? [expected, mismatch] : [mismatch, expected];
            const match = groups.map(group => choose(group === expected ? "match" : "other", group, () => {
                if (group !== expected) return wrong(text.compare);
                if (management) return review(text.signIn);
                actions.replaceChildren();
                line(group);
                focus(choose("approve", text.approve, advance));
            }));
            focus(...match);
        }

        if (ctx.step.id === "find") {
            focus(choose("search", text.search, () => {
                actions.replaceChildren();
                focus(choose("library", text.library, () => wrong()), choose("museum", text.museum, advance));
            }));
        } else if (ctx.step.id === "manual") {
            const address = "192.0.2.14", port = "8443";
            line(text.host + " · " + address + "   /   " + text.port + " · " + port);
            function field(id, sample) {
                const label = node("label", text[id], actions);
                const input = node("input", "", label);
                input.type = "text";
                input.inputMode = id === "host" ? "text" : "numeric";
                input.spellcheck = false;
                input.autocomplete = "off";
                input.maxLength = id === "host" ? 15 : 5;
                input.size = sample.length;
                input.dataset.entry = id;
                return input;
            }
            const host = field("host", address), portField = field("port", port);
            focus(host, portField, choose("connect", text.connect, () => {
                if (host.value === address && portField.value === port) return advance();
                (host.value !== address ? host : portField).focus();
                wrong(text.manual);
            }));
        } else if (ctx.step.id === "approval") {
            compare(false);
        } else if (ctx.step.id === "management") {
            line(text.publish_access);
            focus(choose("request", text.ask_access, () => compare(true)));
        } else {
            entry("[data-training-screens]", async () => {
                function render(snapshot) {
                    body.replaceChildren();
                    actions.replaceChildren();
                    if (!snapshot.lab) line(text.exampleOnly);
                    for (const screen of snapshot.screens) {
                        const row = line(screen.name + " · ");
                        node("strong", screen.online ? text.yes : text.no, row).dataset.online = String(screen.online);
                    }
                    line(text.online);
                    let pending = false;
                    focus(...Array.from({ length: snapshot.screens.length + 1 }, (_, count) => {
                        return choose("count-" + count, String(count), async () => {
                            if (pending) return;
                            pending = true;
                            const fresh = await ctx.status();
                            if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
                            if (!ctx.same()) return;
                            if (fresh.screens.length !== snapshot.screens.length || snapshot.screens.some(previous =>
                                !fresh.screens.some(current => current.id === previous.id && current.online === previous.online))) {
                                ctx.explain(text.changed);
                                return render(fresh);
                            }
                            pending = false;
                            return count === fresh.screens.filter(screen => screen.online).length ? advance() : wrong();
                        });
                    }));
                }
                const snapshot = await ctx.status();
                if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
                if (ctx.same()) return render(snapshot);
            });
        }
    }

    function service(ctx, scene) {
        const { text, actions, node, line, focus, choose, wrong, advance, review } = scene;
        const language = document.documentElement.lang;
        const sample = () => {
            const target = line(text.titles[language]);
            target.className = "scenario-sample";
            return target;
        };
        if (ctx.step.id === "settings") {
            focus(choose("settings", text.settings, () => {
                actions.replaceChildren();
                const target = sample();
                const dark = document.documentElement.dataset.themeTone === "dark";
                const initial = dark ? "dark" : "classic";
                function apply(key) {
                    target.style.backgroundColor = text.palettes[key].panel;
                    target.style.color = text.palettes[key].text;
                    return getComputedStyle(target).backgroundColor;
                }
                const before = apply(initial);
                focus(...Object.keys(text.palettes).map(key => {
                    const option = choose(key, text[key], () => {
                        if (apply(key) === before) return wrong();
                        review(text.ready);
                    });
                    option.disabled = key === initial;
                    return option;
                }).filter(item => !item.disabled));
            }));
        } else if (ctx.step.id === "language") {
            const target = sample();
            line(text.language);
            focus(...Object.keys(text.languages).filter(code => code !== language).map(code =>
                choose(code, text.languages[code], () => {
                    target.lang = code;
                    target.textContent = text.titles[code];
                    if (target.textContent === text.titles[language]) return wrong();
                    actions.replaceChildren();
                    ctx.explain(text.return);
                    focus(choose("original", text.languages[language], () => {
                        target.lang = language;
                        target.textContent = text.titles[language];
                        if (target.lang === language && target.textContent === text.titles[language]) return advance();
                    }));
                })));
        } else if (ctx.step.id === "access") {
            line(ctx.data.staff ? text.staff : text.admin);
            line(text.assigned);
            const first = ctx.state.targets[0];
            const options = ctx.state.screens.map(screen => {
                const keep = screen.id === first;
                const label = node("label", "", actions);
                const item = node("input", "", label);
                item.type = "checkbox";
                item.checked = true;
                item.dataset.grant = keep ? "keep" : "remove";
                label.append(screen.name);
                return { item, keep, name: screen.name };
            });
            if (options.length !== 2) return ctx.failure("permission");
            const target = options.find(option => option.keep);
            if (!target) return ctx.failure("permission");
            line(text.only + " · " + target.name);
            focus(...options.map(option => option.item), choose("save", text.save, () =>
                options.every(option => option.item.checked === option.keep) ? advance() : wrong()));
        } else if (ctx.step.id === "logs") {
            if (ctx.data.staff) line(text.staffLog);
            focus(choose("diagnostics", text.diagnostics, () => {
                actions.replaceChildren();
                focus(choose("training", ctx.t.title, () => {
                    actions.replaceChildren();
                    line(ctx.t.run + " · " + ctx.data.run);
                    const filter = node("select", "", actions);
                    filter.dataset.sceneRun = "";
                    filter.setAttribute("aria-label", ctx.t.run);
                    node("option", "—", filter).value = "";
                    node("option", ctx.data.run, filter).value = ctx.data.run;
                    ctx.listen(filter, "change", () => ctx.run(async () => {
                        if (!ctx.same() || filter.value !== ctx.data.run) return;
                        filter.disabled = true;
                        if (ctx.data.staff) return review(text.staffLog);
                        const response = await fetch(ctx.data.prefix + "/scenario-log", {
                            cache: "no-store", signal: AbortSignal.timeout(8000),
                        });
                        if (!ctx.same()) return;
                        if (!response.ok) return ctx.failure(response.status === 403 ? "permission" : "offline");
                        const result = await response.json();
                        if (window.TrainingSettings?.isOpen) await TrainingSettings.whenClosed();
                        if (!ctx.same()) return;
                        if (result.run !== filter.value || !Number.isInteger(result.count) || result.count < 1) {
                            return ctx.failure("unavailable");
                        }
                        line(text.found + " · " + result.count);
                        review(ctx.t.run + " · " + result.run);
                    }));
                    focus(filter);
                }));
            }));
        } else {
            line(text.version + " · " + text.versionName);
            focus(choose("updates", text.updates, () => {
                actions.replaceChildren();
                line(text.practiceUpdate);
                line("Windows · " + text.current);
                line("Android · " + text.proposed);
                focus(choose("windows", "Windows", () => wrong()), choose("android", "Android", advance));
            }));
        }
    }

    window.TrainingScenarios = {
        start(ctx) {
            if (ctx.step.check !== "scenario") return false;
            if (!ctx.anchor) {
                ctx.failure("target");
                return true;
            }
            const scene = view(ctx);
            if (ctx.step.chapter.id === "devices") devices(ctx, scene);
            else if (ctx.step.chapter.id === "service") service(ctx, scene);
            else window.TrainingSceneDisplay(ctx, scene);
            return true;
        },
    };
})();
