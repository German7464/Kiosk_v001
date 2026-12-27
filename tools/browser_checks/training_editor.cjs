const assert = require("node:assert/strict");

module.exports = async function editorChecks({page, step, click, command, observe}) {
    async function key(name, number, commands = []) {
        const base = {key: name, code: name, windowsVirtualKeyCode: number};
        await page.send("Input.dispatchKeyEvent", {type: "keyDown", ...base, commands});
        await page.send("Input.dispatchKeyEvent", {type: "keyUp", ...base});
    }

    async function replace(selector, text) {
        await click(selector);
        await key("a", 65, ["selectAll"]);
        await page.send("Input.insertText", {text});
    }

    async function interruptMaterial(action, selector) {
        return page.run(`(() => {
            const data = JSON.parse(document.getElementById("training-data").textContent);
            const target = document.querySelector(${JSON.stringify(selector)}).form.action;
            const action = ${JSON.stringify(action)};
            const original = window.fetch;
            let posted = false;
            function interrupt(stage) {
                window.fetch = original;
                window.interruptedMaterial = stage;
                throw new TypeError("Unavailable");
            }
            window.fetch = async (path, options) => {
                if (String(path) === target && options?.method === "POST") {
                    if (action === "hide") return interrupt("before");
                    const reply = await original(path, options);
                    if (reply.ok && action === "delete") return interrupt("after");
                    posted = reply.ok;
                    return reply;
                }
                if (posted && String(path) === data.prefix + "/status") return interrupt("status");
                return original(path, options);
            };
            return { post: data.state.post, version: data.state.version };
        })()`);
    }

    async function recoverMaterial(action, prior) {
        await observe("Boolean(document.querySelector('.training-error [data-command=retry]'))");
        const fresh = await page.run(`(async () => {
            const data = JSON.parse(document.getElementById("training-data").textContent);
            const state = await (await fetch(data.prefix + "/status")).json();
            return { stage: window.interruptedMaterial, post: state.post, version: state.version,
                shown: state.shown, deleted: state.deleted };
        })()`);
        if (action === "hide") {
            assert.equal(fresh.stage, "before");
            assert.equal(fresh.post, prior.post);
            assert.equal(fresh.version, prior.version);
            await command("retry");
            await step("hide");
            await click("[data-training-toggle]");
        } else if (action === "show") {
            assert.equal(fresh.stage, "status");
            assert.equal(fresh.post, prior.post);
            assert.equal(fresh.version, prior.version + 1);
            assert.equal(fresh.shown, true);
            await command("retry");
        } else {
            assert.equal(fresh.stage, "after");
            assert.equal(fresh.post, 0);
            assert.equal(fresh.deleted, prior.post);
            await page.send("Page.reload");
            await step("touch");
            await command("back");
            await step("delete");
            assert.ok(await page.run(`document.querySelector(".training-card p").textContent ===
                JSON.parse(document.getElementById("training-data").textContent).labels.postDeleted`));
            await command("next");
        }
        console.log("material interruption", action, fresh.stage);
    }

    async function preferences(dialog) {
        await command("more");
        await command("settings");
        await observe("document.querySelector('.training-settings').open");
        await click("input[name=dim]");
        await click("footer [data-settings-action=cancel]");
        await observe("!document.querySelector('.training-settings').open");
        assert.ok(await page.run("document.querySelector('" + dialog + "').open && document.querySelectorAll('.driver-overlay').length === 1"));
    }

    await step("photo");
    await command("example");
    await step("crop");
    await click("[data-edit-crop]");
    await step("zoom");
    await preferences("[data-crop-dialog]");
    await click("[data-crop-zoom='0.15']");
    await step("rotate");
    await click("[data-crop-rotate]");
    await step("apply");
    await click("[data-crop-dialog] button[value=apply]");
    await step("story");
    await click("input[name=mode][value=story]");
    await step("second");
    await command("example");
    await step("sequence");
    if (process.argv[2] === "editor") {
        await command("back");
        await step("second");
        await command("done");
        await step("sequence");
    }
    const model = () => page.run("document.querySelector('[data-practice]').practice.snapshot().state");
    const before = await model();
    assert.equal(before.frames.length, 2);
    assert.equal(before.frames[0].rotation, 90);
    assert.ok(before.frames[0].crop[2] < 1000);
    await click("[data-move]:enabled");
    await step("duration");
    assert.equal((await model()).frames[0].source, before.frames[1].source);
    await replace("input[name=duration]", "3");
    await command("done");
    await step("timeline");
    assert.equal((await model()).frames[0].duration, 3000);
    await click("[data-story-cursor]");
    if (await page.run("document.querySelector('.training-card')?.dataset.step === 'timeline'")) await key("End", 35);
    await step("sound");
    await command("example");
    await step("music");
    await click("[data-select-audio]");
    await step("loop");
    if (process.argv[2] === "editor") {
        for (const prior of ["music", "sound", "timeline"]) {
            await command("back");
            await step(prior);
        }
        const point = await page.run(`(() => {
            const node = document.querySelector("[data-story-cursor]");
            const box = node.getBoundingClientRect();
            return {x: box.left + box.width * (node.valueAsNumber < 3000 ? 0.9 : 0.1), y: box.top + box.height / 2};
        })()`);
        await page.send("Input.dispatchMouseEvent", { type: "mousePressed", ...point, button: "left", clickCount: 1 });
        await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...point, button: "left", clickCount: 1 });
        await step("loop");
    }
    await click("[data-loop-audio]");
    await step("playback");
    assert.ok((await model()).audio.loop);
    await click("[data-play-start]");
    await step("preview");
    await click("[data-editor-preview]");
    await step("tv");
    await preferences("[data-admin-preview-modal]");
    await click("[data-preview-screen=tv]");
    await step("close");
    await click("[data-admin-preview-modal] form button");
    await step("edit");
    await click("[data-training-edit]");
    await step("change");
    await replace("textarea[name=short_description]", "Workshop 18:30");
    await command("done");
    await step("search");
    await click("[data-tag-search]");
    await page.send("Input.insertText", { text: "Expo" });
    await step("assign");
    await click("[data-tag-name=expo] input");
    await step("order");
    if (process.argv[2] === "editor") {
        await command("back");
        await step("assign");
        await command("done");
        await step("order");
    }
    await replace("input[name=sort_order]", "2");
    await command("done");
    await step("revise");
    assert.equal((await model()).sort, 2);
    assert.equal((await model()).tags.length, 1);
    await click("[data-publish-button]");
    await step("verify");
    await command("poster");
    for (const id of ["hide", "show", "delete"]) {
        await step(id);
        const selector = id === "delete" ? "[data-training-delete]" : "[data-training-toggle]";
        const prior = process.env.KIOSK_TRAINING_MATERIAL_RETRY === "1" && await interruptMaterial(id, selector);
        await click(selector);
        if (id === "delete") {
            await click("[data-remove-cancel]");
            await step("delete");
            await click("[data-training-delete]");
            await click("[data-remove-confirm]");
        }
        if (prior) await recoverMaterial(id, prior);
    }
};
