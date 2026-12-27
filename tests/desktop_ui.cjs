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
        assert.match(await run("one('#networkHelp').textContent"), /ScreenAxis\.exe.*частн/);
        assert.match(await run("one('#createHint').textContent"), /Только сервер · Локальная сеть/);
        assert.deepEqual(await run("[one('#displayOptions').hidden,one('#mode').disabled,one('#volume').disabled,one('#address').value,one('#pickAddress').hidden]"),
            [true,true,true,"192.168.10.8",true]);
        await run("fixture.addresses=[];click('#refresh')");
        await find("!one('#missing').hidden && one('#saveSite').disabled && one('#networkChoice').hidden");
        await run("fixture.addresses=['192.0.2.3','192.0.2.2'];click('#refresh')");
        await find("!one('#pickAddress').hidden && !one('#address').value");
        await run("one('#siteName').value='  ';click('#saveSite')");
        assert.equal(await run("document.activeElement.id"), "siteName");
        await run("one('#siteName').value='Пример';one('#username').value='не логин';click('#saveSite')");
        assert.equal(await run("document.activeElement.id"), "username");
        await run("one('#username').value='admin';click('#saveSite')");
        assert.equal(await run("document.activeElement.id"), "password");
        assert.deepEqual(await run("[Desktop.confirmSetupExit(),document.activeElement.id,one('#hideNote').hidden]"),
            [true,"stay",true]);
        await run("click('#stay');one('#quit').scrollIntoView()");
        assert.equal(await run("one('#quit').getBoundingClientRect().right < one('#saveSite').getBoundingClientRect().left"), true);
        await run("click('#quit')");
        assert.equal(await run("one('#confirmExit').open && !commands.includes('exit')"), true);
        await run("click('#stay')");
        assert.deepEqual(await run("[one('#siteName').value,one('#username').value]"), ["Пример","admin"]);
        assert.deepEqual(await run("[one('#hintPassword').getClientRects().length,one('#password').getAttribute('aria-describedby'),one('#hintLogin').hidden]"),
            [0,"passwordError",false]);
        await run("one('#password').value='Only-a-test!';click('#showPassword')");
        assert.equal(await run("one('#password').type==='text' && one('#password').value==='Only-a-test!'"),true);
        await run("click('#saveSite')");
        assert.deepEqual(await run("[document.activeElement.id,one('#password').type,one('#address').value]"),
            ["address","password",""]);
        assert.deepEqual(await run("[one('#hintPassword').hidden,one('#password').getAttribute('aria-describedby')]"),
            [false,"hintPassword"]);
        await run("one('#address').value='192.0.2.2'");
        await run("click('#takeTour')");
        await ready("role");
        await picture("launcher-lesson");
        await run("click('#join');click('#saveSite')");
        assert.equal(await run("one('.training-card').dataset.step"), "role");
        for (const [step, perform] of [
            ["site_name", "click('#create')"],
            ["login", "one('#siteName').value='Север';click('[data-command=next]')"],
            ["practice_password", "click('[data-command=next]')"],
            ["reveal", "one('#password').value='Север-Demo-1234';click('[data-command=next]')"],
            ["local_display", "click('#showPassword');click('#showPassword')"],
            ["display_mode", "click('#showHere')"],
            ["level", "one('#mode').value='tv';one('#mode').dispatchEvent(new Event('change',{bubbles:true}))"],
            ["network", "one('#volume').value=50;one('#volume').dispatchEvent(new Event('change',{bubbles:true}))"],
            ["auto_start", "click('#lan')"],
            ["finish_site", "click('#serverStartup')"],
            ["device_requests", "click('#saveSite')"],
            ["join_display", "click('[data-action=pending]')"],
            ["search_site", "click('#join')"],
            ["find", "click('#discover')"],
            ["verify", "click('[data-training-id=north]')"],
            ["approval", "click('[data-action=cancel]')"],
            ["style", "click('[data-action=confirm]')"],
        ]) {
            await run(perform);
            await ready(step);
            if (step === "auto_start") assert.doesNotMatch(await run("one('#networkHelp').textContent"), /ScreenAxis\.exe/);
            if (["level", "verify", "approval"].includes(step)) {
                await picture("launcher-target-" + step);
                const gap = await run(`(() => {
                    const box = one(".training-spotlight").getBoundingClientRect();
                    const ring = one(".training-ring").getBoundingClientRect();
                    const dx = Math.max(box.left - ring.right, ring.left - box.right, 0);
                    const dy = Math.max(box.top - ring.bottom, ring.top - box.bottom, 0);
                    return Math.hypot(dx, dy);
                })()`);
                assert.ok(gap >= 12 && gap <= 32, step + " target gap " + gap);
            }
            if (step === "finish_site") {
                const review = await run("one('.training-card').textContent");
                assert.match(review, /ТВ.*50%.*Локальная сеть.*Автозапуск включён/);
                assert.ok(!review.includes("Demo-1234"));
            }
            if (step === "practice_password") {
                await run("one('#password').value='Wrong example';click('[data-command=next]')");
                assert.equal(await run("one('.training-card').dataset.step"), "practice_password");
                await run("click('[data-command=sample]')");
                assert.deepEqual(await run("[one('#password').value,one('#password').type,document.activeElement.id]"),
                    ["Север-Demo-1234", "password", "password"]);
            }
            if (step === "find") {
                await run("click('[data-training-id=south]')");
                assert.match(await run("one('.training-card [data-note]').textContent"), /Север/);
            } else if (step === "verify" || step === "approval") {
                await run(step === "verify" ? "click('[data-action=confirm]')" : "click('[data-action=cancel]')");
                assert.match(await run("one('.training-card [data-note]').textContent"), step === "verify" ? /Последняя группа/ : /шесть групп/);
            }
            assert.equal(await run("!one('#lessons').getClientRects().length && Desktop.practicing"), true);
            if (step === "login") {
                assert.equal(await run("one('#password').type==='password' && !one('#password').value"),true);
                await picture("launcher-real-form");
                await run("click('[data-command=back]')");
                await ready("site_name");
                await run("one('#siteName').value='Север';click('[data-command=next]')");
                await ready("login");
            }
        }
        await run("click('[data-command=more]');click('[data-command=settings]');");
        await find("one('dialog.training-settings').open");
        await run("const preset=one('[name=preset]');preset.value='contrast';preset.dispatchEvent(new Event('input',{bubbles:true}));click('[data-settings-action=save]')");
        await ready("window");
        assert.equal(await run("styleSaved.opacity"), 78);
        await run("dispatchEvent(new CustomEvent('axis-window-state',{detail:{maximized:false}}));dispatchEvent(new CustomEvent('axis-window-state',{detail:{maximized:true}}))");
        await ready("settings_panel");
        for (const [step, perform] of [
            ["startup", "click('[data-tab=settings]')"], ["play", "click('#startup')"],
            ["status", "click('[data-action=open]')"], ["outage", "click('[data-tab=diagnostics]')"],
            ["repair", "click('[data-command=playing]')"], ["publish", "click('#repairNow')"],
        ]) {
            await run(perform);
            await ready(step);
        }
        await run("click('[data-action=manage]')");
        await find("fixture.training.done.length===26");
        assert.equal(await run("commands.every(item=>item==='lesson')"), true);
        assert.equal(await run("one('.driver-overlay')===null && one('#continue').hidden"), true);
        await run("click('#leave')");
        assert.deepEqual(await run("[one('#siteName').value,one('#password').value,one('#address').value,one('#showHere').checked]"),
            ["Пример","","192.0.2.2",false]);
        await run("click('#changeRole');click('#join')");
        await find("one('#servers button')!==null");
        assert.equal(await run("one('#servers strong').textContent"), "<site>");
        await run("click('#portable')");
        assert.equal(await run("one('#clientStartup').closest('label').hidden"), true);
        await run("Object.assign(fixture, {role:'combined',configured:true,name:'Галерея',registered:true,server:true,synced:true,playback:true,empty:true,diagnostics:['Qt WebEngine']});click('#refresh')");
        await find("!one('#home').hidden");
        assert.equal(await run("Desktop.confirmSetupExit()"), false);
        await run("click('[data-tab=diagnostics]')");
        await picture("launcher-dashboard");
        await run("Object.assign(fixture,{trial:true,notice:Desktop.text.checking_trial});click('#refresh')");
        await find("one('[data-action=manage]').disabled && one('#notice').textContent===Desktop.text.checking_trial");
        await run("click('[data-action=manage]');click('#quit')");
        assert.equal(await run("one('#confirmExit').open"), true);
        await run("click('#stay');click('#guide')");
        await find("!one('#lessons').hidden && !one('#editorCourse').hidden && one('#editorCourse').disabled");
        await run("click('#editorCourse');click('[data-command=pairing]')");
        await ready("join_display");
        await run("click('[data-command=exit]')");
        await find("!one('#home').hidden && !one('#home').inert");
        assert.equal(await run("!commands.includes('manage') && !commands.includes('course')"), true);
        await run("click('#guide');Object.assign(fixture,{trial:false,notice:''});click('#refresh')");
        await find("!one('#lessons').hidden && !one('#editorCourse').disabled");
        await run("click('#editorCourse')");
        await find("commands.includes('course') && !one('#shell').matches('[aria-busy=true]')");
        await run("click('#leave');click('[data-action=manage]')");
        await find("commands.includes('manage') && !one('#home').inert");
        await run("click('#quit');click('#stay');click('#guide');click('[data-command=pairing]')");
        await ready("join_display");
        await run("click('[data-command=more]');click('[data-command=section]')");
        await ready("style");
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
        await ready("role");
        for (const type of ["rawKeyDown", "keyUp"]) {
            await send("Input.dispatchKeyEvent", { type, key:"Escape", windowsVirtualKeyCode:27 });
        }
        await find("one('.driver-overlay')===null && !one('#setup').hidden");
        console.log("Launcher UI, guided steps, settings, skip, draft fields, dashboard and discovery passed.");
    } finally { tab.disconnect(); }
}

test().catch(error => { console.error(error); process.exitCode = 1; });
