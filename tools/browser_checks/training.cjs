const assert = require("node:assert/strict");
const fs = require("node:fs");
const { openTab, wait } = require("./cdp.cjs");

const phase = process.argv[2] || "full";
const waitScale = process.env.KIOSK_SLOW_GUEST === "1" ? 3 : 1;
const stateFile = process.env.KIOSK_TRAINING_STATE;
const site = () => JSON.parse(fs.readFileSync(stateFile, "utf8"));
const caption = "Мастерская • четверг в 15:00";
let page;
let checking = "management";

async function observe(code, seconds = 20) {
    try {
        return await wait(async () => {
            try { return await page.run(code); } catch { return false; }
        }, seconds * waitScale);
    } catch {
        throw new Error("Missing " + code.slice(0, 100));
    }
}

async function step(name) {
    checking = "step_" + name;
    await observe('document.querySelector(".training-card")?.dataset.step === ' + JSON.stringify(name));
    console.log("step", name);
}

async function click(selector) {
    checking = "click_" + selector.replace(/[^a-z0-9]/gi, "_");
    const point = await observe(`(async () => {
        const node = document.querySelector(${JSON.stringify(selector)});
        if (document.readyState !== "complete" || !node || node.disabled || !node.getClientRects().length ||
            node.closest("[inert]")) return false;
        const box = node.getBoundingClientRect();
        const x = box.left + box.width / 2, y = box.top + box.height / 2;
        if (!node.contains(document.elementFromPoint(x, y))) {
            node.scrollIntoView({block:"center",behavior:"instant"});
            return false;
        }
        for (let frame = 0; frame < 3; frame++) {
            await new Promise(resolve => requestAnimationFrame(resolve));
            const rect = node.getBoundingClientRect();
            if (!node.isConnected || node.disabled || node.closest("[inert]") ||
                rect.left !== box.left || rect.top !== box.top || rect.width !== box.width || rect.height !== box.height ||
                !node.contains(document.elementFromPoint(x, y))) return false;
        }
        return { x, y };
    })()`, 8);
    await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...point, button: "none" });
    await observe(`(() => {
        const node = document.querySelector(${JSON.stringify(selector)});
        return node && !node.disabled && !node.closest("[inert]") &&
            node.contains(document.elementFromPoint(${point.x}, ${point.y}));
    })()`, 4);
    await page.send("Input.dispatchMouseEvent", { type: "mousePressed", ...point, button: "left", clickCount: 1 });
    await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...point, button: "left", clickCount: 1 });
}

const command = id => click("[data-command=" + id + "]");
const next = () => command("next");

async function enter() {
    await click("[data-training-menu]");
    await click("[data-chapter=publish]");
    await step("create");
    await click("[data-training-create]");
    await step("text");
}

async function display(role, text) {
    checking = "display_" + role;
    const port = await wait(() => site().ports[role], 30 * waitScale);
    const original = process.env.KIOSK_BROWSER_WS;
    process.env.KIOSK_BROWSER_WS = "ws://127.0.0.1:" + port;
    const screen = await openTab();
    process.env.KIOSK_BROWSER_WS = original;
    try {
        await wait(() => screen.run(`document.querySelector("[data-tv-description]")?.innerText.includes(${JSON.stringify(text)})
            && [...document.querySelectorAll("[data-tv-image] img")].some(image =>
                image.naturalWidth > 200 && image.getClientRects().length && getComputedStyle(image).visibility === "visible")
            && !document.querySelector("[data-tv-card]").hidden`), 45 * waitScale);
        console.log(role, "image + caption");
    } finally { screen.disconnect(); }
}

