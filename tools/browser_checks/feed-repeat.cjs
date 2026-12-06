const assert = require("node:assert/strict");
const { openTab, wait } = require("./cdp.cjs");

async function main() {
    const tab = await openTab();
    const mobile = process.argv.includes("mobile");
    const route = process.env.KIOSK_EDITOR_ORIGIN + "/kiosk/feed";
    const key = async (value, code, windowsVirtualKeyCode) => {
        for (const type of ["keyDown", "keyUp"]) await tab.send("Input.dispatchKeyEvent", { type, key: value, code, windowsVirtualKeyCode });
    };
    const state = () => tab.run("({ id: events[currentEventIndex]?.id, story: kioskStory?.snapshot() })");
    const point = () => tab.run(`(() => {
        const {x,y,width,height} = document.querySelector("[data-repeat-post]").getBoundingClientRect();
        return {x:x+width/2,y:y+height/2};
    })()`);
    const tap = async ({x, y}) => {
        if (mobile) {
            await tab.send("Input.dispatchTouchEvent", {type:"touchStart", touchPoints:[{x,y}]});
            await tab.send("Input.dispatchTouchEvent", {type:"touchEnd", touchPoints:[]});
        } else {
            for (const type of ["mousePressed", "mouseReleased"])
                await tab.send("Input.dispatchMouseEvent", {type, x, y, button:"left", clickCount:1});
        }
    };
    const verticalSwipe = async () => {
        if (!mobile) {
            await tab.send("Input.dispatchMouseEvent", {type:"mouseWheel", x:170, y:240, deltaX:0, deltaY:180});
            return;
        }
        await tab.send("Input.dispatchTouchEvent", {type:"touchStart", touchPoints:[{x:170,y:240}]});
        await tab.send("Input.dispatchTouchEvent", {type:"touchMove", touchPoints:[{x:170,y:130}]});
        await tab.send("Input.dispatchTouchEvent", {type:"touchEnd", touchPoints:[]});
    };
    const ready = "!!document.querySelector('[data-repeat-post]:enabled')";
    try {
        if (mobile) {
            await tab.send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:true});
            await tab.send("Emulation.setTouchEmulationEnabled", {enabled:true});
        }
        await tab.open(route, ready);
        assert.equal((await state()).id, 3);
        await tap({x:180,y:220});
        await tap(await point());
        assert.equal(await tab.run("repeatButton.getAttribute('aria-pressed')"), "true");
        await tab.run("feedScroll.focus()");
        await key("ArrowDown", "ArrowDown", 40);
        await verticalSwipe();
        assert.equal((await state()).id, 3);

        const cycles = [];
        for (let cycle = 0; cycle < 3; cycle++) {
            const start = await wait(async () => {
                const {story} = await state();
                if (story.slide === 1 && story.audio.state === "playing" && story.audio.currentTime < 9.15) return story.audio.currentTime;
            }, 15);
            cycles.push(start);
            if (cycle < 2) await wait(async () => {
                const {story} = await state();
                return story.slide === 2 && story.audio.state === "stopped";
            }, 13);
        }
        await tab.run("showChrome(); repeatButton.focus()");
        await tab.saveImage("repeat-story");
        await key(" ", "Space", 32);
        assert.equal(await tab.run("repeatButton.getAttribute('aria-pressed')"), "false");
        assert.equal((await state()).id, 3);
        await tab.run("feedScroll.focus()");
        await key("ArrowDown", "ArrowDown", 40);
        await wait(async () => (await state()).id === 1);
        await tab.run("showChrome()");
        await tap(await point());
        await tab.run("window.pinnedMedia = document.querySelector('[data-event-card] .post-feed-media')");
        await verticalSwipe();
        await tab.run("feedScroll.focus()");
        await key("ArrowDown", "ArrowDown", 40);
        assert.equal((await state()).id, 1);
        assert.ok(await tab.run("window.pinnedMedia === document.querySelector('[data-event-card] .post-feed-media')"));
        await tab.run("showChrome()");
        await tab.saveImage("repeat-photo");
        await tab.send("Page.reload");
        await wait(() => tab.run("document.querySelector('[data-repeat-post]')?.getAttribute('aria-pressed') === 'false'"));
        console.log(JSON.stringify({mobile, completedStoryCycles:2, startPositions:cycles, retainedPhoto:true}));
    } finally {
        tab.disconnect();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
