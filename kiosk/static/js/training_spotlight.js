(() => {
    const controls = 'button, input, select, textarea, a[href], summary, [tabindex], [contenteditable="true"]';
    const visible = node => node.isConnected && node.getClientRects().length && getComputedStyle(node).visibility === "visible";
    let active;

    function scrollSnapshot(nodes) {
        const offsets = new Map();
        for (let node of nodes) {
            for (; node; node = node.parentElement) {
                if (!offsets.has(node)) offsets.set(node, [node.scrollLeft, node.scrollTop]);
            }
        }
        return () => {
            for (const [node, [left, top]] of offsets) {
                if (node.isConnected && (node.scrollTop !== top || node.scrollLeft !== left)) {
                    node.scrollTo({ left, top, behavior: "instant" });
                }
            }
        };
    }

    function isolation(allowed) {
        const changed = new Map();
        const native = "inert" in HTMLElement.prototype;

        function change(node, name, value) {
            if (node.getAttribute(name) === value) return;
            if (!changed.has(node)) changed.set(node, new Map());
            const attributes = changed.get(node);
            if (!attributes.has(name)) attributes.set(name, { old: node.getAttribute(name), value });
            node.setAttribute(name, value);
        }

        function restrict(parent) {
            for (const item of parent.children) {
                if (allowed.includes(item) || item.matches(
                    "script, style, link, template, .driver-layer, .driver-overlay, .driver-live-region, #driver-dummy-element"
                )) continue;
                if (allowed.some(node => item.contains(node))) {
                    restrict(item);
                } else {
                    change(item, "data-training-blocked", "");
                    if (native) {
                        change(item, "inert", "");
                    } else {
                        change(item, "aria-hidden", "true");
                        if (item.matches(controls)) change(item, "tabindex", "-1");
                        for (const node of item.querySelectorAll(controls)) change(node, "tabindex", "-1");
                    }
                }
            }
        }

        return {
            apply: () => restrict(document.body),
            restore() {
                for (const [item, attributes] of changed) {
                    for (const [name, { old, value }] of attributes) {
                        if (item.getAttribute(name) !== value) continue;
                        if (old === null) item.removeAttribute(name);
                        else item.setAttribute(name, old);
                    }
                }
                changed.clear();
            },
        };
    }

    function inputGuard(allowed, panel, onExit, listen) {
        const permits = target => target instanceof Node && allowed.some(node => node.contains(target));
        function tabStops() {
            const nodes = allowed.flatMap(node => [node, ...node.querySelectorAll(controls)]);
            return [...new Set(nodes)].filter(node => node.tabIndex >= 0 && !node.matches(":disabled")
                && !node.closest("[inert]") && visible(node));
        }

        function block(event) {
            event.stopImmediatePropagation();
            if (event.cancelable && !event.type.startsWith("touch")) event.preventDefault();
        }

        function key(event) {
            const down = event.type === "keydown";
            if (event.key === "Escape" && down && !event.isComposing && !event.repeat) {
                block(event);
                onExit();
            } else if (event.key === "Tab" && !event.altKey && !event.ctrlKey && !event.metaKey && down) {
                block(event);
                const list = tabStops();
                const index = list.indexOf(document.activeElement);
                const next = event.shiftKey ? (index <= 0 ? list.length - 1 : index - 1) : (index + 1) % list.length;
                (list[next] || panel).focus();
            } else if (!permits(event.target) || !event.target.closest("[data-crop-stage]")) {
                event.stopImmediatePropagation();
                if (["Enter", " "].includes(event.key) && !event.isComposing
                        && (!permits(event.target) || (event.repeat && !event.target.matches("input,textarea")))) {
                    event.preventDefault();
                }
            }
        }

        for (const type of ["keydown", "keypress", "keyup"]) listen(window, type, key);
        for (const type of ["pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend",
            "click", "dblclick", "auxclick", "contextmenu", "dragstart", "drop", "beforeinput", "input", "change"]) {
            listen(window, type, event => {
                if (!permits(event.target) || (event.type === "click" && event.detail > 1
                        && !event.target.closest("input:not([type=checkbox],[type=radio]),textarea"))) block(event);
            });
        }
        listen(window, "submit", event => {
            if (!permits(event.submitter) || event.submitter.form !== event.target) block(event);
        });
        listen(window, "focusin", event => {
            if (!permits(event.target)) {
                event.stopImmediatePropagation();
                panel.focus({ preventScroll: true });
            }
        });
    }

    function fit({ wrapper, arrow }, anchor, targets) {
        const viewport = window.visualViewport;
        const x = viewport?.offsetLeft || 0;
        const y = viewport?.offsetTop || 0;
        const width = viewport?.width || innerWidth;
        const height = viewport?.height || innerHeight;
        const margin = 8;
        const max = height - 2 * margin;
        wrapper.style.maxWidth = Math.max(1, width - 2 * margin) + "px";
        const box = wrapper.getBoundingClientRect();
        const rect = anchor?.getBoundingClientRect();
        const crop = anchor?.closest("[data-training-crop]");
        if (crop) {
            const space = crop.getBoundingClientRect().top - y - 2 * margin;
            Object.assign(wrapper.style, {
                maxHeight: Math.min(max, Math.max(82, space)) + "px",
                left: (x + (width - box.width) / 2) + "px", right: "auto",
                top: y + margin + "px", bottom: "auto",
            });
            arrow.hidden = true;
            return;
        }
        const side = rect && (box.right <= rect.left || box.left >= rect.right);
        const compact = width < 680 || box.left < x || box.top < y || box.bottom > y + height
            || box.right > x + width || (!side && rect && box.top < rect.bottom && box.bottom > rect.top);
        arrow.hidden = compact;
        if (!compact) {
            wrapper.style.maxHeight = max + "px";
            return;
        }
        const focus = targets.find(node => node.contains(document.activeElement)) || targets.find(visible);
        const area = rect && rect.height > height / 2 && focus ? focus.getBoundingClientRect() : rect;
        const below = area && area.top + area.height / 2 < y + height / 2;
        const available = !area ? max : (below ? y + height - area.bottom : area.top - y) - 2 * margin;
        const limit = Math.min(max, Math.max(92, available));
        wrapper.style.maxHeight = Math.floor(limit) + "px";
        const h = wrapper.getBoundingClientRect().height;
        Object.assign(wrapper.style, {
            left: (x + (width - box.width) / 2) + "px", right: "auto", bottom: "auto",
            top: (y + (!area ? (height - h) / 2 : below ? height - h - margin : margin)) + "px",
        });
    }

    function show({ targets = [], anchor = null, card, onLost, onExit }) {
        active?.();
        if (!window.driver?.js?.driver || (anchor && !visible(anchor)) || targets.some(node => !node.isConnected)) {
            throw new Error("training_unavailable");
        }
        const previous = document.activeElement;
        const restoreScroll = scrollSnapshot([document.documentElement, previous, anchor, ...targets]);
        const crop = anchor?.closest("[data-crop-dialog]");
        const labels = targets.flatMap(node => Array.from(node.labels || []))
            .filter(label => ![...label.querySelectorAll(controls)].some(control => !targets.includes(control)));
        const listeners = [];
        function listen(node, type, callback) {
            node.addEventListener(type, callback, { capture: true, passive: false });
            listeners.push(() => node.removeEventListener(type, callback, true));
        }
        let scope, observer, sizes, lost, panel, driver;
        function cleanup() {
            if (active !== cleanup) return;
            active = null;
            observer?.disconnect();
            sizes?.disconnect();
            clearTimeout(lost);
            for (const remove of listeners) remove();
            scope?.restore();
            driver?.destroy();
            crop?.removeAttribute("data-training-crop");
            if (previous?.isConnected && previous !== document.body) previous.focus({ preventScroll: true });
            restoreScroll();
        }
        function check() {
            const missing = !card.isConnected || (anchor && !visible(anchor)) ||
                targets.some(node => !node.isConnected) ||
                [...document.querySelectorAll("dialog[open]")].some(dialog => !dialog.contains(panel));
            if (missing) {
                if (!lost) lost = setTimeout(() => {
                    cleanup();
                    onLost();
                }, 500);
            } else {
                clearTimeout(lost);
                lost = null;
                scope.apply();
            }
        }

        active = cleanup;
        try {
            driver = window.driver.js.driver({
                animate: false, allowClose: false, allowKeyboardControl: false, focus: "none",
                overlayClickBehavior: "none", allowPageInteraction: true, scrollIntoView: false,
                overlayColor: "#202934", overlayOpacity: .62, stagePadding: 6, stageRadius: 9,
                popoverOffset: 10, popoverClass: "training-spotlight", showButtons: [],
                onPopoverRender({ wrapper, description, arrow }) {
                    panel = wrapper;
                    panel.tabIndex = -1;
                    panel.removeAttribute("aria-labelledby");
                    panel.setAttribute("aria-label", card.getAttribute("aria-label") || card.innerText.split("\n")[0]);
                    panel.replaceChildren(arrow, description);
                    description.replaceChildren(card);
                    description.style.display = "block";
                },
                onPopoverPositioned: popover => fit(popover, anchor, targets),
                steps: [{ element: anchor || undefined, popover: { side: "right", align: "center" } }],
            });
            crop?.setAttribute("data-training-crop", "");
            anchor?.scrollIntoView({ behavior: "instant", block: "center", inline: "nearest" });
            driver.drive();
            if (!panel) throw new Error("training_unavailable");
            anchor?.parentElement?.classList.remove("driver-active-element-parent-no-scroll");
            const allowed = [...targets, ...labels, panel];
            scope = isolation(allowed);
            inputGuard(allowed, panel, onExit, listen);
            if (!targets.includes(previous)) panel.focus({ preventScroll: true });
            check();
            observer = new MutationObserver(check);
            observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "open"] });
            const refresh = () => driver.refresh();
            if (window.ResizeObserver) {
                sizes = new ResizeObserver(() => { check(); refresh(); });
                sizes.observe(card);
                if (anchor) sizes.observe(anchor);
            }
            if (window.visualViewport) {
                listen(visualViewport, "resize", refresh);
                listen(visualViewport, "scroll", refresh);
            }
            listen(window, "pagehide", cleanup);
            return cleanup;
        } catch (error) {
            cleanup();
            throw error;
        }
    }
    window.TrainingSpotlight = { show };
})();
