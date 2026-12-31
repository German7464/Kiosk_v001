const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const { openTab, wait } = require("./cdp.cjs");
const { enter } = require("./management.cjs");

const controller = process.env.KIOSK_EDITOR_ORIGIN;

async function command(mode, action, body) {
    const response = await fetch(controller + "/" + mode + "/" + action, {
        method: "POST", body, headers: { "X-Run": process.env.KIOSK_BROWSER_RUN_ID },
        signal: AbortSignal.timeout(15000),
    });
    assert.equal(response.status, 200, mode + "/" + action);
    return response.json();
}

async function ready(tab, expression) {
    return wait(async () => {
        try { return await tab.run(expression); } catch { return false; }
    });
}

async function launch(profile, tab, mode = profile) {
    await tab.send("Page.bringToFront");
    const { entry } = await command(profile, "open");
    await tab.send("Page.navigate", { url: entry });
    if (mode === "kiosk") {
        await ready(tab, "!!document.querySelector('[data-kiosk-home] .primary-action')");
        await tab.run("document.querySelector('.primary-action').click()");
    }
    await ready(tab, "!!document.querySelector('.story-frame-caption')?.innerText");
}

async function display(mode, tab, action, caption, applied) {
    const synced = await command(mode, action);
    assert.equal(synced.totals.applied, applied - 1);
    await tab.send("Page.bringToFront");
    if (synced.totals.version === 2) await launch(mode, tab);
    await ready(tab, `document.querySelector('.story-frame-caption')?.innerText === ${JSON.stringify(caption)}`);
    const story = mode === "kiosk" ? "kioskStory" : "tvStory";
    await ready(tab, `${story}?.snapshot()?.image.state === 'loaded'`);
    let latest;
    try {
        await wait(async () => {
            latest = await command(mode, "status");
            return latest.displayed === synced.generation && latest.post === 3;
        }, 8);
    } catch (error) {
        console.error({ mode, expected: synced.generation, current: latest?.displayed, post: latest?.post });
        await tab.saveImage(mode + "-receipt-failed");
        throw error;
    }
    const confirmed = await command(mode, "sync");
    assert.equal(confirmed.totals.applied, applied);
    assert.equal(confirmed.totals.selected, 2);
    assert.equal(confirmed.generation, synced.generation);
    await tab.saveImage(mode + "-" + synced.totals.version);
    return synced.bytes;
}

async function scheduled(editor, screens, publish) {
    const modes = Object.keys(screens);
    const status = () => Promise.all(modes.map(mode => command(mode, "status")));
    const restarted = async action => Promise.all(modes.map(async mode => {
        await screens[mode].send("Page.navigate", { url: "about:blank" });
        await command(mode, action);
    }));
    await restarted("automatic");
    await wait(async () => {
        await sleep(400);
        return (await status()).every(item => item.ready && item.ticks.length);
    }, 36);
    for (const mode of modes) await launch(mode, screens[mode]);
    const start = Date.now();
    const caption = "Сеанс в зале 2";
    await publish(caption, 3);
    const saved = Date.now();
    const rendered = {};
    const confirmed = {};
    const transferred = {};
    let edits = 0;
    await wait(async () => {
        await sleep(300);
        for (const [index, item] of (await status()).entries()) {
            const mode = modes[index];
            if (item.generation < 3 || rendered[mode]) continue;
            const tab = screens[mode];
            await tab.send("Page.bringToFront");
            if (await tab.run(`document.querySelector('.story-frame-caption')?.innerText === ${JSON.stringify(caption)}
                    && ${mode === "tv" ? "tvStory" : "kioskStory"}?.snapshot()?.image.state === 'loaded'`)) {
                rendered[mode] = Date.now() - start;
                transferred[mode] = item.bytes;
                assert.equal(item.bytes, 0);
                await tab.saveImage(mode + "-automatic");
                const interval = await tab.run("Number(document.querySelector('[data-version-poll-interval]').dataset.versionPollInterval)");
                await wait(async () => {
                    await sleep(200);
                    const state = await command(mode, "status");
                    return state.displayed === item.generation && state.post === 3;
                }, 2 + interval / 1000);
                confirmed[mode] = Date.now() - start;
            }
        }
        assert.ok(await editor.run(`document.querySelector('[data-publish-button]')?.disabled === false`));
        edits++;
        return modes.every(mode => rendered[mode]);
    }, 60);
    assert.ok(Object.values(rendered).every(delay => delay < 60000));
    await wait(async () => {
        await sleep(500);
        return (await status()).every(item => item.totals.applied === 2);
    }, 35);
    const ticks = (await status()).map(item => item.ticks);
    const origin = Math.min(...ticks.flat());
    console.log(JSON.stringify({ rendered, confirmed, edits, savedMs: saved - start, receiptsMs: Date.now() - start,
        transferred, heartbeatMs: ticks.map(times => times.map(time => time - origin)) }));
    await restarted("manual");
    for (const mode of modes) await launch(mode, screens[mode]);
}

