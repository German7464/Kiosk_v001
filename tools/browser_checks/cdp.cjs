const fs = require("node:fs");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");

async function wait(action, seconds = 12) {
    const deadline = Date.now() + seconds * 1000;
    do {
        const result = await action();
        if (result) return result;
        await sleep(120);
    } while (Date.now() < deadline);
    throw new Error("Timed out: " + String(action).slice(0, 130));
}

async function connect(endpoint) {
    const url = new URL(endpoint);
    if (url.protocol !== "ws:" || url.hostname !== "127.0.0.1" || !url.port || !url.pathname.startsWith("/devtools/")) {
        throw new Error("Expected an owned loopback DevTools WebSocket");
    }
    const socket = new WebSocket(url);
    const pending = new Map();
    let nextId = 0;
    const closed = new Promise(resolve => socket.addEventListener("close", resolve, { once: true }));
    socket.addEventListener("close", () => {
        for (const { reject } of pending.values()) reject(new Error("DevTools disconnected"));
        pending.clear();
    });
    try {
        await new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error("DevTools connection timed out")), 3000);
            socket.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
            socket.addEventListener("error", () => {
                clearTimeout(timer);
                reject(new Error("DevTools connection failed"));
            }, { once: true });
        });
    } catch (error) {
        socket.close();
        throw error;
    }
    socket.addEventListener("message", event => {
        const message = JSON.parse(event.data);
        const request = pending.get(message.id);
        if (!request) return;
        pending.delete(message.id);
        if (message.error) request.reject(new Error(request.method + ": " + JSON.stringify(message.error)));
        else request.resolve(message.result);
    });
    return {
        closed,
        disconnect() { socket.close(); },
        send(method, params = {}) {
            return new Promise((resolve, reject) => {
                if (socket.readyState !== WebSocket.OPEN) {
                    reject(new Error("DevTools is not connected"));
                    return;
                }
                const id = ++nextId;
                pending.set(id, { method, resolve, reject });
                socket.send(JSON.stringify({ id, method, params }));
            });
        },
    };
}

async function closeBrowser(endpoint) {
    const browser = await connect(endpoint);
    try {
        await Promise.race([
            browser.send("Browser.close").catch(() => browser.closed),
            browser.closed,
            sleep(2000, undefined, { ref: false }).then(() => { throw new Error("Browser.close timed out"); }),
        ]);
    } finally { browser.disconnect(); }
}

function browserUrl() {
    const endpoint = new URL(process.env.KIOSK_BROWSER_WS);
    return "http://127.0.0.1:" + endpoint.port;
}

async function openTab({ newTab = false } = {}) {
    const base = browserUrl();
    const response = await fetch(base + (newTab ? "/json/new?about:blank" : "/json/list"),
        { method: newTab ? "PUT" : "GET", signal: AbortSignal.timeout(3000) });
    if (!response.ok) throw new Error("DevTools target request failed");
    const result = await response.json();
    const tab = newTab ? result : result.find(target => target.type === "page");
    if (!tab || new URL(tab.webSocketDebuggerUrl).port !== new URL(base).port) {
        throw new Error("No page on the owned browser");
    }
    const { send, disconnect } = await connect(tab.webSocketDebuggerUrl);
    async function run(expression, gesture = false) {
        const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, userGesture: gesture });
        if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
        return result.result.value;
    }
    return {
        send, run, disconnect,
        async open(url, ready) {
            await send("Page.navigate", { url });
            await wait(async () => {
                try { return await run(`location.href === ${JSON.stringify(url)} && (${ready})`); }
                catch { return false; }
            });
        },
        async saveImage(name) {
            const screenshot = await send("Page.captureScreenshot", { format: "png" });
            fs.writeFileSync(path.join(process.env.KIOSK_BROWSER_RUN_DIR, name + ".png"), Buffer.from(screenshot.data, "base64"));
        },
    };
}

module.exports = { closeBrowser, openTab, wait };

if (require.main === module) {
    Promise.allSettled(process.argv.slice(2).map(closeBrowser)).then(results => {
        for (const [index, result] of results.entries()) {
            console.log(JSON.stringify({ endpoint: process.argv[index + 2], sent: result.status === "fulfilled" }));
            if (result.status === "rejected") process.exitCode = 1;
        }
    });
}
