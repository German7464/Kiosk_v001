const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("../tools/browser_checks/cdp.cjs");

async function prepare(markup, values) {
    const meta = document.createElement("meta");
    meta.name = "viewport";
    meta.content = "width=device-width, initial-scale=1";
    document.head.append(meta);
    const token = document.createElement("meta");
    token.name = "csrf-token";
    token.content = "fixture";
    document.head.append(token);
    const presets = values[0];
    document.documentElement.lang = "ru";
    document.body.innerHTML = `
        <main class="page">
            <section class="workspace-panel training-menu">
                <h1>Обучение</h1>
                <div class="training-actions">
                    <button id="outside">Начать</button>
                    <button data-training-settings>Настройки обучения</button>
                    <button id="target">Создать</button>
                </div>
                <input id="working" value="Черновик">
                <dialog id="modal" data-crop-dialog>
                    <div data-crop-stage>Фотография</div>
                    <button id="apply">Применить</button>
                </dialog>
            </section>
        </main>
        ${markup}
        <script type="application/json" id="training-data"></script>`;
    window.one = selector => document.querySelector(selector);
    window.dialog = one(".training-settings");
    window.field = name => dialog.querySelector("[name=" + name + "]");
    window.input = (name, value) => {
        const node = field(name);
        if (typeof value === "boolean") node.checked = value;
        else node.value = value;
        node.dispatchEvent(new Event("input", { bubbles: true }));
    };
    window.command = id => dialog.querySelector("[data-settings-action=" + id + "]").click();
    window.clicks = 0;
    one("#outside").onclick = () => clicks++;
    one("#target").onclick = () => clicks++;
    one("#training-data").textContent = JSON.stringify({
        appearancePresets: presets, appearance: presets.standard, appearanceLabels: values[1], contents: "/fixture",
    });
    for (const name of ["base", "admin_workspace", "driver", "training_spotlight", "training", "training_settings"]) {
        await new Promise((resolve, reject) => {
            const sheet = document.createElement("link");
            sheet.rel = "stylesheet";
            sheet.href = "/static/css/" + name + ".css";
            sheet.onload = resolve;
            sheet.onerror = reject;
            document.head.append(sheet);
        });
    }
    for (const name of ["driver", "training_spotlight", "training_settings", "training_help"]) {
        await new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = "/static/js/" + name + ".js";
            script.onload = resolve;
            script.onerror = reject;
            document.head.append(script);
        });
    }
    window.saves = [];
    window.fetch = async (path, options) => {
        saves.push([path, JSON.parse(options.body.get("appearance"))]);
        return { ok: !window.fail, json: async () => ({ ok: true }) };
    };
    window.logs = [];
    window.start = selector => {
        const anchor = one(selector);
        const card = document.createElement("section");
        card.className = "training-card";
        card.innerHTML = `<header>Обучение · Шаг 1 из 9</header><h2>Моя первая публикация</h2>
            <p>Нажмите «Создать», чтобы открыть редактор.</p><p data-note hidden></p>
            <footer><button id="settings">Настройки обучения</button></footer>`;
        card.querySelector("button").onclick = () => TrainingSettings.open();
        const close = TrainingSpotlight.show({
            anchor, targets: [anchor], card, onLost: () => logs.push("lost"), onExit: () => logs.push("exit"),
        });
        const controller = new AbortController();
        TrainingHelp.watch({ anchor, targets: [anchor], card, signal: controller.signal, step: { check: "open" },
            log: action => logs.push(action) });
        window.finish = () => { controller.abort(); close(); };
    };
}

