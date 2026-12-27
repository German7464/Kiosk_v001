const assert = require("node:assert/strict");
const { openTab, wait } = require("../tools/browser_checks/cdp.cjs");

async function prepare() {
    const meta = document.createElement("meta");
    meta.name = "viewport";
    meta.content = "width=device-width, initial-scale=1";
    document.head.append(meta);
    for (const name of ["driver", "training_spotlight"]) {
        await new Promise((resolve, reject) => {
            const sheet = document.createElement("link");
            sheet.rel = "stylesheet";
            sheet.href = "/static/css/" + name + ".css";
            sheet.onload = resolve;
            sheet.onerror = reject;
            document.head.append(sheet);
        });
        await new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = "/static/js/" + name + ".js";
            script.onload = resolve;
            script.onerror = reject;
            document.head.append(script);
        });
    }
    document.body.innerHTML = `
        <button id="outside">Other action</button>
        <div id="locked" inert></div>
        <form id="form">
            <section id="pair">
                <button id="group" type="button">All</button>
                <label><input id="hall" type="checkbox"><span>Hall</span></label>
                <label><input id="gallery" type="checkbox"><span>Gallery</span></label>
                <label><input id="archive" type="checkbox"><span>Archive</span></label>
            </section>
            <button type="submit" id="publish">Publish</button>
            <input id="text">
            <button type="button" id="select">Pick photo</button>
            <input id="file" type="file" hidden>
        </form>
        <dialog id="modal"><form method="dialog">
            <button type="button" id="wrong">Other</button>
            <button id="closeDialog">Apply</button>
        </form></dialog>
        <dialog data-crop-dialog id="crop">
            <div data-crop-stage id="stage">Crop</div>
            <button type="button" id="rotate">Rotate</button>
            <button type="button" id="apply">Apply</button>
        </dialog>
        <div id="scroll"><div></div><button id="deep">Deep</button></div>`;
    window.get = id => document.getElementById(id);
    window.counts = { denied: 0, success: 0, exits: 0, lost: 0, cancel: 0, key: 0 };
    for (const id of ["group", "outside", "wrong", "archive"]) {
        get(id).addEventListener("click", () => counts.denied++);
    }
    document.addEventListener("keydown", () => counts.key++);
    get("form").addEventListener("submit", event => { event.preventDefault(); counts.success++; });
    get("select").onclick = () => get("file").click();
    get("file").oncancel = () => counts.cancel++;
    get("scroll").style.cssText = "height:90px; overflow:auto";
    get("scroll").firstChild.style.height = "1600px";
    window.start = (anchor, ...targets) => {
        const card = document.createElement("section");
        card.setAttribute("aria-label", "Guidance");
        card.innerHTML = '<p>Choose an item</p><button id="back">Back</button><button id="stop">Stop</button>';
        const onExit = () => { counts.exits++; stopStep(); };
        card.querySelector("#stop").onclick = onExit;
        window.stopStep = TrainingSpotlight.show({
            anchor: anchor && get(anchor), targets: targets.map(get), card, onExit, onLost: () => counts.lost++,
        });
    };
    get("outside").focus();
}

