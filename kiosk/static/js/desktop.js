(() => {
    const byId = id => document.getElementById(id);
    const text = JSON.parse(byId("desktop-data").textContent);
    const headers = { "X-Axis": document.querySelector("meta[name=axis]").content };
    const field = id => byId(id).value;
    const checked = id => byId(id).checked;
    const set = (id, value) => {
        if (byId(id).textContent !== value) byId(id).textContent = value;
    };
    const show = (id, active) => { byId(id).hidden = !active; };
    const make = (tag, value, style) => {
        const node = document.createElement(tag);
        node.textContent = value;
        if (style) node.className = style;
        return node;
    };
    const action = name => document.querySelector('[data-action="' + name + '"]');
    const chosen = site => ["combined", "server"].includes(site);
    const body = ["home", "pending", "setup", "utility", "lessons"];
    const draftFields = ["siteName", "showHere", "mode", "lan", "address", "username", "port", "volume",
        "portable", "host", "remotePort", "serverStartup", "clientStartup"];
    let state, timer, error, role, previousForm, previousStatus, previousServers, previousAddresses, suggested;
    let requesting = false;
    let searching = false;
    let courseOpen = false;
    let changing = false;
    let offline = false;
    let reading;
    let generation = 0;

    function busy() {
        const waiting = requesting || Boolean(state?.busy);
        const progress = byId("progress");
        const percent = state?.progress;
        if (typeof percent === "number") progress.value = percent;
        else progress.removeAttribute("value");
        const notice = error || (offline ? text.offlineUI : "") || state?.notice || (waiting ? text.busy : "");
        show("toast", notice || waiting || typeof percent === "number");
        set("notice", notice);
        show("refresh", offline);
        show("progress", waiting || typeof percent === "number");
        byId("shell").setAttribute("aria-busy", String(waiting));
        for (const id of ["setup", "pending", "home", "utility", "quit", "language", "guide"]) {
            if (!courseOpen) byId(id).inert = waiting;
        }
    }

    async function read() {
        if (requesting || changing) return;
        const id = ++generation;
        reading?.abort();
        reading = new AbortController();
        const cutoff = setTimeout(() => reading?.abort(), 8000);
        clearTimeout(timer);
        try {
            const response = await fetch("/state", { headers, signal: reading.signal, cache: "no-store" });
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (data.ok === false || typeof data.configured !== "boolean") throw new Error();
            if (generation !== id) return;
            offline = false;
            const initial = !state;
            if (data.web !== state?.web) {
                const style = document.querySelector('link[href^="/presentation.css"]');
                if (style) style.href = "/presentation.css?v=" + encodeURIComponent(data.web || "");
            }
            state = data;
            if (initial) initialize();
            render();
        } catch {
            if (generation !== id) return;
            offline = true;
            busy();
        } finally {
            clearTimeout(cutoff);
            if (generation === id) timer = setTimeout(read, offline ? 5000 : state.busy ? 450 : 1500);
        }
    }

    async function dispatch(name, params = {}) {
        const lesson = name === "lesson";
        if (!lesson && (requesting || changing || state?.busy || courseOpen && name !== "course")) return false;
        if (!lesson) {
            requesting = true;
            error = "";
            generation++;
            reading?.abort();
            clearTimeout(timer);
            busy();
        }
        try {
            const response = await fetch("/action", {
                method: "POST",
                headers: { ...headers, "Content-Type": "application/json" },
                body: JSON.stringify({ ...params, action: name }),
                signal: AbortSignal.timeout(15000),
            });
            const result = await response.json();
            if (!response.ok || !result.ok) {
                error = result.error || text.error;
                return false;
            }
            return true;
        } catch {
            error = text.offlineUI;
            return false;
        } finally {
            if (!lesson) {
                requesting = false;
                await read();
            } else if (error) busy();
        }
    }

    function choose(value) {
        role = value;
        byId("showHere").checked = role === "combined";
        byId("portable").checked = role === "portable";
        byId("password").value = "";
        searching = false;
        render();
    }

    function restoreDraft() {
        let saved;
        try {
            saved = JSON.parse(sessionStorage.getItem("setup-fields"));
            sessionStorage.removeItem("setup-fields");
        } catch {}
        if (!saved || state.configured || !["", "server", "display", "combined", "portable"].includes(saved.role)) return;
        role = state.portableOnly ? "portable" : saved.role;
        for (const name of draftFields) {
            const input = byId(name);
            if (input.type === "checkbox") input.checked = Boolean(saved[name]);
            else input.value = saved[name] || "";
        }
        byId("advanced").open = saved.advanced;
        byId("manual").open = saved.manual;
    }

    async function language() {
        const value = field("language");
        if (!state.configured) {
            const values = { role, advanced: byId("advanced").open, manual: byId("manual").open };
            for (const key of draftFields) {
                values[key] = byId(key).type === "checkbox" ? checked(key) : field(key);
            }
            try { sessionStorage.setItem("setup-fields", JSON.stringify(values)); } catch {}
        }
        if (await dispatch("language", { language: value })) {
            changing = true;
            location.reload();
        } else {
            byId("language").value = document.documentElement.lang;
            try { sessionStorage.removeItem("setup-fields"); } catch {}
        }
    }

    function addresses() {
        const available = (state.addresses || []).filter(host => host !== "127.0.0.1");
        const key = JSON.stringify(available);
        if (key !== previousAddresses) {
            const old = field("address");
            const list = available.map(host => new Option(host, host));
            if (list.length > 1 || old && !available.includes(old)) list.unshift(new Option(text.address, ""));
            byId("address").replaceChildren(...list);
            if (available.includes(old)) byId("address").value = old;
            previousAddresses = key;
        }
        show("missing", checked("lan") && !available.length);
        show("localOnly", !checked("lan"));
        show("address", checked("lan") && available.length);
        byId("address").disabled = !checked("lan");
        byId("saveSite").disabled = checked("lan") && !available.length;
    }

    function initialize() {
        role = state.portableOnly ? "portable" : state.role || "";
        suggested = state.port || 5443;
        byId("port").value = suggested;
        byId("showHere").checked = role === "combined";
        byId("portable").checked = role === "portable";
        byId("host").value = state.host && !chosen(role) ? state.host : "";
        addresses();
        restoreDraft();
        byId("volume").nextElementSibling.value = field("volume") + "%";
        byId("portable").disabled = Boolean(state.portableOnly);
        window.DesktopTraining.initialize(state.training);
    }

    function setup() {
        const local = chosen(role);
        set("setupHeading", !role ? text.welcome : local ? text.create : text.join);
        show("changeRole", role && !state.portableOnly);
        show("choices", !role);
        show("local", local);
        show("remote", role && !local);
        show("tourOffer", !window.DesktopTraining.dismissed);
        show("mode", checked("showHere"));
        show("loudness", checked("showHere"));
        show("portableHint", role === "portable");
        if (local) {
            addresses();
            if (state.port && suggested !== state.port) {
                suggested = state.port;
                byId("port").value = suggested;
            }
            show("portTaken", suggested !== 5443 && Number(field("port")) === suggested);
            byId("portTaken").querySelector("strong").textContent = suggested;
        }
        if (role && !local) {
            if (!searching && !state.busy && !requesting) {
                searching = true;
                queueMicrotask(() => dispatch("discover"));
            }
            const list = state.servers || [];
            const key = JSON.stringify([list, state.busy]);
            if (key === previousServers) return;
            previousServers = key;
            const entries = list.map(({ host, port, name }) => {
                const entry = make("div", "", "row spread");
                const details = make("div", "");
                details.append(make("strong", name), make("p", host + " · " + port, "muted"));
                const button = make("button", text.connect, list.length === 1 ? "primary" : "");
                button.addEventListener("click", () => connect(host, port));
                entry.append(details, button);
                return entry;
            });
            if (!entries.length) entries.push(make("p", state.busy ? text.discovering : text.noSites, "muted"));
            byId("servers").replaceChildren(...entries);
        }
    }

    function connect(host, port) {
        return dispatch("configure", { language: field("language"), role, host, port,
            startup: role !== "portable" && checked("clientStartup") });
    }

    function pending() {
        const ticket = state.pending;
        const left = Math.max(0, Math.floor(ticket.remaining));
        set("target", ticket.name);
        set("code", ticket.code);
        set("verification", ticket.verification.replace(/\s/g, "").match(/.{1,4}/g)?.join(" ") || "");
        set("remaining", left ? Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") : text.expired);
        for (const key of ["confirm", "show_qr", "enter_invitation"]) action(key).disabled = !left;
    }

    function dashboard() {
        const local = chosen(role);
        const display = role !== "server";
        const status = [];
        if (local) status.push([text.connection, state.server ? text.running : text.unavailable, state.server]);
        if (display) {
            status.push([text.here, state.playback ? text.showing : text.closed, state.playback]);
            status.push([text.sync, state.synced ? text.synced : text.waiting, state.synced]);
        }
        if (state.updates) status.push([text.pages_update, state.updates]);
        const key = JSON.stringify([status, state.diagnostics]);
        if (previousStatus !== key) {
            previousStatus = key;
            byId("metrics").replaceChildren(...status.map(([label, value, ok]) => {
                const row = make("div", "");
                if (ok !== undefined) row.dataset.ok = ok;
                row.append(make("span", label, "muted"), make("strong", value));
                return row;
            }));
            byId("technical").replaceChildren(...(state.diagnostics || []).map(line => make("li", line)));
        }
        set("siteTitle", state.name || text[role]);
        action("manage").querySelector("span").textContent = local && state.empty ? text.first : text.posts;
        action("manage").hidden = !local && !state.registered;
        action("manage").classList.toggle("primary", local);
        action("open").classList.toggle("primary", !local);
        action("open").hidden = !display || !state.registered;
        action("register").hidden = local || state.registered;
        for (const name of ["pending", "updates", "invitation", "rotate"]) action(name).hidden = !local;
        action("software").hidden = local || !state.registered;
        action("connection").hidden = local || !state.registered;
        for (const tab of ["settings", "service"]) {
            document.querySelector('[data-tab="' + tab + '"]').hidden = !local && !state.registered;
        }
        show("siteNetwork", local);
        set("hostInfo", (state.host || "") + " · " + state.port);
        set("discovery", state.discovery ? text.disable_discovery : text.announce);
        show("discovery", state.host && state.host !== "127.0.0.1");
        show("repairNow", local && !state.server || display && state.registered && !state.playback);
        byId("startup").checked = Boolean(state.startup);
    }

    function render() {
        if (state.configured) role = state.role;
        if (state.form && courseOpen) window.DesktopTraining.stop();
        const section = state.form ? "utility" : courseOpen ? "lessons"
            : state.pending ? "pending" : state.configured ? "home" : "setup";
        for (const item of body) show(item, item === section);
        set("role", text[role] || text.setup);
        set("version", "SCREEN AXIS · " + (state.version || ""));
        show("locale", !state.form && !courseOpen);
        show("guide", !state.form && !courseOpen);
        show("quit", !state.form && !courseOpen);
        show("hideNote", state.configured);
        for (const control of document.querySelectorAll("[data-startup]")) {
            control.hidden = !state.autostartAvailable || role === "portable";
        }
        if (section === "setup") setup();
        if (section === "home") dashboard();
        if (section === "pending") pending();
        const signature = JSON.stringify(state.form);
        if (signature !== previousForm) {
            previousForm = signature;
            document.dispatchEvent(new CustomEvent("axis-form", { detail: state.form }));
        }
        busy();
    }

    byId("language").addEventListener("change", language);
    byId("refresh").addEventListener("click", read);
    byId("changeRole").addEventListener("click", () => choose(""));
    byId("create").addEventListener("click", () => choose("combined"));
    byId("join").addEventListener("click", () => choose("display"));
    byId("showHere").addEventListener("change", () => { role = checked("showHere") ? "combined" : "server"; render(); });
    byId("portable").addEventListener("change", () => { role = checked("portable") ? "portable" : "display"; render(); });
    byId("lan").addEventListener("change", addresses);
    byId("volume").addEventListener("input", event => { event.target.nextElementSibling.value = field("volume") + "%"; });
    byId("startup").addEventListener("change", () => dispatch("startup", { enabled: checked("startup") }));
    byId("discovery").addEventListener("click", () => dispatch("discovery", { enabled: !state.discovery }));
    byId("local").addEventListener("submit", event => {
        event.preventDefault();
        if (requesting || courseOpen || state.busy) return;
        const password = field("password");
        byId("password").value = "";
        dispatch("configure", { role, language: field("language"), name: field("siteName").trim(),
            host: checked("lan") ? field("address") : "127.0.0.1", port: Number(field("port")),
            username: field("username").trim(), password, mode: field("mode"),
            volume: Number(field("volume")), startup: checked("serverStartup") });
    });
    byId("pair").addEventListener("submit", event => {
        event.preventDefault();
        connect(field("host").trim(), Number(field("remotePort")));
    });
    for (const node of document.querySelectorAll("#shell [data-action]")) {
        node.addEventListener("click", () => dispatch(node.dataset.action));
    }
    const tabs = [...document.querySelectorAll("[data-tab]")];
    for (const button of tabs) {
        button.setAttribute("aria-expanded", "false");
        button.setAttribute("aria-controls", button.dataset.tab);
        button.addEventListener("click", () => {
            const visible = byId(button.dataset.tab).hidden;
            for (const tab of tabs) {
                show(tab.dataset.tab, visible && button === tab);
                tab.setAttribute("aria-expanded", String(visible && button === tab));
            }
            if (visible) byId(button.dataset.tab).scrollIntoView({ block: "nearest" });
        });
    }
    byId("quit").addEventListener("click", () => {
        if (!state.configured) return dispatch("exit");
        set("consequences", chosen(role) ? text.exitServer : text.exitDisplay);
        byId("confirmExit").showModal();
    });
    byId("stay").addEventListener("click", () => byId("confirmExit").close());
    byId("stop").addEventListener("click", () => {
        byId("confirmExit").close();
        dispatch("exit");
    });
    window.axisAction = dispatch;
    window.Desktop = {
        byId, make, text, show, get state() { return state; },
        course(active) { courseOpen = active; render(); },
    };
    document.addEventListener("DOMContentLoaded", read, { once: true });
})();
