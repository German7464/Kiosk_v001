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
    return tab.run(`(() => {
        const node = ${element(selector)};
        node.scrollIntoView({block:'center', behavior:'instant'});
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
    const target = await point(tab, selector);
    await sleep(100);
    await gesture(tab, target);
}

async function open(tab, route, selector) {
    await tab.open(origin + route, `!!${element(selector)} && document.readyState === 'complete'`);
}

async function form(tab, selector, fields) {
    await tab.run(`(() => {
        const form = ${element(selector)};
        for (const [name, value] of Object.entries(${JSON.stringify(fields)})) form.elements[name].value = value;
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
    await wait(() => tab.run("location.pathname === '/admin' && location.hash === '#account' && document.readyState === 'complete' && !!document.querySelector('#current_password')"));
    const disclosure = "[data-password-disclosure]";
    const summary = disclosure + " summary";
    assert.ok(await tab.run(`!${element(disclosure)}.open && ${element("#new_password")}.matches(":disabled")`));
    await viewport(tab, mobile ? [390, 365] : layout);
    await tab.run("document.querySelector('#current_password').focus()");
    assert.ok(await tab.run("document.documentElement.scrollWidth <= innerWidth"));
    await screenshot(tab, "account-collapsed");
    await viewport(tab, layout);
    if (mobile) {
        await click(tab, summary);
    } else {
        await tab.run(`${element(summary)}.focus()`);
        for (const type of ["keyDown", "keyUp"])
            await tab.send("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    }
    await wait(() => tab.run(`${element(disclosure)}.open && !${element("#new_password")}.matches(":disabled")`));
    const names = ["current_password", "new_password", "confirm_password"];
    const types = () => tab.run("Array.from(document.querySelectorAll('.workspace-password-field > input'), field => field.type)");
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
    await click(tab, summary);
    await wait(() => tab.run(`!${element(disclosure)}.open && ${element("#new_password")}.matches(":disabled") &&
        !new FormData(document.querySelector(".workspace-form")).has("change_password")`));
    await form(tab, ".workspace-form", { username: "rename-only", current_password: password, new_password: updatedPassword, confirm_password: updatedPassword });
    await wait(() => tab.run("location.pathname === '/admin/login' && !!document.querySelector('.admin-auth')"));
    await form(tab, ".admin-auth form", { username: "rename-only", password });
    await wait(() => tab.run("location.pathname === '/admin' && !!document.querySelector('[data-password-disclosure]')"));
    await click(tab, summary);
    await wait(() => tab.run(`!${element("#new_password")}.matches(":disabled")`));
    for (const [newValue, confirmation, field] of [["short", "short", "new_password"], [updatedPassword, "mismatch", "confirm_password"]]) {
        await form(tab, ".workspace-form", { username: "release-operator", current_password: password, new_password: newValue, confirm_password: confirmation });
        await wait(() => tab.run(`${element(disclosure)}.open && ${element("#" + field + "-error")}?.matches("[role=alert]")`));
        assert.ok(await tab.run(`${element("#" + field)}.matches("[aria-invalid=true]")`));
    }
    await screenshot(tab, "account-password-error");
    assert.deepEqual(await types(), ["password", "password", "password"]);
    await form(tab, ".workspace-form", { username: "release-operator", current_password: password, new_password: updatedPassword, confirm_password: updatedPassword });
    await wait(() => tab.run("location.pathname === '/admin/login' && !!document.querySelector('.admin-auth')"));
    await form(tab, ".admin-auth form", { username: "release-operator", password: updatedPassword });
    await wait(() => tab.run("location.pathname === '/admin'"));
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
    assert.equal(await kioskLogo(), previous);
    await form(tab, "[data-logo-form]", { site_title: "Kiosk Light" });
    await wait(() => tab.run("document.querySelector('[data-logo-preview]')?.getAttribute('src').startsWith('/static/uploads/icons/')"));
    const saved = await kioskLogo();
    assert.notEqual(saved, previous);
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