const grouped = process.argv.includes("groups");
const selectionReady = grouped ? "!!document.querySelector('[data-feed-name]')?.textContent" :
    "!!document.querySelector('[data-screen-count]')?.textContent";

async function lifecycle(editor, screens) {
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    async function device(action, name, changes = {}) {
        await editor.send("Page.bringToFront");
        await editor.open(origin + (grouped ? "/admin/screens?service=1" : "/admin/screens"), "document.querySelectorAll('[data-screen]').length === " + (grouped ? 3 : 2));
        await editor.run(`(() => {
            const card = [...document.querySelectorAll("[data-screen]")].find(node =>
                node.querySelector("h2").textContent === ${JSON.stringify(name)});
            card.querySelector("details").open = true;
            const form = card.querySelector('[name=action][value="${action}"]').form;
            for (const [key, value] of Object.entries(${JSON.stringify(changes)})) {
                const field = form.elements.namedItem(key);
                if (field.type === "checkbox") field.checked = value;
                else field.value = value;
            }
            form.querySelector('button').click();
        })()`, true);
        await ready(editor, "!!document.querySelector('.flash-message') && document.readyState === 'complete'");
    }

    async function post(action) {
        await editor.send("Page.bringToFront");
        await editor.open(origin + "/admin/posts", grouped ? "!!document.querySelector('.local [data-key=posts-3]')" : "!!document.querySelector('.admin-event-card')");
        await editor.run(`(() => {
            if (document.querySelector(".mast")) {
                document.querySelector('[data-do="menu:local:posts-3"]').click();
                if ("${action}" === "delete") {
                    document.querySelector('[data-do="delete:all:posts-3"]').click();
                    document.querySelector("#sheet form").requestSubmit();
                } else document.querySelector('[data-do="visibility:posts-3"]').click();
                return;
            }
            const form = document.querySelector('form[action="/admin/posts/3/${action}"]');
            form.closest('details').open = true;
            form.requestSubmit();
        })()`, true);
        await ready(editor, grouped ? "!!document.querySelector('#notice span') && !document.querySelector('#sheet').open" :
            "!!document.querySelector('.flash-message') && document.readyState === 'complete'");
    }

    const before = await command("tv", "status");
    await device("retry", "Wall");
    const retry = await command("tv", "sync");
    assert.equal(retry.generation, before.generation + 1);
    assert.equal(retry.bytes, 0);
    await device("edit", "Wall", { name: "Lobby", mode: "kiosk" });
    const updated = await command("tv", "sync");
    assert.deepEqual([updated.name, updated.mode], ["Lobby", "kiosk"]);
    await launch("tv", screens.tv, "kiosk");
    await screens.tv.saveImage("changed-mode");
    for (const action of ["toggle", "toggle", "delete"]) {
        await post(action);
        await screens.kiosk.send("Page.bringToFront");
        const synced = await command("kiosk", "sync");
        if (synced.totals) {
            assert.deepEqual(synced.events, [3]);
            assert.equal(synced.totals.applied, 0);
            await ready(screens.kiosk, "!!document.querySelector('.story-frame-caption')?.innerText");
        } else {
            assert.deepEqual(synced.events, []);
            await ready(screens.kiosk, "!!document.querySelector('[data-empty-state]') && !document.querySelector('.story-frame-caption')");
            await screens.kiosk.saveImage(action === "delete" ? "deleted" : "hidden");
        }
    }
    await device("revoke", "Lobby", { confirm: true });
    await screens.tv.send("Page.bringToFront");
    assert.ok(await screens.tv.run("!!document.querySelector('.story-frame-caption')"));
    assert.deepEqual(await command("tv", "sync"), { revoked: true, empty: true });
    await ready(screens.tv, "location.pathname === '/disconnected' && !document.querySelector('.story-frame-caption')");
    assert.equal(await screens.tv.run("fetch('/api/saved-display').then(r=>r.status)"), 410);
    await screens.tv.saveImage("revoked");
    console.log(JSON.stringify({ retry: retry.generation, retryBytes: retry.bytes, mode: updated.mode, name: updated.name,
        withdrawn: ["hidden", "deleted"], revoked: 410 }));
}

