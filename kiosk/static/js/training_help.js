(() => {
    let dispose;

    function guidance(step, control, options) {
        if (["click", "type", "crop", "slide", "drag", "pick"].includes(step.gesture)) return step.gesture;
        if (step.check === "zoom") return "crop";
        if (step.check === "timeline") return "drag";
        if (["sequence", "targets", "customize"].includes(step.check)) return step.check;
        if (control.matches("input[type=range]")) return "slide";
        if (control.matches("input[type=number]")) return "number";
        if (control.matches("textarea,input:not([type]),input[type=text],input[type=search]")) return "type";
        if (control.matches("[data-crop-stage]")) return "crop";
        if (["photo", "sound", "second"].includes(step.check)) return "pick";
        if (options.length > 1) return "compare";
        return "click";
    }

    function watch({ card, anchor, targets, step, signal, log }) {
        dispose?.();
        const button = card.querySelector("[data-primary],[data-command=next],[data-command=prepare],[data-command=example]");
        const options = targets.filter(node => node?.getClientRects().length);
        const target = step.check === "customize" ? card.querySelector("[data-command=more]") :
            options.find(node => node.matches("[data-crop-stage]")) || options[0] || button || anchor;
        if (!target || signal.aborted) return;
        const controller = new AbortController();
        const prefs = window.TrainingSettings;
        const labels = prefs.labels;
        const gesture = guidance(step, target, options);
        const text = document.createElement("p");
        text.dataset.guidance = "";
        text.setAttribute("role", "status");
        const play = document.createElement("button");
        play.setAttribute("type", "button");
        play.dataset.command = "demo";
        play.textContent = labels.demo;
        let level = 0;
        let timeout;
        let end;
        let cursor;

        function stopDemo() {
            clearTimeout(end);
            cursor?.remove();
            cursor = null;
        }

        function demo() {
            stopDemo();
            const focus = gesture === "compare" && anchor ? anchor :
                gesture === "customize" && card.dataset.settingsPrompt === "settings" ?
                    card.querySelector("[data-command=settings]") :
                    gesture === "targets" ? options.find(node => !node.checked) || target : target;
            const rect = focus.getBoundingClientRect();
            const marker = document.createElement("div");
            marker.className = "training-gesture";
            marker.setAttribute("aria-hidden", "true");
            marker.dataset.motion = gesture;
            marker.toggleAttribute("data-animate", prefs.value.motion);
            const offset = ["slide", "drag"].includes(gesture) ? Math.min(24, rect.width / 3) : 0;
            marker.style.left = rect.left + rect.width / 2 - offset + "px";
            marker.style.top = rect.top + (gesture === "compare" ? 14 : rect.height / 2) + "px";
            card.closest(".driver-popover").after(marker);
            cursor = marker;
            play.textContent = labels.again;
            log("demonstration");
            end = setTimeout(stopDemo, 3400);
        }

        function schedule() {
            clearTimeout(timeout);
            if (level < 3) timeout = setTimeout(advance, prefs.value.delay * 1000);
        }

        function advance() {
            if (!card.isConnected || !target.isConnected) return;
            if (prefs.isOpen || document.hidden || !card.querySelector("[data-note]")?.hidden ||
                step.check === "text" && target.value?.trim()) return;
            level++;
            if (level === 1) {
                text.textContent = labels.help;
                card.querySelector("footer").before(text);
                TrainingSpotlight.hint("first");
            } else if (level === 2) {
                text.textContent = step.help || labels[gesture];
                TrainingSpotlight.hint("direction");
            } else {
                text.after(play);
            }
            log("hint");
            schedule();
        }

        function cleanup() {
            clearTimeout(timeout);
            stopDemo();
            controller.abort();
            text.remove();
            play.remove();
            signal.removeEventListener("abort", cleanup);
            dispose = null;
        }

        dispose = cleanup;
        signal.addEventListener("abort", cleanup, { once: true });
        const listeners = { signal: controller.signal, capture: true };
        for (const event of ["pointerdown", "keydown", "input", "visibilitychange", "training-settings-closed"]) {
            window.addEventListener(event, schedule, listeners);
        }
        for (const event of ["scroll", "resize"]) window.addEventListener(event, stopDemo, listeners);
        play.addEventListener("click", demo, listeners);
        schedule();
    }

    window.TrainingHelp = { watch };
})();
