(() => {
    function welcome({card, data, anchor, button, step, listen, spotlight, attempt, forward, message, t}) {
        if (step.check === "customize") return spotlight(null);
        listen(anchor, "click", event => {
            event.preventDefault();
            if (card.querySelector("[data-command=choose]")) return;
            attempt();
            const chapter = data.chapters.find(item => item.id === "welcome");
            const list = document.createElement("section");
            list.className = "training-choices";
            message.textContent = t.chooseLesson;
            button(list, "choose", chapter.title, forward, true);
            for (const other of data.chapters.filter(item => item !== chapter)) {
                button(list, other.id, other.title, () => {}).disabled = true;
            }
            card.insertBefore(list, card.querySelector("footer"));
            list.querySelector("button").focus();
        });
        return spotlight(anchor, [anchor]);
    }

    function verify({state, t, message, button, foot, anchor, status, same, forward, explain, attempt, spotlight,
                     failure, log}) {
        const values = [0, 1, 2];
        message.textContent = t.receiptCount;
        anchor.textContent = t.status + " " + state.applied + " / " + state.selected;
        for (const count of values) {
            button(foot, "received" + count, String(count), async () => {
                if (!same()) return;
                attempt();
                const actual = await status();
                if (!same()) return;
                if (!actual.active || actual.selected !== 2 || actual.post !== state.post ||
                    actual.version !== state.version) return failure("conflict");
                anchor.textContent = t.status + " " + actual.applied + " / " + actual.selected;
                if (count !== actual.applied) {
                    log("retry");
                    return explain(t.wrongCount);
                }
                if (count === 2) return forward();
                log("wait");
                explain(t.awaiting);
            });
        }
        button(foot, "refresh", t.retryResult, async () => {
            const actual = await status();
            if (!same()) return;
            if (!actual.active || actual.selected !== 2 || actual.post !== state.post ||
                actual.version !== state.version) return failure("conflict");
            anchor.textContent = t.status + " " + actual.applied + " / " + actual.selected;
            explain(actual.applied < actual.selected ? t.awaiting : "");
        });
        spotlight(anchor);
    }

    function restore(ctx) {
        const {form, anchor, snapshot, t, button, message, foot, run, forward, spotlight,
               listen, attempt, log, timer, find, failure} = ctx;
        const save = find("[data-editor-save]");
        function confirm() {
            const model = snapshot();
            if (!model.state.text.trim() || form.querySelector("textarea[name=short_description]").value !== model.state.text) {
                return failure("conflict");
            }
            if (!model.dirty && model.state.revision) return run(forward);
            save.closest("details").open = true;
            message.textContent = t.verify;
            listen(save, "click", () => {
                attempt();
                let polls = 0;
                function check() {
                    const value = snapshot();
                    if (value.failed || ++polls > 120) return failure("offline");
                    if (!value.busy && !value.dirty && value.state.revision) return forward();
                    timer(check, 150);
                }
                timer(check, 100);
            });
            spotlight(save, [save]);
        }
        if (!anchor) {
            if (ctx.state.restored && !snapshot().dirty && snapshot().state.revision === ctx.state.revision) {
                return confirm();
            }
            message.textContent = t.practiceBack;
            button(foot, "continue", t.skip, () => ctx.go(ctx.locate("media"), "skip_step"), true);
            return spotlight(null, []);
        }
        listen(anchor, "click", attempt);
        listen(form, "practice-restored", () => {
            log("recover");
            confirm();
        });
        spotlight(anchor, [anchor]);
    }

    function start(ctx) {
        const {step, state, t, message, anchor, foot, button, spotlight, explain, attempt, forward, log} = ctx;
        if (step.chapter.id === "welcome") welcome(ctx);
        else if (step.chapter.id !== "delivery") return false;
        else if (step.check === "delivery" && state.lab) verify(ctx);
        else if (step.check === "restore") restore(ctx);
        else if (step.check === "offline") {
            button(foot, "sendAgain", t.offlineSend, () => {
                log("retry");
                explain(t.offlineTry);
            });
            button(foot, "keep", t.offlineKeep, () => {
                attempt();
                return forward();
            });
            spotlight(anchor);
        } else return false;
        return true;
    }
    window.TrainingBasics = { start };
})();