async function publish() {
    if (phase === "slow-save") {
        await page.run(`(() => {
            const original = window.fetch;
            const pending = new Promise(resolve => { window.releaseDraft = resolve; });
            window.fetch = async (path, options) => {
                const response = await original(path, options);
                if (String(path).endsWith("/draft") && !window.draftHeld) {
                    window.draftHeld = true;
                    await pending;
                }
                return response;
            };
            const editor = document.querySelector("[data-practice]").practice;
            const sample = editor.example;
            editor.example = file => {
                window.offeredDuringSave = !!editor.snapshot().unknown;
                return sample(file);
            };
        })()`);
    }
    await click("textarea[name=short_description]");
    await page.send("Input.insertText", {text:caption});
    if (phase === "slow-save") await observe("window.draftHeld");
    await command("done");
    await step("photo");
    await command("example");
    if (phase === "slow-save") {
        await observe("window.offeredDuringSave");
        await page.run("window.releaseDraft()");
        await observe('document.querySelector("[data-practice]").practice.snapshot().state.frames.length === 1', 10);
        console.log("one image after delayed caption acknowledgement");
    }
    await step("save");
    if (phase === "revisit") {
        const draft = () => page.run(`(() => {
            const { frames, revision, text } = document.querySelector("[data-practice]").practice.snapshot().state;
            return { revision, text, count: frames.length, image: frames[0]?.source };
        })()`);
        const first = await draft();
        assert.ok(first.revision && first.count === 1 && first.text === caption);
        await command("back");
        await step("photo");
        await observe('document.querySelector("[data-command=done]")?.innerText.length > 0');
        await command("back");
        await step("text");
        await click("textarea[name=short_description]");
        await command("done");
        await step("save");
        assert.deepEqual(await draft(), first);
        console.log("one unchanged image and revision after revisiting the caption");
        await command("back");
        await step("photo");
        await command("back");
        await step("text");
        await page.run(`(() => {
            const original = window.fetch;
            const gate = new Promise(resolve => { window.releaseCaption = resolve; });
            window.fetch = async (path, options) => {
                const response = await original(path, options);
                if (String(path).endsWith("/draft") && !window.editHeld) {
                    window.editHeld = true;
                    await gate;
                }
                return response;
            };
        })()`);
        await click("textarea[name=short_description]");
        await page.send("Input.dispatchKeyEvent", { type:"keyDown", key:"End", code:"End", windowsVirtualKeyCode:35 });
        await page.send("Input.dispatchKeyEvent", { type:"keyUp", key:"End", code:"End", windowsVirtualKeyCode:35 });
        await page.send("Input.insertText", {text:"!"});
        await observe("window.editHeld");
        await command("done");
        await step("photo");
        await observe('document.querySelector("[data-editor-save]").closest("[inert]") !== null');
        await page.run("window.releaseCaption()");
        await step("save");
        const edited = await draft();
        assert.ok(edited.revision !== first.revision && edited.count === 1 && edited.image === first.image);
        assert.equal(edited.text, caption + "!");
        console.log("edited caption acknowledged before reuse, background blocked");
    }
    await click("[data-editor-save]");
    await step("preview");
    await click("[data-editor-preview]");
    await step("close");
    await click("[data-admin-preview-modal] form button");
    await step("targets");
    assert.equal(await page.run('document.querySelector("[data-screen-preset]").closest("[inert]") !== null'), true);
    assert.equal(await page.run('document.querySelectorAll("[data-screen-mode]").length'), 2);
    await click("[data-screen-mode]:not(:checked)");
    await observe('document.querySelectorAll("[data-screen-mode]:checked").length === 1');
    await click("[data-screen-mode]:not(:checked)");
    await step("send");
    await click("[data-publish-button]");
    await step("delivery");
    checking = "first_receipt";
    await observe('document.querySelector("[data-received]")?.dataset.received === "1"', 65);
    const first = await wait(() => site().posts.find(post => post.selected === 2 && post.applied === 1), 8);
    console.log("one", first.event_id, first.version);
    if (site().ports.standby) await display("standby", "Галерея");
    checking = "second_receipt";
    if (phase === "early") {
        await capture("first-receipt");
        await next();
        await step("check");
        await command("received1");
        await observe('!document.querySelector(".training-card [data-note]").hidden');
    } else await observe('document.querySelector("[data-received]")?.dataset.received === "2"', 95);
    await wait(() => site().posts.find(post => post.event_id === first.event_id &&
        post.version === first.version && post.selected === 2 && post.applied === 2), phase === "early" ? 95 : 8);
    assert.equal(site().posts.filter(item => item.selected === 2).length, 1);
    console.log("two", first.event_id, first.version);
    await display("hall", caption);
    await display("gallery", caption);
    await display("control", "Архив");
}

async function capture(name) {
    const directory = process.env.KIOSK_TRAINING_SHOTS;
    if (!directory) return;
    const result = await page.send("Page.captureScreenshot", {format:"png"});
    fs.writeFileSync(require("node:path").join(directory, name + ".png"), Buffer.from(result.data, "base64"));
}