async function main() {
    await enter();
    const origin = process.env.KIOSK_EDITOR_ORIGIN;
    const editor = await openTab();
    const screens = {};
    async function publish(caption, version) {
        await editor.send("Page.bringToFront");
        await editor.open(origin + "/admin/posts/3/edit", selectionReady);
        if (version === 2 && !grouped) {
            await editor.run(`(() => {
                const picker = document.querySelector('[data-screen-preset]');
                picker.value = 'all';
                picker.dispatchEvent(new Event('change', { bubbles: true }));
            })()`);
        }
        if (grouped) {
            assert.equal(await editor.run("document.querySelector('[data-group]').value"), "0");
            assert.equal(await editor.run("document.querySelectorAll('[data-screen-preset],[data-screen-mode]').length"), 0);
        } else {
            assert.equal(await editor.run("document.querySelector('[data-screen-count]').textContent"), "2");
        }
        assert.ok(await editor.run(`(() => {
            const preview = document.querySelector('[data-editor-preview]');
            const range = document.createRange();
            range.selectNodeContents(preview);
            return range.getClientRects().length === 1;
        })()`));
        const receipt = "document.querySelector('[data-delivery-count]')?.getClientRects().length > 0";
        const editing = "document.querySelector('[data-unpublished-changes]')?.getClientRects().length > 0";
        if (version === 3) assert.ok(await editor.run(receipt));
        await editor.run(`(() => {
            const text = document.querySelector('[name=caption]');
            text.value = ${JSON.stringify(caption)};
            text.dispatchEvent(new Event('input', { bubbles: true }));
        })()`);
        if (version === 3) {
            assert.equal(await editor.run(receipt), false, "A previous receipt must not confirm an edit");
            assert.ok(await editor.run(editing));
            await ready(editor, "!document.querySelector('[data-editor-discard]').hidden && !document.querySelector('[data-publish-button]').disabled");
            await editor.open(origin + "/admin/posts/3/edit", selectionReady);
            assert.equal(await editor.run("document.querySelector('[name=caption]').value"), caption);
            assert.ok(await editor.run(editing));
            assert.equal(await editor.run(receipt), false, "Reopening an unpublished draft must not show a receipt");
            await editor.saveImage("unpublished-draft");
        }
        await editor.run("document.querySelector('[data-publish-button]').click()", true);
        await ready(editor, `JSON.parse(document.querySelector('[data-story-editor]').dataset.state).recipients.version === ${version}`);
        assert.ok(await editor.run(receipt));
        assert.equal(await editor.run(editing), false);
        assert.deepEqual(await editor.run("fetch('/api/display').then(r=>r.json()).then(data=>data.events)"), []);
    }

    async function checkReceipt(expected) {
        await editor.send("Page.bringToFront");
        await editor.open(origin + "/admin/posts", grouped ? "!!document.querySelector('.local [data-key=posts-3]')" : "!!document.querySelector('.admin-event-card')");
        const selector = grouped ? ".local [data-key=posts-3] .state" : ".publication-badges a[href$='event=3']";
        assert.equal(await editor.run(`document.querySelector("${selector}").textContent.match(/[0-9]+/g).join('/')`), expected + "/2");
        if (grouped) {
            await editor.run(`document.querySelector('[data-do="menu:local:posts-3"]').click();
                document.querySelector('[data-do="delivery:3"]').click()`, true);
        } else await editor.run(`document.querySelector("${selector}").click()`, true);
        await ready(editor, "document.querySelectorAll('[data-screen]').length === 2");
        await ready(editor, "document.querySelectorAll('time[datetime]').length === 2");
        assert.equal(await editor.run("document.querySelectorAll('[data-screen] > strong').length"), 2);
        await editor.saveImage("confirmed-" + expected);
    }

    try {
        await editor.run(`
            document.querySelector('[name=username]').value = "admin";
            document.querySelector('[name=password]').value = ${JSON.stringify(process.env.KIOSK_EDITOR_TEST_PASSWORD)};
            document.querySelector('form').requestSubmit();
        `, true);
        await ready(editor, grouped ? "location.pathname === '/admin/posts' && !!document.querySelector('.mast')" :
            "location.pathname === '/admin/posts' && !!document.querySelector('.admin-events-panel')");
        await publish("Сеанс в зале", 2);
        if (process.argv.includes("exit")) {
            screens.kiosk = await openTab({ newTab: true });
            await require("./exit.cjs").verify(editor, screens.kiosk, { ready, launch, command });
            return;
        }
        await checkReceipt(0);
        const bytes = {};
        for (const [mode, action, count] of [["tv", "sync", 1], ["kiosk", "cold", 2]]) {
            screens[mode] = await openTab({ newTab: true });
            bytes[mode] = await display(mode, screens[mode], action, "Сеанс в зале", count);
            assert.ok(bytes[mode] > 0);
            await checkReceipt(count);
        }
        console.log(JSON.stringify({ receipts: [0, 1, 2], selected: 2, bytes }));
        if (process.argv.includes("automatic")) {
            await scheduled(editor, screens, publish);
        } else {
            const started = Date.now();
            await publish("Сеанс в зале 2", 3);
            await ready(editor, "document.querySelector('[data-delivery-read]')?.dataset.version === '3'");
            const opened = await editor.run("performance.timeOrigin");
            const caption = await editor.run("document.querySelector('[name=caption]').value");
            const changed = {};
            for (const [mode, count] of [["tv", 1], ["kiosk", 2]]) {
                changed[mode] = await display(mode, screens[mode], "sync", "Сеанс в зале 2", count);
                assert.equal(changed[mode], 0);
                await editor.send("Page.bringToFront");
                await ready(editor, `document.querySelector('[data-delivery-count]')?.textContent.match(/[0-9]+/g)?.join('/') === '${count}/2'`);
                assert.equal(await editor.run("performance.timeOrigin"), opened);
                assert.equal(await editor.run("document.querySelector('[name=caption]').value"), count === 1 ? caption : caption + " — правка");
                assert.equal(await editor.run("document.querySelector('[data-delivery-count]').getClientRects().length > 0"), count === 1);
                await editor.saveImage(count === 1 ? "live-count-1" : "late-receipt-during-edit");
                if (count === 1) {
                    await editor.run(`(() => {
                        const field = document.querySelector('[name=caption]');
                        field.value += " — правка";
                        field.dispatchEvent(new Event('input', { bubbles: true }));
                    })()`);
                    await ready(editor, "!document.querySelector('[data-editor-discard]').hidden && !document.querySelector('[data-publish-button]').disabled");
                } else {
                    assert.ok(await editor.run("document.querySelector('[data-unpublished-changes]').getClientRects().length > 0"));
                }
            }
            console.log(JSON.stringify({ changed, captionMs: Date.now() - started }));
        }
        await checkReceipt(2);
        await lifecycle(editor, screens);
    } finally {
        for (const tab of [editor, ...Object.values(screens)]) tab.disconnect();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
