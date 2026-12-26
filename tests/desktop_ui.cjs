const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("../tools/browser_checks/cdp.cjs");

function page(language) {
    return execFileSync(process.env.KIOSK_BROWSER_PYTHON || "python", ["-B", "-c", [
        "from flask import Flask",
        "from kiosk.windows_client.desktop_text import render",
        "from kiosk.config import Config",
        "import sys",
        "app=Flask(__name__, template_folder=str(Config.RESOURCE_DIR/'kiosk'/'templates'))",
        "with app.test_request_context('/'):",
        "    sys.stdout.buffer.write(render('launcher-fixture',sys.argv[1]).encode('utf-8'))",
    ].join("\n"), language], { encoding: "utf8" });
}

async function setup(markup, state) {
    const html = new DOMParser().parseFromString(markup, "text/html");
    document.documentElement.lang = html.documentElement.lang;
    document.documentElement.toggleAttribute("data-theme-standard-decor", true);
    document.documentElement.dataset.themeBackground = "decorative";
    document.head.replaceChildren(...html.head.querySelectorAll("meta"));
    document.body.replaceChildren(...html.body.children);
    window.one = query => document.querySelector(query);
    window.click = selector => one(selector).click();
    window.commands = [];
    window.fixture = state;
    window.fetch = async (path, options) => {
        if (path === "/state" && options.headers["X-Axis"] === "launcher-fixture") {
            return { ok: true, json: async () => structuredClone(fixture) };
        }
        if (path === "/training/appearance" && options.headers["X-CSRF-Token"] === "launcher-fixture") {
            window.styleSaved = JSON.parse(options.body.get("appearance"));
            return { ok: true, json: async () => ({ ok: true }) };
        }
        if (path !== "/action" || options.headers["X-Axis"] !== "launcher-fixture") throw new Error("unexpected request");
        const values = JSON.parse(options.body);
        commands.push(values.action);
        if (values.action === "lesson") fixture.training = values.training;
        if (values.action === "discover") fixture.servers = [{ name: "<site>", host: "127.0.0.1", port: 5443 }];
        return { ok: true, json: async () => ({ ok: true }) };
    };
    for (const link of html.head.querySelectorAll("link")) {
        if (link.getAttribute("href") === "/presentation.css") continue;
        await new Promise((resolve, reject) => {
            link.onload = resolve;
            link.onerror = reject;
            document.head.append(link);
        });
    }
    for (const script of document.querySelectorAll("script[src]")) {
        await new Promise((resolve, reject) => {
            const node = document.createElement("script");
            node.onload = resolve;
            node.onerror = reject;
            node.src = script.getAttribute("src");
            script.replaceWith(node);
        });
    }
    document.dispatchEvent(new Event("DOMContentLoaded"));
}