async function test() {
    const html = readFileSync("kiosk/templates/training_settings.html", "utf8");
    const data = execFileSync(process.env.KIOSK_BROWSER_PYTHON || "python", ["-B", "-c",
        "import json;from kiosk.features.training.appearance import PRESETS,translations;print(json.dumps([PRESETS,translations('ru')]))"]);
    const tab = await openTab();
    const { send, run } = tab;
    const size = (width, height) => send("Emulation.setDeviceMetricsOverride", { width, height, mobile: width < 800, deviceScaleFactor: 1 });
    async function picture(name) {
        await sleep(220);
        await tab.saveImage(name);
    }
    async function press(selector) {
        const point = await run(`(() => {
            const r = one(${JSON.stringify(selector)}).getBoundingClientRect();
            return {x:r.x+r.width/2,y:r.y+r.height/2};
        })()`);
        for (const type of ["mousePressed", "mouseReleased"]) {
            await send("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
        }
    }
    try {
        await tab.open(process.env.KIOSK_EDITOR_ORIGIN + "/_browser-test/ready", "document.body.textContent.length > 0");
        await run("(" + prepare + ")(" + JSON.stringify(html) + "," + data + ")");
        await size(1366, 768);
        await press("[data-training-settings]");
        await wait(() => run("dialog.open"));
        await picture("contents-standard");
        await run("input('preset','contrast'); input('delay',5); command('save')");
        await wait(() => run("!dialog.open"));
        assert.deepEqual(await run("[saves.length,saves[0][0],TrainingSettings.value.opacity]"), [1,"/fixture/appearance",78]);
        await run("start('#target')");
        await picture("lesson-contrast");
        assert.equal(await run("one('.driver-overlay path').style.opacity"), "0.78");
        assert.equal(await run("one('.driver-popover-arrow').hidden"), false);
        assert.equal(await run(`(() => {
            const arrow = one(".driver-popover-arrow").getBoundingClientRect();
            const target = one("#target").getBoundingClientRect();
            return Math.abs(arrow.top + arrow.height / 2 - target.top - target.height / 2) <= 1;
        })()`), true, "The tip of the arrow must point at the target after placement");
        await press("#settings");
        await wait(() => run("dialog.open"));
        await run("input('opacity',0); input('outline',false); one('#target').click(); one('#outside').click()");
        await picture("lesson-clear");
        assert.deepEqual(await run(`[field("preset").value,clicks,one(".driver-overlay path").style.opacity,
            getComputedStyle(one("#outside")).opacity,one(".training-ring").hasAttribute("data-target-marker")]`),
        ["custom",0,"0","1",true]);
        await sleep(600);
        for (const type of ["rawKeyDown","keyUp"]) await send("Input.dispatchKeyEvent", { type, key:"Escape", windowsVirtualKeyCode:27 });
        await wait(() => run("!dialog.open"));
        assert.deepEqual(await run("[logs,one('.driver-overlay path').style.opacity,document.activeElement.id]"), [[], "0.78", "settings"]);
        await run("one('#settings').click(); input('preset','minimal'); input('color','#ff5382'); input('padding',13); input('width',7); input('text','large'); input('pulse',true)");
        for (const [width,height] of [[360,740],[720,360],[320,520]]) {
            await size(width,height);
            await picture("custom-" + width);
            assert.equal(await run(`[dialog,one(".training-preferences")].every(node => node.scrollWidth <= node.clientWidth + 1)
                && dialog.getBoundingClientRect().bottom <= innerHeight`),true);
        }
        await run("window.fail=true; command('save')");
        await wait(() => run("!one('[role=alert]').hidden"));
        await run("window.fail=false; command('defaults'); input('delay',5); command('save')");
        await wait(() => run("!dialog.open"));
        await size(1366,768);
        await run(`document.documentElement.dataset.themeTone="dark";
            document.documentElement.style.cssText="--theme-text:#f9fafc;--theme-muted:#cfd9ef;--theme-panel:#223048;--theme-page:#141e30;--theme-link:#93dcff;--theme-focus:#7dbfff";
            one("#settings").click();input("preset","contrast");one(".training-settings details").open=true;
            one(".training-settings [name=motion]").scrollIntoView()`);
        await picture("dark-advanced");
        await run("TrainingSettings.cancel()");
        await wait(() => run("!!one('[data-command=demo]')"), 21);
        await press("[data-command=demo]");
        await picture("help-demo");
        assert.deepEqual(await run("[logs,clicks]"), [["hint","hint","hint","demonstration"],0]);
        await run("finish(); one('#modal').showModal(); start('#apply'); one('#settings').click()");
        await size(360,740);
        await picture("crop-settings");
        assert.deepEqual(await run("[dialog.open,one('#modal').open,TrainingSettings.cancel(),one('#modal').open]"), [true,true,true,true]);
        await run(`for(let i=0;i<8;i++){ one("#settings").click(); TrainingSettings.cancel() }`);
        await sleep(600);
        assert.equal(await run("document.querySelectorAll('.driver-overlay').length === 1 && !logs.includes('lost')"),true);
        await run("finish(); one('#modal').close()");
        assert.equal(await run(`document.querySelectorAll(".driver-overlay,.training-gesture,.driver-layer,.training-ring,[data-training-blocked]").length`),0);
        assert.equal(await run("one('#working').value"), "Черновик");
        console.log("Settings, modal, preview, fallback marker, help and cleanup passed.");
    } finally { tab.disconnect(); }
}

test().catch(error => { console.error(error); process.exitCode = 1; });
