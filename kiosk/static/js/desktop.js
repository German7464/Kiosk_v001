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
    let setupEdited = false;
    let changing = false;
    let offline = false;
    let exercise = null;
    let formError = null;
    let lastFailure = "";
    let dismissedSetupNotice = "";
    let firstScreen = null;
    let activeAction = "";
    let reading;
    let generation = 0;

    const checkResult = value => value === text.storage_checked || value === text.site_checked;
    const noticeText = () => state?.notice === dismissedSetupNotice && !state?.configured && !state?.trial && !state?.form
        ? "" : state?.notice || "";

    function busy() {
        if (exercise) return;
        const waiting = requesting || Boolean(state?.busy);
        const progress = byId("progress");
        const percent = state?.progress;
        if (typeof percent === "number") progress.value = percent;
        else progress.removeAttribute("value");
        const connecting = activeAction === "configure" && !chosen(role) && waiting;
        const inPanel = !byId("home").hidden && !byId("diagnostics").hidden && checkResult(state?.notice);
        const notice = error || (offline ? text.offlineUI : "") ||
            (connecting ? text.connectWait : waiting ? text.busy : inPanel ? "" : noticeText());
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
            if (exercise) {
                exercise.state = data;
                state.maximized = data.maximized;
                if (data.form) window.DesktopTraining.stop();
                return;
            }
            state = data;
            if (data.configured || data.busy || data.notice !== dismissedSetupNotice) dismissedSetupNotice = "";
            if (!state.busy) activeAction = "";
            if (!state.trial && error === text.checking_trial) error = "";
            DesktopPresentation.apply(data.presentation);
            if (initial) initialize();
            render();
        } catch {
            if (generation !== id) return;
            offline = true;
            busy();
        } finally {
            clearTimeout(cutoff);
            if (generation === id) timer = setTimeout(read, offline ? 5000 : state?.countdown != null ? 300 : state?.busy ? 450 : 1500);
        }
    }

    async function dispatch(name, params = {}) {
        const lesson = name === "lesson";
        if (exercise && !lesson) return false;
        if (state?.trial && (name === "manage" || name === "course")) return false;
        if (!lesson && (requesting || changing || state?.busy || courseOpen && name !== "course")) return false;
        if (!lesson) {
            if (name === "configure" || name === "discover") dismissedSetupNotice = "";
            activeAction = name;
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
                if (!lesson) error = result.error || text.error;
                return false;
            }
            return true;
        } catch {
            if (!lesson) error = text.offlineUI;
            return false;
        } finally {
            if (!lesson) {
                requesting = false;
                await read();
            } else if (error) busy();
        }
    }

    function choose(value) {
        if (courseOpen) return;
        if (!value && !state.trial) dismissedSetupNotice = state.notice;
        role = value;
        if (chosen(role)) byId("showHere").checked = role === "combined";
        byId("portable").checked = role === "portable";
        AxisPassword.reset(byId("local"), true);
        clearIssue();
        error = "";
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
        role = state.portableOnly ? "portable" : state.installed && saved.role === "portable" ? "display" : saved.role;
        for (const name of draftFields) {
            const input = byId(name);
            if (input.type === "checkbox") input.checked = Boolean(saved[name]);
            else input.value = saved[name] || "";
        }
        byId("advanced").open = saved.advanced;
        byId("manual").open = saved.manual;
        setupEdited = saved.edited === true;
    }

    async function language() {
        if (courseOpen) return;
        const value = field("language");
        if (!state.configured) {
            const values = { role, edited: setupEdited, advanced: byId("advanced").open, manual: byId("manual").open };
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
        const available = [...new Set(state.addresses || [])].filter(host => host && host !== "127.0.0.1");
        const key = JSON.stringify([available, state.networkLabels]);
        if (key !== previousAddresses) {
            const old = field("address");
            const list = available.map(host => new Option(state.networkLabels?.[host] || host, host));
            if (list.length > 1) list.unshift(new Option(text.pickNetwork, ""));
            byId("address").replaceChildren(...list);
            if (available.includes(old)) byId("address").value = old;
            if (formError?.input.id === "address") clearIssue();
            previousAddresses = key;
        }
        show("missing", checked("lan") && !available.length);
        show("localOnly", !checked("lan"));
        const network = checked("lan");
        const multiple = available.length > 1;
        show("networkChoice", network && available.length);
        show("pickAddress", network && multiple);
        show("selectedAddress", network && available.length === 1);
        set("selectedAddress", multiple || !network ? "" : state.networkLabels?.[available[0]] || available[0] || "");
        const guidance = multiple ? text.networkHelp : text.singleNetwork;
        const privateNetwork = network && available.length && !exercise;
        set("networkHelp", privateNetwork ? guidance + " " + text.network_private : guidance);
        byId("address").disabled = !network || !multiple;
        byId("saveSite").disabled = network && !available.length;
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
        byId("portable").disabled = Boolean(state.installed || state.portableOnly);
        show("portableRow", !state.installed && !state.portableOnly);
        window.DesktopTraining.initialize(state.training);
    }

    function setupSummary() {
        const options = checked("showHere")
            ? [text[field("mode")], text.volume + " " + field("volume") + "%"] : [text.server];
        options.push(checked("lan") ? text.networkAvailable : text.localOnly);
        if (state.autostartAvailable) options.push(checked("serverStartup") ? text.startupOn : text.startupOff);
        return options.join(" · ");
    }

    function summarizeSetup() {
        set("createHint", exercise ? text.safePractice : setupSummary());
    }

    function setup() {
        const local = chosen(role);
        set("setupHeading", !role ? text.welcome : local ? text.create : text.join);
        show("changeRole", role && !state.portableOnly);
        show("choices", !role);
        show("local", local);
        show("remote", role && !local);
        show("tourOffer", !courseOpen && !window.DesktopTraining.dismissed);
        show("displayOptions", checked("showHere"));
        byId("mode").disabled = byId("volume").disabled = !checked("showHere");
        summarizeSetup();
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
            if (!exercise && !searching && !state.busy && !requesting) {
                searching = true;
                queueMicrotask(() => {
                    if (searching && !courseOpen && !state.configured) dispatch("discover");
                });
            }
            const list = state.servers || [];
            const connecting = activeAction === "configure" && state.busy;
            show("offlineSetup", !exercise && !state.busy && (error || noticeText()) === text.offline);
            const key = JSON.stringify([list, state.busy, connecting, !!exercise]);
            if (key === previousServers) return;
            previousServers = key;
            const entries = list.map(({ host, port, name, lesson }) => {
                const entry = make("div", "", "row spread");
                const details = make("div", "");
                details.append(make("strong", name), make("p", host + " · " + port, "muted"));
                const button = make("button", text.connect, list.length === 1 ? "primary" : "");
                if (exercise && lesson) button.dataset.trainingId = lesson;
                button.addEventListener("click", () => connect(host, port));
                entry.append(details, button);
                return entry;
            });
            if (!entries.length && !connecting) entries.push(make("p", state.busy ? text.discovering : text.noSites, "muted"));
            byId("servers").replaceChildren(...entries);
        }
    }

    function connect(host, port) {
        if (courseOpen) return;
        return dispatch("configure", { language: field("language"), role, host, port,
            startup: role !== "portable" && checked("clientStartup") });
    }

    function groups(node, value) {
        if (node.dataset.value === value) return;
        node.dataset.value = value;
        const parts = value.replace(/\s/g, "").match(/.{1,4}/g) || [];
        node.replaceChildren(...parts.map(part => make("span", part)));
    }

    function pending() {
        const ticket = state.pending;
        const left = Math.max(0, Math.floor(ticket.remaining));
        set("target", ticket.name);
        set("code", ticket.code);
        groups(byId("verification"), ticket.verification);
        action("renew").hidden = !!left;
        action("confirm").hidden = !exercise;
        set("remaining", left ? Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") : text.expired);
        show("expiredHelp", !left);
        show("pendingCaption", !!left);
        for (const key of ["show_qr", "enter_invitation"]) action(key).disabled = !left;
    }

    function dashboard() {
        const local = chosen(role);
        const display = role !== "server";
        const status = [];
        const restricted = local && state.host === "127.0.0.1";
        if (local) {
            status.push([text.connection, state.server ? text.running : text.unavailable, state.server]);
            status.push([text.connections, !state.server ? text.unavailable : restricted ? text.localOnly : text.networkAvailable]);
        }
        const counting = state.countdown != null;
        const idle = state.waitingForPost || state.playbackPaused || counting;
        const countdown = text.countdown.replace("{seconds}", state.countdown);
        show("startTimer", counting);
        set("seconds", countdown);
        set("openLabel", counting ? text.startNow : state.playback ? text.returnShow : text.startShow);
        show("delayForm", display);
        if (byId("delay").dataset.saved !== String(state.delay)) {
            byId("delay").dataset.saved = String(state.delay);
            byId("delay").value = state.delay || 10;
        }
        show("noPosts", state.unassigned);
        show("offerPosts", state.newScreen);
        action("screens").hidden = !local || state.editorOpen;
        action("screens").disabled = !!state.trial;
        action("assign").disabled = !!state.trial || !!state.editorOpen;
        set("assignmentHint", state.editorOpen ? text.resumeEditor : text.offer);
        if (exercise) byId("moreTools").open = true;
        if (display) {
            const playback = counting ? text.readyToShow : state.playback ? text.showing : state.waitingForPost ? text.waitingForPost
                : state.playbackPaused ? text.pausedByUser : text.closed;
            status.push([text.here, playback, idle ? undefined : state.playback]);
            status.push([text.sync, state.synced ? text.synced : text.waiting, state.synced]);
        }
        show("firstShow", state.waitingForPost && (!state.unassigned || state.empty));
        if (state.updates) status.push([text.pages_update, state.updates]);
        const key = JSON.stringify([status, state.diagnostics]);
        set("checkScope", checkResult(state.notice) ? state.notice : text.checkScope);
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
        action("manage").querySelector("span").textContent = state.editorOpen ? text.returnEditor
            : local && state.empty ? text.first : text.posts;
        action("manage").hidden = !local && !state.registered;
        action("manage").disabled = Boolean(state.trial);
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
        action("logout").hidden = state.editorOpen || !state.signedIn;
        set("hostInfo", restricted ? text.localOnly : (state.host || "") + " · " + state.port);
        show("enableNetwork", restricted && state.server);
        set("discovery", state.discovery ? text.disable_discovery : text.announce);
        show("discovery", state.host && state.host !== "127.0.0.1");
        show("repairNow", local && !state.server || display && state.registered && !state.playback && !idle);
        byId("startup").checked = Boolean(state.startup);
    }

    function render() {
        if (state.configured) role = state.role;
        if (state.form && courseOpen) window.DesktopTraining.stop();
        const section = state.form ? "utility" : courseOpen && !exercise ? "lessons"
            : state.pending ? "pending" : state.configured ? "home" : "setup";
        for (const item of body) show(item, item === section);
        set("role", text[role] || text.setup);
        set("version", "SCREEN AXIS · " + (state.version || ""));
        show("locale", !state.form && !courseOpen);
        show("guide", !state.form && !courseOpen);
        show("practiceBanner", !!exercise);
        show("quit", !state.form && !courseOpen);
        show("hideNote", state.configured);
        for (const control of document.querySelectorAll("[data-startup]")) {
            control.hidden = !state.autostartAvailable || role === "portable";
        }
        if (section !== "home") action("logout").hidden = true;
        if (section === "setup") setup();
        if (section === "home") dashboard();
        if (section === "pending") pending();
        if (section === "lessons") {
            window.DesktopTraining.refreshEditor();
            show("openEditorHelp", !!state.editorOpen);
            set("editorCourseLabel", state.editorOpen ? text.returnEditor : text.firstCourse);
        }
        if (firstScreen !== section) {
            if (firstScreen === "setup" && !exercise) {
                AxisPassword.reset(byId("local"), true);
                clearIssue();
            }
            if (!exercise) window.scrollTo(0, 0);
            firstScreen = section;
        }
        const signature = JSON.stringify(state.form);
        if (signature !== previousForm) {
            previousForm = signature;
            document.dispatchEvent(new CustomEvent("axis-form", { detail: state.form }));
        }
        busy();
        if (!courseOpen && !state.busy && section === "setup") {
            const failure = error || noticeText();
            if (failure && failure !== lastFailure) {
                const fieldName = chosen(role) ? { [text.invalid_password]: "password", [text.invalid_name]: "siteName",
                    [text.invalid_credentials]: "password", [text.port_busy]: "port", [text.invalid_address]: "lan" }[failure]
                    : failure === text.invalid_address ? "host" : null;
                if (fieldName) issue(fieldName, failure);
            }
            lastFailure = failure;
        }
    }

    function clearIssue() {
        if (!formError) return;
        const { input, message, original, hint } = formError;
        message.remove();
        if (hint) hint.hidden = false;
        input.removeAttribute("aria-invalid");
        if (original) input.setAttribute("aria-describedby", original);
        else input.removeAttribute("aria-describedby");
        formError = null;
    }

    function issue(id, description) {
        clearIssue();
        const input = byId(id);
        if (id === "port") byId("advanced").open = true;
        if (["host", "remotePort"].includes(id)) byId("manual").open = true;
        const message = make("span", description, "fieldError");
        message.id = id + "Error";
        message.setAttribute("role", "alert");
        const original = input.getAttribute("aria-describedby");
        const descriptionNode = original && byId(original);
        const hint = descriptionNode && !descriptionNode.hidden && descriptionNode.textContent.trim() === description
            ? descriptionNode : null;
        if (hint) hint.hidden = true;
        input.setAttribute("aria-invalid", "true");
        input.setAttribute("aria-describedby", hint ? message.id : [original, message.id].filter(Boolean).join(" "));
        input.after(message);
        formError = { input, message, original, hint };
        input.focus();
        input.scrollIntoView({ block: "center" });
        return false;
    }

    function validPort(id) {
        const value = Number(field(id));
        return (Number.isInteger(value) && value >= 1 && value <= 65535) || issue(id, text.portHint);
    }

    function validSite() {
        if (!field("siteName").trim()) return issue("siteName", text.invalid_name);
        if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(field("username").trim())) return issue("username", text.loginHint);
        const value = field("password");
        if (!value.trim() || Array.from(value).length < 12 || Array.from(value).length > 128) {
            return issue("password", text.hintPassword);
        }
        if (checked("lan") && !field("address")) return issue("address", text.pickNetwork);
        return validPort("port");
    }

    for (const form of [byId("local"), byId("pair")]) {
        form.addEventListener("input", event => {
            if (event.target === formError?.input || event.target.id === "lan") clearIssue();
        });
    }

    byId("language").addEventListener("change", language);
    byId("refresh").addEventListener("click", read);
    byId("changeRole").addEventListener("click", () => choose(""));
    byId("create").addEventListener("click", () => choose(byId("showHere").dataset.changed && !checked("showHere") ? "server" : "combined"));
    byId("join").addEventListener("click", () => choose("display"));
    byId("showHere").addEventListener("change", () => {
        if (!exercise) byId("showHere").dataset.changed = "true";
        role = checked("showHere") ? "combined" : "server";
        render();
    });
    byId("portable").addEventListener("change", () => { role = checked("portable") ? "portable" : "display"; render(); });
    byId("lan").addEventListener("change", addresses);
    byId("local").addEventListener("input", summarizeSetup);
    byId("local").addEventListener("focusin", ({ target }) => {
        const submit = byId("siteSubmit");
        if (exercise || submit.contains(target) || getComputedStyle(submit).position !== "sticky") return;
        const control = target.closest(".toggle") || target;
        const rect = control.getBoundingClientRect();
        if (rect.bottom + 8 > submit.getBoundingClientRect().top || rect.top < 8) {
            control.scrollIntoView({ block: "center", behavior: "instant" });
        }
    });
    byId("volume").addEventListener("input", event => { event.target.nextElementSibling.value = field("volume") + "%"; });
    byId("delayForm").addEventListener("submit", event => {
        event.preventDefault();
        dispatch("delay", { seconds: Number(field("delay")) });
    });
    let touchedAt = 0;
    for (const name of ["pointerdown", "keydown", "input", "wheel"]) {
        document.addEventListener(name, event => {
            if (!event.isTrusted || !state?.signedIn || !chosen(role) || exercise || Date.now() - touchedAt < 5000) return;
            touchedAt = Date.now();
            fetch("/action", { method: "POST", headers: { ...headers, "Content-Type": "application/json" },
                body: JSON.stringify({ action: "activity" }) }).catch(() => {});
        }, { capture: true, passive: true });
    }
    byId("startup").addEventListener("change", () => dispatch("startup", { enabled: checked("startup") }));
    byId("discovery").addEventListener("click", () => dispatch("discovery", { enabled: !state.discovery }));
    byId("enableNetwork").addEventListener("click", () => dispatch("pending"));
    byId("local").addEventListener("submit", event => {
        event.preventDefault();
        if (requesting || courseOpen || state.busy || !validSite()) return;
        const password = field("password");
        clearIssue();
        dispatch("configure", { role, language: field("language"), name: field("siteName").trim(),
            host: checked("lan") ? field("address") : "127.0.0.1", port: Number(field("port")),
            username: field("username").trim(), password, mode: field("mode"),
            volume: Number(field("volume")), startup: checked("serverStartup") });
    });
    byId("pair").addEventListener("submit", event => {
        event.preventDefault();
        if (courseOpen || requesting || state.busy) return;
        if (!field("host").trim() || /[\s/\\?#@]/.test(field("host").trim())) return issue("host", text.hostHint);
        if (!validPort("remotePort")) return;
        clearIssue();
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
            busy();
            if (visible) byId(button.dataset.tab).scrollIntoView({ block: "nearest" });
        });
    }
    byId("setup").addEventListener("input", event => {
        if (!courseOpen && !state?.configured && (draftFields.includes(event.target.id) || event.target.id === "password")) {
            setupEdited = true;
        }
    });

    function confirmSetupExit() {
        if (!state || state.configured || courseOpen || state.pending || state.form || offline || !setupEdited) return false;
        if (requesting || changing || state.busy) return true;
        const dialog = byId("confirmExit");
        if (!dialog.open) {
            set("consequences", text.exitSetup);
            dialog.showModal();
        }
        return true;
    }

    byId("quit").addEventListener("click", () => {
        if (confirmSetupExit()) return;
        if (!state.configured) return dispatch("exit");
        set("consequences", chosen(role) ? text.exitServer : text.exitDisplay);
        byId("confirmExit").showModal();
    });
    byId("stay").addEventListener("click", () => byId("confirmExit").close());
    byId("stop").addEventListener("click", () => {
        byId("confirmExit").close();
        dispatch("exit");
    });
    function values() {
        return Object.fromEntries(draftFields.map(id => [id, byId(id).type === "checkbox" ? checked(id) : field(id)]));
    }

    function fill(fields) {
        for (const [id, value] of Object.entries(fields)) {
            if (byId(id).type === "checkbox") byId(id).checked = value;
            else byId(id).value = value;
        }
        byId("volume").nextElementSibling.value = field("volume") + "%";
    }

    function panel(name) {
        for (const tab of tabs) {
            const enabled = tab.dataset.tab === name;
            show(tab.dataset.tab, enabled);
            tab.setAttribute("aria-expanded", String(enabled));
        }
    }

    function practice(model) {
        if (!courseOpen) return;
        if (!exercise) {
            exercise = { state, role, fields: values(), advanced: byId("advanced").open,
                manual: byId("manual").open, tab: tabs.find(node => !byId(node.dataset.tab).hidden)?.dataset.tab };
            AxisPassword.reset(byId("local"), true);
            clearIssue();
            for (const id of ["setup", "pending", "home"]) byId(id).inert = false;
        }
        role = model.role;
        state = { configured: model.page === "home", name: text.north, role,
            addresses: ["192.0.2.10"], host: "192.0.2.10", port: 5443, server: chosen(role),
            registered: true, playback: true, synced: true, empty: true, discovery: true,
            autostartAvailable: role !== "portable", installed: true, portableOnly: role === "portable",
            maximized: exercise.state.maximized, version: exercise.state.version, ...model.state };
        byId("advanced").open = false;
        byId("manual").open = false;
        show("portableRow", false);
        show("toast", false);
        previousServers = previousAddresses = previousStatus = null;
        panel(model.tab);
        AxisPassword.reset(byId("local"), true);
        fill({ siteName: text.north, username: "admin", volume: 75, lan: false, mode: "tv", port: 5443,
            showHere: role === "combined", portable: role === "portable", host: "", remotePort: 5443,
            serverStartup: false, clientStartup: false, ...model.fields });
        render();
        if (state.notice) {
            set("notice", state.notice);
            show("toast", true);
            show("progress", false);
            show("refresh", false);
        }
    }

    function course(active) {
        if (exercise) {
            const previous = exercise;
            state = previous.state;
            role = previous.role;
            exercise = null;
            AxisPassword.reset(byId("local"), true);
            previousServers = previousAddresses = previousStatus = null;
            suggested = state.port || 5443;
            fill(previous.fields);
            addresses();
            if (previous.fields.address && state.addresses?.includes(previous.fields.address)) {
                byId("address").value = previous.fields.address;
            }
            byId("manual").open = previous.manual;
            byId("advanced").open = previous.advanced;
            show("portableRow", !state.installed && !state.portableOnly);
            panel(previous.tab);
            DesktopPresentation.apply(state.presentation);
        }
        courseOpen = active && !state.form;
        render();
    }

    window.axisAction = dispatch;
    window.Desktop = {
        byId, make, text, show, groups, practice, course, confirmSetupExit, setupSummary,
        get state() { return exercise?.state || state; },
        get role() { return exercise?.role ?? role; },
        get practicing() { return !!exercise; },
    };
    document.addEventListener("DOMContentLoaded", read, { once: true });
})();