async function test() {
    const tab = await openTab();
    const { send, run } = tab;
    const find = expression => wait(() => run(expression), 5);
    const ready = step => find(`document.querySelector('.training-card')?.dataset.step===${JSON.stringify(step)}`);
    async function picture(name) {
        await sleep(180);
        assert.equal(await run("document.documentElement.scrollWidth <= innerWidth+1"), true);
        await tab.saveImage(name);
    }
    async function prepare(lang, role = "", width = 1100, height = 700) {
        await send("Emulation.setDeviceMetricsOverride", { width, height, mobile: false, deviceScaleFactor: 1 });
        await tab.open(process.env.KIOSK_EDITOR_ORIGIN + "/_browser-test/ready?" + lang,
            "document.body.textContent.length > 0 && !window.Desktop");
        const values = { language: lang, role, configured: false, startup: false, autostartAvailable: true,
            training: {}, addresses: ["192.168.10.8"], form: null, pending: null, port: 5443, version: "LAB" };
        await run("(" + setup + ")(" + JSON.stringify(page(lang)) + "," + JSON.stringify(values) + ")");
        await find("!!Desktop.state && !one('#setup').hidden");
    }
    try {
        await prepare("ru");
        assert.equal(await run("one('#toast').getClientRects().length"), 0);
        await picture("launcher-welcome");
        await run("click('#create'); one('#siteName').value='Пример'; click('#showHere'); click('#lan')");
        await picture("launcher-site");
        assert.deepEqual(await run("[one('#mode').hidden, one('#address').value]"), [true, "192.168.10.8"]);
        await run("click('#takeTour')");
        await ready("style");
        await run("click('[data-command=more]');click('[data-command=settings]');");
        await find("one('dialog.training-settings').open");
        await run("const preset=one('[name=preset]');preset.value='contrast';preset.dispatchEvent(new Event('input',{bubbles:true}));click('[data-settings-action=save]')");
        await ready("window");
        assert.equal(await run("styleSaved.opacity"), 78);
        await run("dispatchEvent(new CustomEvent('axis-window-state',{detail:{maximized:false}}));dispatchEvent(new CustomEvent('axis-window-state',{detail:{maximized:true}}))");
        await ready("role");
        await picture("launcher-lesson");
        await run("click('#practice [data-command=join]');click('#saveSite')");
        assert.equal(await run("one('.training-card').dataset.step"), "role");
        for (const [step, perform] of [
            ["site_name", "click('#practice [data-command=create]')"],
            ["network", "one('#practice input').value='Север';click('#practice [data-command=apply]')"],
            ["display_mode", "click('#practiceNetwork')"], ["find", "click('#practice [data-command=tv]')"],
            ["verify", "click('[data-command=search]');click('[data-command=north]')"],
            ["startup", "click('[data-command=reject]')"], ["play", "click('#practiceStartup')"],
            ["status", "click('[data-command=open]');one('#practice input').value=50;one('#practice input').dispatchEvent(new Event('change',{bubbles:true}))"],
            ["outage", "click('[data-command=gallery]')"], ["repair", "click('[data-command=keep]')"],
            ["publish", "click('[data-command=repair]');click('[data-command=recovered]')"],
        ]) {
            await run(perform);
            await ready(step);
        }
        await run("click('[data-command=posts]');click('[data-command=first]')");
        await find("fixture.training.done.length===14");
        assert.equal(await run("commands.every(item=>item==='lesson')"), true);
        assert.equal(await run("one('.driver-overlay')===null && one('#continue').hidden"), true);
        await run("click('#leave')");
        assert.equal(await run("one('#siteName').value"), "Пример");
        await run("click('#changeRole');click('#join')");
        await find("one('#servers button')!==null");
        assert.equal(await run("one('#servers strong').textContent"), "<site>");
        await run("click('#portable')");
        assert.equal(await run("one('#clientStartup').closest('label').hidden"), true);
        await run("Object.assign(fixture, {role:'combined',configured:true,name:'Галерея',registered:true,server:true,synced:true,playback:true,empty:true,diagnostics:['Qt WebEngine']});click('#refresh')");
        await find("!one('#home').hidden");
        await run("click('[data-tab=diagnostics]')");
        await picture("launcher-dashboard");
        await run("click('#quit');click('#stay');click('#guide');click('[data-command=pairing]')");
        await ready("find");
        await run("click('[data-command=more]');click('[data-command=section]')");
        await ready("startup");
        await run("click('[data-command=exit]')");
        assert.equal(await run("!commands.includes('exit') && !one('.training-ring')"), true);
        await run(`fixture.form = {id:"fixture",focus:1,items:[
            {kind:"title",text:"Запросы экранов"},
            {kind:"select",text:"Устройство",choices:["А","Б"],value:"Б"},
            {kind:"input",text:"Пароль",show:true,value:""},
            {kind:"check",text:"Сверка",value:false},
            {kind:"button",text:"Отмена"}
        ]}; click("#refresh")`);
        await find("one('#utility select')?.value==='Б'");
        assert.deepEqual(await run("[one('#utility input[type=password]').value,one('#locale').getClientRects().length]"), ["",0]);
        await picture("launcher-utility");
        await run("click('#utility button')");
        await find("commands.includes('form')");
        await prepare("en", "display", 720, 470);
        await find("one('#servers button')!==null");
        await run("click('#manual summary')");
        await picture("launcher-connect-en");
        await prepare("de", "combined", 820, 540);
        await picture("launcher-site-de");
        await run("click('#noTour')");
        await find("one('#tourOffer').hidden");
        assert.equal(await run("commands.join()"), "lesson");
        await run("fixture.port=55321;click('#refresh')");
        await find("one('#port').value==='55321' && !one('#portTaken').hidden");
        await run("click('#guide');click('#continue')");
        await ready("style");
        for (const type of ["rawKeyDown", "keyUp"]) {
            await send("Input.dispatchKeyEvent", { type, key:"Escape", windowsVirtualKeyCode:27 });
        }
        await find("one('.driver-overlay')===null && !one('#setup').hidden");
        console.log("Launcher UI, guided steps, settings, skip, draft fields, dashboard and discovery passed.");
    } finally { tab.disconnect(); }
}

test().catch(error => { console.error(error); process.exitCode = 1; });
