const assert = require("node:assert/strict");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("./cdp.cjs");

const origin = process.env.KIOSK_EDITOR_ORIGIN;
const mobile = process.argv.includes("mobile");
const password = process.env.KIOSK_EDITOR_TEST_PASSWORD;
const updatedPassword = password + "-updated";
const layout = mobile ? [390, 844] : [1280, 720];

function element(selector) {
    return `document.querySelector(${JSON.stringify(selector)})`;
}

async function viewport(tab, [width, height], touch = mobile) {
    await tab.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: touch });
    await tab.send("Emulation.setTouchEmulationEnabled", { enabled: touch });
}

async function point(tab, selector, relativeX = .5, relativeY = .5) {
    return tab.run(`(async () => {
        const node = ${element(selector)};
        node.scrollIntoView({block:'center', behavior:'instant'});
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const rect = node.getBoundingClientRect();
        return { x: rect.x + rect.width * ${relativeX}, y: rect.y + rect.height * ${relativeY} };
    })()`);
}

async function gesture(tab, start, end = start) {
    if (mobile) {
        await tab.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [start] });
        if (start !== end) await tab.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [end] });
        await tab.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    } else {
        await tab.send("Input.dispatchMouseEvent", { type: "mousePressed", ...start, button: "left", clickCount: 1 });
        if (start !== end) await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...end, button: "left", buttons: 1 });
        await tab.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...end, button: "left", clickCount: 1 });
    }
}

async function click(tab, selector) {
    await tab.send("Page.bringToFront");
    await tab.run("Promise.all(document.getAnimations().filter(animation => animation.animationName === 'screen-enter').map(animation => animation.finished.catch(() => {})))");
    const target = await point(tab, selector);
    assert.ok(await tab.run(`${element(selector)}.contains(document.elementFromPoint(${target.x}, ${target.y}))`), selector);
    await gesture(tab, target);
}

async function open(tab, route, selector) {
    await tab.open(origin + route, `!!${element(selector)} && document.readyState === 'complete'`);
}

async function form(tab, selector, fields) {
    await tab.run(`(() => {
        const form = ${element(selector)};
        for (const [name, value] of Object.entries(${JSON.stringify(fields)})) form.elements[name].value = value;
        if (!form.checkValidity()) throw new Error('Invalid form ' + ${JSON.stringify(selector)});
        form.requestSubmit();
    })()`);
}

async function screenshot(tab, name) {
    await tab.run("document.fonts.ready");
    await sleep(350);
    await tab.saveImage(name);
}