async function main() {
    const tab = await openTab();
    const { send, run } = tab;
    const key = async (name, code, modifiers = 0) => {
        for (const type of ["rawKeyDown", "keyUp"]) {
            await send("Input.dispatchKeyEvent", { type, key: name, windowsVirtualKeyCode: code, modifiers });
        }
    };
    async function press(selector, touch = false, clickCount = 1) {
        const point = await run(`(() => {
            const r = document.querySelector("${selector}").getBoundingClientRect();
            return {x:r.x+r.width/2,y:r.y+r.height/2};
        })()`);
        if (touch) {
            await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [point] });
            await send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        } else {
            for (const type of ["mousePressed", "mouseReleased"]) {
                await send("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount });
            }
        }
    }
    async function show(...args) {
        await run(`start(...${JSON.stringify(args)})`);
        await wait(() => run("!!document.querySelector('.driver-overlay')"));
    }
    try {
        await tab.open(process.env.KIOSK_EDITOR_ORIGIN + "/_browser-test/ready", "document.body.textContent.length > 0");
        await run("(" + prepare + ")()");
        await send("Emulation.setTouchEmulationEnabled", { enabled: true });
        await show("pair", "hall", "gallery");
        await press("#outside");
        await press("#archive", true);
        await press("#group");
        await run("get('form').requestSubmit(get('publish')); get('group').click(); get('archive').focus()");
        assert.deepEqual(await run("[counts.denied, counts.success, get('group').inert]"), [0, 0, true]);
        await key("Tab", 9);
        assert.equal(await run("document.activeElement.id"), "hall");
        await key(" ", 32);
        assert.equal(await run("get('hall').checked"), true);
        await key("Tab", 9, 8);
        assert.equal(await run("document.activeElement.id"), "stop");
        await press("#gallery + span", true);
        await wait(() => run("get('gallery').checked"));
        await press("#gallery", false, 2);
        assert.deepEqual(await run("[get('gallery').checked, counts.key]"), [true, 0]);
        await run("stopStep(); stopStep()");
        assert.deepEqual(await run("[document.activeElement.id, get('locked').inert, document.querySelectorAll('[data-training-blocked]').length]"),
            ["outside", true, 0]);
        await show("publish", "publish");
        await press("#publish");
        assert.equal(await run("counts.success"), 1);
        await run("stopStep(); get('modal').showModal()");
        await show("closeDialog", "closeDialog");
        assert.equal(await run("get('modal').contains(get('stop'))"), true);
        await press("#wrong");
        await press("#closeDialog");
        assert.deepEqual(await run("[counts.denied, get('modal').open]"), [0, false]);
        await run("stopStep()");
        await show("deep", "deep");
        assert.equal(await run("get('scroll').scrollTop > 0 && getComputedStyle(get('scroll')).overflow === 'auto'"), true);
        await key("Escape", 27);
        assert.deepEqual(await run("[counts.exits,get('scroll').scrollTop]"), [1, 0]);
        await send("Page.setInterceptFileChooserDialog", { enabled: true, cancel: true });
        await show("select", "select", "file");
        await press("#select");
        await wait(() => run("counts.cancel===1"));
        assert.equal(await run("get('select').classList.contains('driver-active-element')"), true);
        await run("stopStep()");
        await send("Emulation.setDeviceMetricsOverride", { width: 1262, height: 624, mobile: false, deviceScaleFactor: 1 });
        await run("get('pair').style.cssText='position:fixed;left:309px;top:132px;width:880px;height:388px'");
        await show("pair");
        await run("get('stop').previousElementSibling.style.height='175px'");
        assert.equal(await run(`(async () => {
            const frames = new Set();
            for(let i=0; i<10; i++) {
                await new Promise(resolve => requestAnimationFrame(resolve));
                const panel = document.querySelector(".driver-popover").getBoundingClientRect();
                const target = get("pair").getBoundingClientRect();
                const button = get("stop").getBoundingClientRect();
                if (i < 3) continue;
                if (panel.right + 12 > target.left || panel.left < 0 || panel.bottom > innerHeight ||
                    !get("stop").contains(document.elementFromPoint(button.left + button.width/2, button.top + button.height/2))) return false;
                frames.add([panel.x,panel.y,panel.width,panel.height].join(","));
            }
            return frames.size === 1;
        })()`), true, "Large list keeps its action and help side by side");
        await run("stopStep(); get('pair').removeAttribute('style'); delete HTMLElement.prototype.inert");
        for (const [width, height] of [[360, 720], [360, 320], [720, 360]]) {
            await send("Emulation.setDeviceMetricsOverride", { width, height, mobile: true, deviceScaleFactor: 2 });
            await show("text", "text");
            await press("#text", true);
            assert.equal(await run("document.activeElement.id"), "text", "Tap focus at " + width + "x" + height);
            await run("get('text').setSelectionRange(get('text').value.length, get('text').value.length)");
            await send("Input.insertText", { text: "Урок" });
            console.log("Input", width, height, await run("get('text').value.length"));
            await press("#archive");
            assert.deepEqual(await run("[get('archive').getAttribute('tabindex'), counts.denied]"), ["-1", 0]);
            assert.equal(await run(`(() => {
                const panel = document.querySelector(".driver-popover").getBoundingClientRect();
                const input = get("text").getBoundingClientRect();
                return panel.bottom <= innerHeight && panel.left >= 0 && panel.right <= innerWidth &&
                    (panel.left > input.right || panel.top > input.bottom || panel.bottom < input.top);
            })()`), true);
            await run("stopStep()");
            await run("get('crop').showModal()");
            await show("stage", "stage", "rotate", "apply");
            assert.equal(await run(`(() => {
                const panel = document.querySelector(".driver-popover").getBoundingClientRect();
                return panel.bottom <= get("crop").getBoundingClientRect().top &&
                    ["stop","rotate","apply"].every(id => {
                        const button = get(id);
                        const b = button.getBoundingClientRect();
                        return button.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
                    });
            })()`), true, "Crop tools at " + width + "x" + height);
            await run("stopStep(); get('crop').close()");
            assert.equal(await run("get('crop').hasAttribute('data-training-crop')"), false);
        }
        assert.equal(await run("get('text').value"), "Урок".repeat(3));
        await show(null);
        await press("#stop");
        assert.equal(await run("counts.exits"), 2);
        await show("group", "group");
        await run("get('group').remove()");
        await wait(() => run("counts.lost === 1"));
        assert.deepEqual(await run("[document.querySelector('.driver-overlay'),get('archive').getAttribute('tabindex')]"), [null,null]);
        await press("#outside");
        assert.equal(await run("counts.denied"), 1);
        console.log("Pointer, touch, tab order, submit, dialog, file cancel, scroll, viewport, loss and cleanup passed.");
    } finally { tab.disconnect(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