async function introduction() {
    await click("[data-training-menu]");
    await click("[data-training-settings]");
    await observe('document.querySelector(".training-settings").open');
    await capture("settings");
    await click("[data-ink='#ffcc33']");
    await click("[data-settings-action=save]");
    await observe('!document.querySelector(".training-settings").open');
    await click("[data-training-action=start]");
    await step("menu");
    await observe('TrainingSettings.value.color === "#ffcc33"');
    await click("[data-training-menu]");
    await command("choose");
    await step("controls");
    await command("more");
    await command("settings");
    await click("[name=dim]");
    await click("footer [data-settings-action=cancel]");
    await step("find");
    assert.equal(await page.run("TrainingSettings.value.dim"), true);
    await capture("devices");
    await require("./training_scenarios.cjs").devices({page,step,click,observe});
    await step("create");
    await capture("first-post");
    await click("[data-training-create]");
    await step("text");
}

async function rest() {
    if (phase === "early") {
        await command("refresh");
        await observe('document.querySelector("[data-training-result]").textContent.includes("2 / 2")');
        await capture("delivered");
    } else {
        await capture("delivered");
        await next();
        await step("check");
    }
    if (phase === "editor") {
        await command("more");
        await command("section");
        await require("./training_editor.cjs")({page,step,click,command,observe});
        return;
    }
    await command("received2");
    await step("offline");
    await capture("offline");
    await command("sendAgain");
    await observe('!document.querySelector(".training-card [data-note]").hidden');
    await command("keep");
    await step("restore");
    await capture("restore");
    await click("[data-restore-copy]");
    await observe('document.querySelector("textarea[name=short_description]").value.length > 0');
    await click("[data-editor-save]");
    await require("./training_editor.cjs")({page,step,click,command,observe});
    const scenes = require("./training_scenarios.cjs");
    await scenes.display({page,step,click,observe});
    await scenes.service({page,step,click,observe});
    await observe('document.querySelector(".training-finish")?.hidden === false');
    const outcomes = await page.run('JSON.parse(document.getElementById("training-data").textContent).current');
    const counts = Object.values(outcomes).reduce((acc, key) => {
        acc[key] = (acc[key] || 0) + 1;
        return acc;
    }, {});
    console.log("outcomes", counts);
    if (phase === "full" || phase === "early") {
        assert.equal(Object.keys(outcomes).length, 58);
        assert.equal(counts.done + counts.demonstrated, 58);
        assert.equal(await page.run('document.querySelector(".training-finish h2").textContent'), "Обучение завершено!");
    }
    await capture("summary");
    await observe('!document.querySelector("[data-training-action=resume]")');
    await click("[data-training-details]");
    await observe('!document.querySelector("[data-training-result-list]").hidden');
    await click("[data-training-finish]");
    await observe('location.pathname === "/admin/posts" && !document.querySelector("main[inert], .driver-overlay")');
}

async function main() {
    page = await openTab();
    try {
        await observe('document.readyState === "complete" && location.pathname === "/admin/posts" && document.querySelector("[data-training-menu]") !== null');
        if (phase === "resume") {
            await click("[data-training-menu]");
            checking = "training_menu";
            await observe('document.readyState === "complete" && !!document.querySelector(".training-chapters [data-chapter=publish]")');
            await click("[data-training-action=resume]");
            await step("text");
        } else if (phase === "full" || phase === "early") await introduction();
        else await enter();
        if (phase === "pause") {
            await command("exit");
            await observe('location.pathname === "/admin/posts" && !document.querySelector("main[inert], .driver-overlay")');
            return;
        }
        await publish();
        await rest();
        console.log("complete");
    } catch (error) {
        await capture("failure").catch(() => {});
        console.log("waiting", checking);
        console.log("screen", await page.run(`[
            document.readyState === "complete", location.pathname === "/admin/posts",
            !!document.querySelector("[data-training-menu]"), !!document.querySelector("[data-training-action=resume]"),
            !!document.querySelector("[data-practice]"), !!document.querySelector("[data-training-error]:not([hidden])"),
            !!document.querySelector(".training-error"), !!document.querySelector("dialog[open]")
        ].map(Number).join("")`).catch(() => "unavailable"));
        console.log(await page.run(`JSON.stringify({card:document.querySelector(".training-card")?.dataset.step,
            error:document.querySelector(".training-error")?.innerText.slice(0,110),
            status:document.querySelector("[data-editor-status]")?.innerText,
            dialog:document.querySelector("dialog[open]")?.className})`).catch(() => "unavailable"));
        throw error;
    } finally { page.disconnect(); }
}

main().catch(error => { console.error(error.message.slice(0, 160)); process.exitCode = 1; });