async function checkPasswordForms(tab) {
    await tab.send("Page.navigate", { url: origin + "/admin/posts/3/edit" });
    await wait(() => tab.run("location.pathname === '/admin/login'"));
    await wait(() => tab.run("!!document.querySelector('.admin-auth')"));
    await viewport(tab, mobile ? [390, 365] : layout);
    await tab.run("document.querySelector('#password').focus()");
    assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"));
    await screenshot(tab, "login");
    await viewport(tab, layout);
    await form(tab, ".admin-auth form", { username: "admin", password: "wrong-password" });
    await wait(() => tab.run("!!document.querySelector('.admin-auth [role=alert]')"));
    assert.equal(await tab.run("document.querySelector('#password').type"), "password");
    await tab.run("document.querySelector('#password').value = 'retained'");
    await click(tab, "[data-password-toggle]");
    assert.deepEqual(await tab.run("[document.querySelector('#password').type, document.querySelector('#password').value]"),
        ["text", "retained"]);
    await form(tab, ".admin-auth form", { username: "admin", password });
    await wait(() => tab.run("location.pathname === '/admin/posts/3/edit'"));
    await tab.send("Page.navigate", { url: origin + "/admin/password/change" });
    await wait(() => tab.run("location.pathname === '/admin' && location.hash === '#account' && document.readyState === 'complete' && !!document.querySelector('[data-account-action]')"));
    const rename = '[data-account-action="username"]';
    const disclosure = '[data-account-action="password"]';
    const summary = disclosure + " summary";
    assert.ok(await tab.run("!document.querySelector('[data-account-action][open], #account a[href=\"/admin/posts/create\"]')"));
    await tab.run("document.querySelector('#account').scrollIntoView()");
    await screenshot(tab, "account-collapsed");
    await click(tab, rename + " summary");
    await form(tab, rename + " form", { username: "bad name", current_password: password });
    await wait(() => tab.run(`${element(rename)}.open && !!document.getElementById('account-username-error')`));
    await viewport(tab, mobile ? [390, 365] : layout);
    await tab.run("document.getElementById('username-current-password').focus()");
    assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"));
    await screenshot(tab, "account-username");
    await viewport(tab, layout);
    await tab.run("document.getElementById('username-current-password').value = 'retained-name'");
    await click(tab, '[data-password-toggle="username-current-password"]');
    assert.deepEqual(await tab.run("['type','value'].map(attr => document.getElementById('username-current-password')[attr])"),
        ["text", "retained-name"]);
    await click(tab, rename + " [data-account-cancel]");
    await wait(() => tab.run(`!${element(rename)}.open && document.activeElement === ${element(rename + " summary")} &&
        !document.getElementById('username-current-password').value`));
    await click(tab, rename + " summary");
    assert.equal(await tab.run(`new FormData(${element(rename + " form")}).has("new_password")`), false);
    await form(tab, rename + " form", { username: "rename-only", current_password: password });
    await wait(() => tab.run("location.pathname === '/admin/login' && !!document.querySelector('.admin-auth')"));
    await form(tab, ".admin-auth form", { username: "rename-only", password });
    await wait(() => tab.run(`location.pathname === '/admin' && document.readyState === 'complete' && !!${element(disclosure)}`));
    if (mobile) {
        await click(tab, summary);
    } else {
        await tab.run(`${element(summary)}.focus()`);
        for (const type of ["keyDown", "keyUp"])
            await tab.send("Input.dispatchKeyEvent", { type, key: " ", code: "Space", windowsVirtualKeyCode: 32 });
    }
    await wait(() => tab.run(`${element(disclosure)}.open`));
    const names = ["password-current-password", "new_password", "confirm_password"];
    const types = () => tab.run(`Array.from(${element(disclosure)}.querySelectorAll('.workspace-password-field > input'), field => field.type)`);
    assert.deepEqual(await types(), ["password", "password", "password"]);
    for (const [index, name] of names.entries()) {
        const toggle = `[data-password-toggle="${name}"]`;
        await tab.run(`${element("#" + name)}.value = "retained-value"`);
        if (mobile) {
            await click(tab, toggle);
        } else {
            await tab.run(`${element(toggle)}.focus()`);
            await tab.send("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
            await tab.send("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
        }
        await wait(async () => (await types())[index] === "text");
        assert.deepEqual(await types(), names.map((_, position) => position === index ? "text" : "password"));
        assert.equal(await tab.run(`${element("#" + name)}.value`), "retained-value");
        await click(tab, toggle);
        await wait(async () => (await types())[index] === "password");
    }
    await click(tab, disclosure + " [data-account-cancel]");
    await wait(() => tab.run(`!${element(disclosure)}.open && !document.getElementById('new_password').value`));
    await click(tab, summary);
    for (const [newValue, confirmation, field] of [["short", "short", "new_password"], [updatedPassword, "mismatch", "confirm_password"]]) {
        await form(tab, disclosure + " form", { username: "ignored", current_password: password, new_password: newValue, confirm_password: confirmation });
        await wait(() => tab.run(`${element(disclosure)}.open && ${element("#" + field + "-error")}?.matches("[role=alert]")`));
        assert.ok(await tab.run(`${element("#" + field)}.matches("[aria-invalid=true]")`));
    }
    await screenshot(tab, "account-password-error");
    assert.deepEqual(await types(), ["password", "password", "password"]);
    await form(tab, disclosure + " form", { username: "ignored", current_password: password, new_password: updatedPassword, confirm_password: updatedPassword });
    await wait(() => tab.run("location.pathname === '/admin/login' && document.readyState === 'complete' && !!document.querySelector('.admin-auth')"));
    await form(tab, ".admin-auth form", { username: "rename-only", password: updatedPassword });
    try {
        await wait(() => tab.run("location.pathname === '/admin' && document.readyState === 'complete'"));
    } catch (error) {
        await screenshot(tab, "account-relogin-failure");
        throw error;
    }
}

async function checkWorkspace(tab) {
    const destinations = {
        ru: ["Открыть киоск", "Открыть ленту постов", "Открыть TV-экран"],
        en: ["Open kiosk", "Open post feed", "Open TV display"],
        de: ["Kiosk öffnen", "Beitragsfeed öffnen", "TV-Anzeige öffnen"],
    };
    const base = ["#account", "/admin/posts", "/admin/posts/3/edit", "/admin/tags", "/admin/diagnostics"];
    for (const [language, labels] of Object.entries(destinations)) {
        await open(tab, "/admin/settings", "#system-settings");
        await form(tab, "[data-logo-form]", { interface_language: language });
        await wait(() => tab.run(`document.documentElement.lang === '${language}' && location.hash === '#system-settings-result' &&
            !!document.querySelector('.admin-workspace > .workspace-nav + .settings-layout')`));
        assert.equal(await tab.run("document.querySelectorAll('#system-settings-result').length"), 1);
        assert.ok(await tab.run("!document.querySelector('.flash-stack')"));
        assert.equal(await tab.run("document.querySelectorAll('.workspace-nav').length"), 1);
        assert.deepEqual(await tab.run("[...document.querySelectorAll('.workspace-section-nav a')].map(a => a.hash)"),
            ["#system-settings", "#appearance-heading"]);
        assert.ok(await tab.run("document.getElementById('system-settings').nextElementSibling.matches('[data-appearance-editor]')"));
        const links = await tab.run("[...document.querySelectorAll('.workspace-display-links a')].map(a => [a.getAttribute('href'), a.textContent.trim()])");
        assert.deepEqual(links, ["/kiosk", "/kiosk/feed", "/tv"].map((url, index) => [url, labels[index]]));
        assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"));
        if (language === "ru") {
            await screenshot(tab, "system-settings");
            await tab.run("document.querySelector(\".workspace-section-nav a[href='#appearance-heading']\").focus()");
            for (const type of ["keyDown", "keyUp"])
                await tab.send("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
            await wait(() => tab.run("location.hash === '#appearance-heading'"));
            await screenshot(tab, "appearance");
        }
    }
    for (const item of base) {
        const route = item === "#account" ? "/admin" : item;
        const selector = item.endsWith("/edit") ? "[data-story-editor]" : ".admin-workspace";
        await open(tab, route, selector);
        assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"), route);
        if (item === "#account") await tab.run("document.querySelector('#account').scrollIntoView()");
        await screenshot(tab, route.slice(1).replaceAll("/", "-"));
    }
    const exportStatus = await tab.run("fetch(document.querySelector('a[href*=\"/diagnostics/download/\"]').href).then(response => response.status)");
    assert.equal(exportStatus, 200);
    await open(tab, "/admin/diagnostics?section=reports", ".admin-workspace");
    assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"));
    await screenshot(tab, "reports");
}

async function checkDisplayNavigation(tab) {
    const destinations = ["/kiosk", "/kiosk/feed", "/tv"];
    const selector = "[data-display-dialog]";
    const linkFor = path => `[data-display-link][href="${path}"]`;
    const opened = () => tab.run(`${element(selector)}?.open`);
    const account = () => open(tab, "/admin", "#account");
    const escape = async () => {
        for (const type of ["keyDown", "keyUp"])
            await tab.send("Input.dispatchKeyEvent", { type, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    };
    const openDialog = async path => {
        const link = linkFor(path);
        await click(tab, link);
        await wait(opened);
        assert.equal(await tab.run(`${element(selector + " h2")}.textContent`), await tab.run(`${element(link)}.textContent`));
    };
    const protectedStatus = () => tab.run("fetch('/admin', {redirect:'manual'}).then(response => response.status)");
    await open(tab, "/admin/settings", "#system-settings");
    await form(tab, "[data-logo-form]", { interface_language: "ru" });
    await wait(() => tab.run("document.documentElement.lang === 'ru' && location.hash === '#system-settings-result'"));
    await account();
    await openDialog("/kiosk");
    assert.ok(await tab.run(`${element(selector)}.getBoundingClientRect().width <= Math.min(464, innerWidth - 30)`));
    await screenshot(tab, "display-navigation");
    await escape();
    await wait(() => tab.run(`!${element(selector)}.open && document.activeElement === ${element(linkFor("/kiosk"))}`));
    await openDialog("/tv");
    await click(tab, "[data-display-cancel]");
    await wait(() => tab.run(`!${element(selector)}.open && document.activeElement === ${element(linkFor("/tv"))}`));
    await openDialog("/kiosk");
    await tab.run("document.querySelector('[data-display-logout]').elements.csrf_token.value = 'expired'");
    await click(tab, selector + ' [type="submit"]');
    await wait(() => tab.run(`${element(selector)}.open && !${element("[data-display-error]")}.hidden`));
    assert.equal(await protectedStatus(), 200);
    await click(tab, "[data-display-cancel]");

    for (const path of destinations) {
        await account();
        await openDialog(path);
        await click(tab, "[data-display-continue]");
        await wait(() => tab.run(`location.pathname === ${JSON.stringify(path)} && document.readyState === 'complete'`));
        assert.equal(await protectedStatus(), 200);
        if (path === "/kiosk/feed") {
            await tab.run("showChrome()");
            await click(tab, "[data-open-settings]");
            await wait(() => tab.run("!settingsPanel.hidden"));
            await click(tab, "[data-open-admin]");
            await wait(() => tab.run("credentialDialog.open && !credentialSubmit.disabled"));
            assert.equal(await tab.run("credentialPassword.type"), "password");
            await form(tab, "[data-credential-form]", { username: "rename-only", password: "wrong-kiosk-password" });
            await wait(() => tab.run("!credentialError.hidden && !credentialSubmit.disabled && attemptState.used === 1"));
            assert.equal(await tab.run("location.pathname"), "/kiosk/feed");
            await form(tab, "[data-credential-form]", { username: "rename-only", password: updatedPassword });
            await wait(() => tab.run("location.pathname === '/admin' && !!document.querySelector('#account')"));
        }
        await account();
        await openDialog(path);
        await click(tab, selector + ' [type="submit"]');
        await wait(() => tab.run(`location.pathname === ${JSON.stringify(path)} && document.readyState === 'complete'`));
        await tab.send("Page.navigate", { url: origin + "/admin" });
        await wait(() => tab.run("location.pathname === '/admin/login' && !!document.querySelector('.admin-auth')"));
        await form(tab, ".admin-auth form", { username: "rename-only", password: updatedPassword });
        await wait(() => tab.run("location.pathname === '/admin' && document.readyState === 'complete' && !!document.querySelector('#account')"));
    }

    await openDialog("/tv");
    const store = join(process.env.KIOSK_BROWSER_RUN_DIR, "store");
    const operation = "b".repeat(32);
    const journal = state => writeFileSync(join(store, "update-report.json"),
        JSON.stringify({ id: operation, state, prepared_admin: true }));
    writeFileSync(join(store, "update-intent.json"), JSON.stringify({ id: operation, previous: "a".repeat(32) }));
    journal("stop_requested");
    await wait(() => tab.run("document.querySelector('[data-admin-maintenance]').open"));
    assert.ok(await tab.run(`!${element(selector)}.open && document.querySelector("main").inert`));
    await tab.run(`${element(linkFor("/tv"))}.click(); ${element("[data-display-continue]")}.click()`);
    await escape();
    assert.ok(await tab.run("document.querySelector('[data-admin-maintenance]').open && location.pathname === '/admin'"));
    await wait(() => tab.run("fetch('/admin/update/status').then(response => response.json()).then(data => data.state === 'draining')"));
    const rejection = await tab.run(`Promise.all(["/admin/logout", "/admin/password/change"].map(url =>
        fetch(url, {method: "POST", headers: {Accept: "application/json"}, body: new URLSearchParams({
            csrf_token: document.querySelector('meta[name=csrf-token]').content, destination: "/tv",
        })}).then(response => [response.status, response.headers.get("X-Kiosk-Update")])
    ))`);
    assert.deepEqual(rejection, [[503, operation], [503, operation]]);
    await screenshot(tab, "display-navigation-maintenance");
    journal("cancelled");
    await wait(() => tab.run("!document.querySelector('[data-update-continue]').hidden"));
    await click(tab, "[data-update-continue]");
    await wait(() => tab.run("!document.querySelector('main').inert"));
    assert.equal(await protectedStatus(), 200);
    console.log(JSON.stringify({ mobile, accountActions: 2, displayDestinations: destinations, reauthenticatedInFeed: true,
        signOutErrorVisible: true, blockedDuringMaintenance: [503, 503] }));
}

async function checkHome(tab) {
    const sizes = [[320, 640], [740, 360], [1280, 720], [1366, 768], [1920, 1080]];
    const fit = `(() => {
        const rect = document.querySelector('.primary-action').getBoundingClientRect();
        return { right: rect.right, bottom: rect.bottom, contentWidth: document.documentElement.scrollWidth };
    })()`;
    for (const size of sizes) {
        await viewport(tab, size, size[0] < 800);
        await open(tab, "/kiosk", ".primary-action");
        const bounds = await tab.run(fit);
        assert.ok(bounds.right <= size[0] && bounds.bottom <= size[1] && bounds.contentWidth <= size[0],
            JSON.stringify({ size, bounds }));
        console.log(JSON.stringify({ size, bounds }));
        await screenshot(tab, "kiosk-" + size.join("x"));
    }
    await viewport(tab, layout);
    await open(tab, "/admin/settings", "#system-settings");
    const result = await tab.run(`fetch("/admin/settings", {method:"POST", body:new URLSearchParams({
        csrf_token:document.querySelector('[name=csrf_token]').value,
        site_title:"Kiosk".repeat(90), kiosk_heading:"LongHeading".repeat(32),
        kiosk_description:"A long description ".repeat(120), interface_language:"ru"
    })}).then(response => response.status)`);
    assert.equal(result, 200);
    await viewport(tab, [320, 620], true);
    await open(tab, "/kiosk", ".primary-action");
    assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight > innerHeight"));
    await tab.run("document.querySelector('.primary-action').scrollIntoView({block:'center'})");
    assert.ok((await tab.run(fit)).bottom <= 620);
    await viewport(tab, layout);
}

async function checkLogo(tab) {
    await open(tab, "/admin/settings", "[data-logo-settings]");
    const preview = "[data-logo-preview]";
    const previous = await tab.run(`${element(preview)}.getAttribute('src')`);
    const url = await tab.run(`(() => {
        const image = document.createElement('canvas');
        image.width = 800; image.height = 400;
        const paint = image.getContext('2d');
        paint.fillStyle = '#d53b1c'; paint.fillRect(0, 0, 375, 400);
        paint.fillStyle = '#4d56ed'; paint.fillRect(425, 50, 375, 300);
        return image.toDataURL();
    })()`);
    const file = join(process.env.KIOSK_BROWSER_RUN_DIR, "transparent-logo.png");
    writeFileSync(file, Buffer.from(url.split(",")[1], "base64"));
    const { root } = await tab.send("DOM.getDocument");
    const { nodeId } = await tab.send("DOM.querySelector", { nodeId: root.nodeId, selector: '[name="site_icon"]' });
    const load = () => tab.send("DOM.setFileInputFiles", { files: [file], nodeId });
    const cropReady = () => wait(() => tab.run("!!document.querySelector('[data-logo-dialog][open] .cropper-container .cropper-crop-box') && !document.querySelector('[data-reset-crop]').disabled"));
    const cropValue = () => tab.run(`${element("[name=site_icon_crop]")}.value`);
    const apply = () => tab.run("document.querySelector('[data-logo-dialog] form').requestSubmit()");
    await load();
    await cropReady();
    await click(tab, "[data-crop-cancel]");
    await wait(() => tab.run("!document.querySelector('[data-logo-dialog]').open && !document.querySelector('[name=site_icon]').files.length"));
    assert.equal(await cropValue(), "");
    assert.equal(await tab.run(`${element(preview)}.getAttribute('src')`), previous);
    await load();
    await cropReady();
    const corner = await point(tab, ".cropper-point.point-se");
    await gesture(tab, corner, { x: corner.x - 55, y: corner.y - 36 });
    await screenshot(tab, "logo-crop");
    await apply();
    await wait(() => cropValue());
    const selection = JSON.parse(await cropValue());
    assert.ok(selection[2] < 1000 && selection[3] < 1000, JSON.stringify(selection));
    assert.ok(await tab.run(`${element(preview)}.src.startsWith('data:image/png')`));
    const kioskLogo = () => tab.run("fetch('/kiosk').then(response => response.text()).then(html => new DOMParser().parseFromString(html, 'text/html').querySelector('.system-icon-image').getAttribute('src'))");
    const beforeSave = await kioskLogo();
    const version = await tab.run("fetch('/api/version').then(response => response.json()).then(data => data.web_version)");
    assert.ok(version);
    assert.equal(beforeSave, previous.startsWith("/static/uploads/icons/") ? previous : `/web/${version}${previous}`);
    const sameLogo = await tab.run(`(async () => {
        const responses = await Promise.all(${JSON.stringify([previous, beforeSave])}.map(path => fetch(path)));
        if (!responses.every(response => response.status === 200 && response.headers.get("Content-Type") === "image/png")) return false;
        const [preview, kiosk] = await Promise.all(responses.map(async response => new Uint8Array(await response.arrayBuffer())));
        return preview.length > 0 && preview.length === kiosk.length && preview.every((byte, index) => kiosk[index] === byte);
    })()`);
    assert.ok(sameLogo);
    await form(tab, "[data-logo-form]", { site_title: "Kiosk Light" });
    await wait(() => tab.run("document.querySelector('[data-logo-preview]')?.getAttribute('src').startsWith('/static/uploads/icons/')"));
    const saved = await kioskLogo();
    assert.notEqual(saved, beforeSave);
    assert.equal(saved, await tab.run(`${element(preview)}.getAttribute('src')`));
    const statusInView = selector => tab.run(`(() => {
        const node = ${element(selector)};
        const rect = node?.getBoundingClientRect();
        return document.activeElement === node && !!rect && rect.top >= 0 && rect.bottom <= innerHeight;
    })()`);
    await wait(() => statusInView("#system-settings-result"));
    await screenshot(tab, "settings-inline-success");
    await form(tab, "[data-logo-form]", { site_icon_crop: "[0,0,2000,1000]", site_title: "Rejected edit" });
    await wait(() => statusInView("#settings-logo-error"));
    assert.ok(await tab.run("!document.querySelector('.flash-stack') && document.querySelector('[name=site_icon]').matches('[aria-invalid=true]')"));
    assert.equal(await kioskLogo(), saved);
    await screenshot(tab, "settings-inline-logo-error");
    await click(tab, "[data-logo-edit]");
    await cropReady();
    await click(tab, "[data-reset-crop]");
    await apply();
    await wait(async () => await cropValue() === "[0,0,1000,1000]");
    assert.deepEqual(JSON.parse(await cropValue()), [0, 0, 1000, 1000]);
    assert.equal(await kioskLogo(), saved);
    await form(tab, "[data-logo-form]", {});
    await wait(() => tab.run(`document.querySelector('[data-logo-preview]')?.getAttribute('src') !== ${JSON.stringify(saved)} && document.querySelector('[data-logo-preview]')?.getAttribute('src').startsWith('/static/uploads/icons/')`));
    await open(tab, "/admin/posts/3/edit", "[data-story-editor]");
}

async function main() {
    const tab = await openTab();
    try {
        await viewport(tab, layout);
        await checkPasswordForms(tab);
        await checkWorkspace(tab);
        await checkDisplayNavigation(tab);
        await checkLogo(tab);
        await checkHome(tab);
    } finally {
        tab.disconnect();
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
