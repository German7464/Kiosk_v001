(() => {
    const original = window.fetch.bind(window);
    const ready = new Promise((resolve) => {
        function receive(event) {
            if (event.data !== "screenaxis.management" || event.ports.length !== 1) return;
            window.removeEventListener("message", receive);
            resolve(event.ports[0]);
        }
        window.addEventListener("message", receive);
    });
    let pending = Promise.resolve();

    function send(port, message) {
        return new Promise((resolve, reject) => {
            const timeout = setTimeout(() => reject(new Error("Upload interrupted")), 10000);
            port.onmessage = ({ data }) => {
                if (data !== message.id && data !== "failed") return;
                clearTimeout(timeout);
                if (data === "failed") reject(new Error("Upload rejected"));
                else resolve();
            };
            port.postMessage(JSON.stringify(message));
        });
    }

    async function upload(request) {
        const url = new URL(request.url);
        if (url.origin !== location.origin) throw new TypeError("Invalid origin");
        const port = await Promise.race([ready, new Promise((_, reject) => setTimeout(reject, 10000))]);
        const body = await request.blob();
        if (body.size > 20 * 1024 * 1024) return new Response(null, { status: 413 });
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join("");
        await send(port, { id, size: body.size, path: url.pathname + url.search, type: request.headers.get("Content-Type") || "" });
        for (let offset = 0; offset < body.size; offset += 65536) {
            if (request.signal.aborted) throw request.signal.reason;
            const chunk = new Uint8Array(await body.slice(offset, offset + 65536).arrayBuffer());
            const data = btoa(String.fromCharCode(...chunk));
            await send(port, { id, data });
        }
        const headers = { "X-Axis-Upload": id };
        for (const name of ["Accept", "X-CSRF-Token"]) {
            if (request.headers.has(name)) headers[name] = request.headers.get(name);
        }
        const response = await original("/__axis/commit", { headers, cache: "no-store", signal: request.signal });
        if (response.headers.get("X-Axis-Offline")) throw new TypeError("Connection unavailable");
        if (response.headers.has("X-Axis-Location") && request.redirect === "error") throw new TypeError("Unexpected redirect");
        return response;
    }

    window.fetch = (input, options) => {
        const method = options?.method || input?.method || "GET";
        if (method.toUpperCase() !== "POST") return original(input, options);
        const request = new Request(input, options);
        pending = pending.catch(() => {}).then(() => upload(request));
        return pending;
    };

    window.addEventListener("submit", async event => {
        const form = event.target;
        if (event.defaultPrevented || form.method !== "post") return;
        event.preventDefault();
        if (form.getAttribute("aria-busy") === "true") return;
        const data = new FormData(form, event.submitter);
        form.setAttribute("aria-busy", "true");
        if (event.submitter) event.submitter.disabled = true;
        try {
            const response = await fetch(form.getAttribute("action") || location.pathname, {
                method: "POST",
                body: form.enctype === "multipart/form-data" ? data : new URLSearchParams(data)
            });
            const destination = response.headers.get("X-Axis-Location");
            if (destination) {
                location.assign(destination);
            } else if (response.headers.has("X-Axis-Document")) {
                location.replace(response.headers.get("X-Axis-Document"));
            } else {
                throw new Error("Missing response");
            }
        } catch {
            form.removeAttribute("aria-busy");
            for (const password of form.querySelectorAll("input[type=password]")) password.value = "";
            if (event.submitter) event.submitter.disabled = false;
            alert(document.documentElement.lang === "ru" ? "Не удалось подтвердить сохранение. Проверьте соединение и результат операции." :
                document.documentElement.lang === "de" ? "Speichern nicht bestätigt. Verbindung und Ergebnis prüfen." :
                "Could not confirm the save. Check the connection and the result.");
        }
    });
})();
