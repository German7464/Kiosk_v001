const assert = require("node:assert/strict");

const action = (click, id) => click('[data-scene-action="' + id + '"]');

async function key(page, key, keyCode) {
    const event = { key, code: key, windowsVirtualKeyCode: keyCode };
    await page.send("Input.dispatchKeyEvent", { type: "keyDown", ...event });
    await page.send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
}

async function devices({ click, step, page, observe }) {
    const choose = id => action(click, id);
    await step("find");
    await choose("search");
    await choose("library");
    await observe('document.querySelector(".training-card[data-step=find] [data-note]:not([hidden])") !== null');
    await choose("museum");
    await step("manual");
    for (const [field, text] of [["host", "192.0.2.14"], ["port", "8443"]]) {
        await click("[data-entry=" + field + "]");
        await page.send("Input.insertText", { text });
    }
    await choose("connect");
    await step("approval");
    await choose("match");
    await choose("approve");
    await step("management");
    await choose("request");
    await choose("match");
    await choose("continue");
    await step("status");
    await click("[data-training-screens]");
    await observe('document.querySelectorAll("[data-training-scenarios] [data-online]").length === 2');
    const count = await page.run('document.querySelectorAll("[data-training-scenarios] [data-online=true]").length');
    await choose("count-" + count);
}

async function display({ click, step, page, observe }) {
    const choose = id => action(click, id);
    await step("touch");
    await click("[data-training-feed]");
    await choose("continue");
    await step("turn");
    await choose("next");
    await choose("continue");
    await step("filter");
    await choose("filter");
    await choose("continue");
    await step("story");
    await choose("pause");
    await choose("play");
    await step("volume");
    const simulateBlock = process.argv[2] === "early";
    if (simulateBlock) {
        await observe('document.querySelector("[data-scene-level]") !== null');
        await page.run(`(() => {
            const frame = document.querySelector("[data-training-scenarios] iframe").contentWindow;
            frame.TrainingPlayer.volume(0);
            const media = frame.HTMLMediaElement.prototype;
            const play = media.play;
            media.play = () => Promise.reject(new DOMException("Gesture required", "NotAllowedError"));
            window.restorePlayer = () => { media.play = play; };
        })()`);
    }
    await click("[data-scene-level]");
    if (simulateBlock) {
        await observe('document.querySelector("[data-scene-action=enable-sound]") !== null');
        assert.equal(await page.run('document.querySelector("[data-scene-action=continue]") === null'), true);
        await page.run("window.restorePlayer()");
        await choose("enable-sound");
    }
    await choose("continue");
    await step("tv");
    await click("[data-training-tv]");
    await observe('document.querySelector("[data-scene-action=portrait]") !== null', 18);
    await choose("portrait");
    await step("exit");
    await choose("expand");
    await observe('!!document.querySelector("[data-training-scenarios][data-expanded]")');
    await choose("collapse");
    await observe('!document.fullscreenElement && !document.querySelector("[data-training-scenarios][data-expanded]")');
}

async function service({ click, step, page, observe }) {
    const choose = id => action(click, id);
    await step("settings");
    await choose("settings");
    const original = await page.run("document.documentElement.lang");
    const theme = await page.run("document.documentElement.dataset.themeTone");
    await choose(theme === "dark" ? "classic" : "dark");
    await choose("continue");
    await step("language");
    await choose(original === "en" ? "de" : "en");
    assert.notEqual(await observe('document.querySelector(".scenario-sample")?.lang'), original);
    await choose("original");
    await step("access");
    await choose("save");
    await observe('!!document.querySelector(".training-card[data-step=access] [data-note]:not([hidden])")');
    await click("[data-grant=remove]");
    await choose("save");
    await step("logs");
    await choose("diagnostics");
    await choose("training");
    await observe('!!document.querySelector("[data-scene-run]")');
    await page.run('document.querySelector("[data-scene-run]").focus()');
    await key(page, "ArrowDown", 40);
    await choose("continue");
    await step("updates");
    assert.deepEqual(await page.run("[document.documentElement.lang,document.documentElement.dataset.themeTone]"), [original, theme]);
    await choose("updates");
    await choose("android");
}

module.exports = { devices, display, service };
