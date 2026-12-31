(() => {
    const script = document.currentScript;
    const root = document.documentElement;
    if (script.dataset.locked) {
        const refresh = async () => {
            try {
                const response = await fetch(script.dataset.status, {cache: "no-store"});
                if ([401,403,404].includes(response.status)) return location.replace(script.dataset.entry);
                if (!response.ok) return;
                const current = await response.json();
                if (current.ref !== script.dataset.locked || current.state !== "locked") location.replace(script.dataset.entry);
            } catch {}
        };
        window.addEventListener("online", refresh);
        window.addEventListener("pageshow", refresh);
        setInterval(refresh, 3000);
        return;
    }
    const link = document.querySelector("[data-sessions]");
    const token = script.dataset.login;
    let pending;
    let ended = false;
    let activity = Date.now();

    function leave() {
        if (ended) return;
        ended = true;
        root.hidden = true;
        location.replace(script.dataset.entry);
    }

    async function check() {
        if (ended) return false;
        if (pending) return pending;
        pending = (async () => {
            try {
                const response = await fetch(script.dataset.status, {cache: "no-store"});
                if ([401,403,404].includes(response.status) || response.redirected) return leave();
                if (!response.ok) throw new Error();
                const data = await response.json();
                if (data.state !== "active" || data.ref !== token) return leave();
                if (link) link.textContent = link.dataset.sessions + (data.unread ? " (" + data.unread + ")" : "");
                root.hidden = false;
                return true;
            } catch {
                if (Date.now() - activity >= Number(script.dataset.idle) * 1000) leave();
                return false;
            } finally {
                pending = null;
            }
        })();
        return pending;
    }

    window.verifyPersonalSession = check;
    for (const type of ["pointerdown","keydown","input","wheel"]) {
        window.addEventListener(type, event => {
            if (event.isTrusted && !document.hidden && navigator.onLine) activity = Date.now();
        }, {passive:true});
    }
    window.addEventListener("pagehide", () => { root.hidden = true; });
    window.addEventListener("pageshow", check);
    window.addEventListener("online", check);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
    for (const time of document.querySelectorAll("time[data-epoch]")) {
        time.textContent = new Date(Number(time.dataset.epoch)*1000).toLocaleString();
    }
    const search = document.querySelector("[data-find-post]");
    search?.addEventListener("input", () => {
        for (const card of document.querySelectorAll(".admin-event-card")) {
            card.hidden = !card.querySelector(".admin-event-card-copy").textContent.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase());
        }
    });
    setInterval(check, 3000);
})();

document.addEventListener("click", async event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.confirm && !window.confirm(button.dataset.confirm)) event.preventDefault();
    if (!button.matches("[data-phrase],[data-copy-phrase]")) return;
    const field = button.form.elements.password;
    const output = button.form.querySelector("output");
    button.disabled = true;
    output.textContent = "";
    try {
        if (button.hasAttribute("data-phrase")) {
            const response = await fetch(button.form.getAttribute("action") || location.pathname, {method:"POST", body:new URLSearchParams({
                csrf_token:button.form.elements.csrf_token.value, action:"generate", language:document.documentElement.lang
            })});
            if (!response.ok) throw new Error();
            field.value = (await response.json()).phrase;
            field.focus();
        } else if (field.value) {
            await navigator.clipboard.writeText(field.value);
            output.textContent = output.dataset.done;
        }
    } catch {
        output.textContent = output.dataset.failure;
    } finally {
        button.disabled = false;
    }
});
