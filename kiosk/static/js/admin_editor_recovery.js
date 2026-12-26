function setupEditorRecovery(form, labels) {
    const root = form.querySelector("[data-editor-recovery]");
    const items = root.querySelector("[data-recovery-items]");
    const status = root.querySelector("[data-recovery-status]");
    const exportButton = root.querySelector("[data-recovery-export]");
    const scope = form.dataset.recoveryScope + ":" + form.dataset.postId + ":";
    const ownKey = scope + adminWorkId();
    let database;

    function open() {
        return database ??= new Promise((resolve, reject) => {
            const request = indexedDB.open(form.hasAttribute("data-practice") ? "axis-training-recovery" : "kiosk-editor-recovery", 1);
            request.onupgradeneeded = () => request.result.createObjectStore("work", { keyPath: "key" });
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
            request.onblocked = () => reject(new Error("indexedDB"));
        });
    }

    async function transaction(mode, command) {
        const db = await open();
        return new Promise((resolve, reject) => {
            const tx = db.transaction("work", mode, mode === "readwrite" ? { durability: "strict" } : {});
            const request = command(tx.objectStore("work"));
            tx.oncomplete = () => resolve(request.result);
            tx.onabort = () => reject(tx.error);
            tx.onerror = () => reject(tx.error);
        });
    }

    function warn(message, canExport = true) {
        root.hidden = false;
        status.textContent = message;
        exportButton.hidden = !canExport;
    }

    function download(name, blob) {
        const link = document.createElement("a");
        link.download = name;
        link.href = URL.createObjectURL(blob);
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }

    function exportWork(copy) {
        download("kiosk-editor-draft.json", new Blob([JSON.stringify({
            state: copy.state, files: copy.pending.map(({ file, kind, index }) => ({ name: file.name, kind, index })),
        }, null, 2)], { type: "application/json" }));
        for (const { file } of copy.pending) download(file.name, file);
    }

    function button(text, fn) {
        const node = document.createElement("button");
        node.type = "button";
        node.className = "secondary";
        node.textContent = text;
        node.addEventListener("click", fn);
        return node;
    }

    function remove(key = ownKey) {
        return transaction("readwrite", (store) => store.delete(key));
    }

    function dismiss(row) {
        row.remove();
        if (!items.children.length && [labels.localFound, labels.unknownResult, labels.recoveryConflict].includes(status.textContent)) root.hidden = true;
    }

    async function list(restore, currentCopy) {
        exportButton.addEventListener("click", () => exportWork(currentCopy()));
        try {
            const entries = await transaction("readonly", (store) =>
                store.getAll(IDBKeyRange.bound(scope, scope + "g", false, true)));
            const sample = form.dataset.trainingRecovery;
            if (sample && !entries.length) {
                const copy = structuredClone(currentCopy());
                if (!copy.state.text && !copy.dirty && !copy.unknown && !copy.pending.length) {
                    copy.state.text = sample;
                    const entry = { ...copy, dirty: true, key: scope + adminWorkId(), at: Date.now() };
                    await transaction("readwrite", store => store.add(entry));
                    entries.push(entry);
                }
            }
            for (const entry of entries.sort((a, b) => b.at - a.at)) {
                if (entry.key === ownKey) continue;
                let activeElsewhere = false;
                const row = document.createElement("div");
                const label = document.createElement("p");
                const actions = document.createElement("div");
                actions.className = "editor-recovery-actions";
                label.textContent = new Date(entry.at).toLocaleString(document.documentElement.lang);
                const use = button(labels.recover, async () => {
                    use.disabled = true;
                    try {
                        if (await restore(entry)) {
                            dismiss(row);
                            if (form.practice) form.dispatchEvent(new Event("practice-restored"));
                        }
                    } finally {
                        use.disabled = activeElsewhere;
                    }
                });
                use.dataset.restoreCopy = "";
                const clear = button(labels.forget, async () => {
                    if (!confirm(labels.confirmDiscard)) return;
                    try {
                        await remove(entry.key);
                        dismiss(row);
                    } catch {
                        warn(labels.localFailed);
                    }
                });
                actions.append(use, button(labels.exportLocal, () => exportWork(entry)), clear);
                row.append(label, actions);
                items.append(row);
                if (navigator.locks) {
                    navigator.locks.request(entry.key, { ifAvailable: true }, (lock) => {
                        activeElsewhere = !lock;
                        use.disabled = clear.disabled = activeElsewhere;
                        if (activeElsewhere) label.textContent += " · " + labels.openElsewhere;
                    }).catch(() => {});
                }
            }
            if (items.children.length) warn(labels.localFound, false);
        } catch {
            warn(labels.localFailed);
        }
    }

    if (navigator.locks) navigator.locks.request(ownKey, () => new Promise(() => {})).catch(() => {});
    return {
        list, warn, remove, exportWork,
        store(copy) {
            if (!copy.dirty && !copy.pending.length && !copy.unknown) return remove();
            return transaction("readwrite", (store) => store.put({ ...copy, key: ownKey, at: Date.now() }));
        },
    };
}
