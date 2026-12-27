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
                    "script, style, link, template, .driver-layer, .driver-overlay, .driver-live-region, #driver-dummy-element, dialog.training-settings, .training-ring"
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
        const settings = document.querySelector("dialog.training-settings");
        const permits = target => target instanceof Node && (settings?.open
            ? settings.contains(target) : allowed.some(node => node.contains(target)));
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
            if (settings?.open) {
                if (!permits(event.target)) block(event);
                return;
            }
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
                (settings?.open ? settings : panel).focus({ preventScroll: true });
            }
        });
    }

    function fit({ wrapper }, anchor, targets, prefs) {
        const viewport = window.visualViewport;
        const x = viewport?.offsetLeft || 0;
        const y = viewport?.offsetTop || 0;
        const width = viewport?.width || innerWidth;
        const height = viewport?.height || innerHeight;
        const margin = 8;
        const gap = (prefs.outline ? prefs.padding + prefs.width : 4) + (prefs.arrow ? 13 : 5);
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
            return;
        }
        const side = rect && (box.right + gap <= rect.left || box.left >= rect.right + gap);
        const natural = Math.min(max, Math.max(box.height, wrapper.scrollHeight));
        const bottom = box.top + natural;
        const distance = rect && Math.hypot(Math.max(box.left - rect.right, rect.left - box.right, 0),
            Math.max(box.top - rect.bottom, rect.top - bottom, 0));
        const compact = width < 680 || box.left < x || box.top < y || bottom > y + height
            || box.right > x + width || distance > gap + 4
            || (!side && rect && box.top < rect.bottom + gap && bottom + gap > rect.top);
        if (!compact) {
            wrapper.style.maxHeight = max + "px";
            return;
        }
        const focus = targets.find(node => node.contains(document.activeElement)) || targets.find(visible);
        const area = rect && rect.height > height / 2 && focus ? focus.getBoundingClientRect() : rect;
        const below = area && area.top + area.height / 2 < y + height / 2;
        const available = !area ? max : (below ? y + height - area.bottom : area.top - y) - gap - margin;
        if (rect && available < natural) {
            const left = rect.left - x - gap - margin;
            const right = x + width - rect.right - gap - margin;
            const space = Math.floor(Math.max(left, right));
            if (space >= 248) {
                wrapper.style.maxWidth = Math.min(space, width - 2 * margin) + "px";
                wrapper.style.maxHeight = max + "px";
                const panel = wrapper.getBoundingClientRect();
                const center = area.top + (area.height - panel.height) / 2;
                Object.assign(wrapper.style, {
                    left: (left > right ? rect.left - gap - panel.width : rect.right + gap) + "px",
                    top: Math.max(y + margin, Math.min(center, y + height - margin - panel.height)) + "px",
                    right: "auto", bottom: "auto",
                });
                return;
            }
        }
        const limit = Math.min(max, Math.max(92, available));
        wrapper.style.maxHeight = Math.floor(limit) + "px";
        const panel = wrapper.getBoundingClientRect();
        const center = area ? area.left + area.width / 2 : x + width / 2;
        const top = !area ? y + (height - panel.height) / 2
            : below ? area.bottom + gap : area.top - gap - panel.height;
        Object.assign(wrapper.style, {
            left: Math.max(x + margin, Math.min(center - panel.width / 2, x + width - margin - panel.width)) + "px",
            top: Math.max(y + margin, Math.min(top, y + height - margin - panel.height)) + "px",
            right: "auto", bottom: "auto",
        });
    }

    function point({ wrapper, arrow }, rect, enabled) {
        arrow.hidden = true;
        if (!rect || !enabled) return;
        const box = wrapper.getBoundingClientRect();
        const clamp = (x, low, high) => Math.min(high, Math.max(low, x));
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        let x = clamp(cx, box.left + 20, box.right - 20);
        let y = clamp(cy, box.top + 20, box.bottom - 20);
        if (rect.left >= box.right + 8) x = box.right - 1;
        else if (rect.right <= box.left - 8) x = box.left + 1;
        else if (rect.top >= box.bottom + 8) y = box.bottom - 1;
        else if (rect.bottom <= box.top - 8) y = box.top + 1;
        else return;
        arrow.style.setProperty("--point-x", x + "px");
        arrow.style.setProperty("--point-y", y - 9 + "px");
        arrow.style.setProperty("--direction", Math.atan2(cy - y, cx - x) + "rad");
        arrow.hidden = false;
    }

    function overlay(prefs) {
        const padding = prefs.outline ? prefs.padding : 4;
        return {
            overlayColor: "#141f31", overlayOpacity: prefs.dim ? prefs.opacity / 100 : 0,
            stagePadding: padding, stageRadius: 12, popoverOffset: 13 + (prefs.outline ? prefs.width : 0),
        };
    }

    function show({ targets = [], anchor = null, card, onLost, onExit, pending = () => false }) {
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
        let scope, observer, sizes, lost, panel, driver, settled;
        let prefs = window.TrainingSettings?.value || {
            dim: true, opacity: 55, outline: true, padding: 5, width: 3, arrow: true,
        };
        const ring = document.createElement("div");
        ring.className = "training-ring";
        ring.setAttribute("aria-hidden", "true");
        function position(popover) {
            fit(popover, anchor, targets, prefs);
            const rect = anchor?.getBoundingClientRect();
            if (rect) {
                Object.assign(ring.style, {
                    left: rect.left + "px", top: rect.top + "px",
                    width: rect.width + "px", height: rect.height + "px",
                });
                if (ring.parentElement !== panel.parentElement) panel.before(ring);
            }
            point(popover, rect, prefs.arrow || panel.dataset.help === "direction");
        }
        function synchronize() {
            cancelAnimationFrame(settled);
            settled = requestAnimationFrame(() => {
                if (active !== cleanup || !panel.isConnected) return;
                if (crop?.open && anchor.matches("button")) {
                    const box = crop.getBoundingClientRect();
                    const target = anchor.getBoundingClientRect();
                    const edge = prefs.padding + prefs.width + 3;
                    if (target.bottom > box.bottom - edge) crop.scrollTop += target.bottom - box.bottom + edge;
                    else if (target.top < box.top + edge) crop.scrollTop -= box.top + edge - target.top;
                }
                driver.refresh();
            });
        }
        function style() {
            window.TrainingSettings?.render(panel, prefs);
            window.TrainingSettings?.render(ring, prefs);
        }
        cleanup.preview = next => {
            prefs = next;
            style();
            const options = overlay(prefs);
            driver.setConfig({ ...driver.getConfig(), ...options });
            const path = document.querySelector(".driver-overlay path");
            if (path) path.style.opacity = String(options.overlayOpacity);
            driver.refresh();
        };
        cleanup.hint = level => {
            panel.dataset.help = ring.dataset.help = level;
            driver.refresh();
        };
        function cleanup() {
            if (active !== cleanup) return;
            active = null;
            observer?.disconnect();
            sizes?.disconnect();
            cancelAnimationFrame(settled);
            clearTimeout(lost);
            for (const remove of listeners) remove();
            scope?.restore();
            ring.remove();
            driver?.destroy();
            crop?.removeAttribute("data-training-crop");
            if (previous?.isConnected && previous !== document.body) previous.focus({ preventScroll: true });
            restoreScroll();
        }
        function check() {
            if (window.TrainingSettings?.isOpen) {
                clearTimeout(lost);
                lost = null;
                return;
            }
            const missing = !card.isConnected || (anchor && !visible(anchor)) ||
                targets.some(node => !node.isConnected) ||
                [...document.querySelectorAll("dialog[open]")].some(dialog => !dialog.contains(panel));
            if (missing) {
                if (!lost) lost = setTimeout(() => {
                    if (pending() || window.TrainingSettings?.isOpen) {
                        lost = null;
                        check();
                        return;
                    }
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
                ...overlay(prefs), popoverClass: "training-spotlight", showButtons: [],
                onPopoverRender({ wrapper, description, arrow }) {
                    panel = wrapper;
                    panel.toggleAttribute("data-crop-guide", Boolean(crop));
                    panel.tabIndex = -1;
                    panel.removeAttribute("aria-labelledby");
                    panel.setAttribute("aria-label", card.getAttribute("aria-label") || card.innerText.split("\n")[0]);
                    panel.replaceChildren(arrow, description);
                    description.replaceChildren(card);
                    description.style.display = "block";
                    style();
                },
                onPopoverPositioned: position,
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
            listen(window, "training-settings-closed", check);
            observer = new MutationObserver(check);
            observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "open"] });
            if (window.ResizeObserver) {
                sizes = new ResizeObserver(() => { check(); synchronize(); });
                sizes.observe(card);
                sizes.observe(document.documentElement);
                if (anchor) {
                    sizes.observe(anchor);
                    if (anchor.parentElement) sizes.observe(anchor.parentElement);
                    const dialog = anchor.closest("dialog");
                    if (dialog) sizes.observe(dialog);
                }
            }
            listen(window, "resize", synchronize);
            if (window.visualViewport) {
                listen(visualViewport, "resize", synchronize);
                listen(visualViewport, "scroll", synchronize);
            }
            synchronize();
            listen(window, "pagehide", cleanup);
            return cleanup;
        } catch (error) {
            cleanup();
            throw error;
        }
    }
    window.TrainingSpotlight = { show, preview: prefs => active?.preview(prefs), hint: level => active?.hint(level) };
})();
