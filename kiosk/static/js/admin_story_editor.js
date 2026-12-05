function setupStoryEditor(form) {
    const find = (selector) => form.querySelector(selector);
    const labels = JSON.parse(document.getElementById("post-editor-labels").textContent);
    let state = JSON.parse(form.dataset.state);
    const list = find("[data-story-photos-list]");
    const template = find("[data-story-row]");
    const add = find("[data-add-photos]");
    const stage = find("[data-photo-stage]");
    const stageAdd = find("[data-stage-add]");
    const stagePhoto = find("[data-selected-photo]");
    const stageCaption = find("[data-stage-caption]");
    const stageStatus = find("[data-stage-status]");
    const picker = find("[data-photo-picker]");
    const replacement = find("[data-photo-replacement]");
    const frameSettings = find("[data-frame-settings]");
    const settings = find("[data-editor-fields]");
    const feedback = find("[data-editor-status]");
    const retry = find("[data-editor-retry]");
    const cancel = find("[data-editor-cancel]");
    const discard = find("[data-editor-discard]");
    const actions = find("[data-publication-actions]");
    const save = find("[data-editor-save]");
    const audioRoot = find("[data-audio-editor]");
    const audioPicker = find("[data-audio-picker]");
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const fullCrop = [0, 0, 1000, 1000];
    const frameDefaults = { rotation: 0, crop: fullCrop, caption: "", duration: 5000 };
    const localPhotos = new Map();
    let selected = 0;
    let pending = [];
    let saveTimer;
    let dirty = false;
    let busy = false;
    let inFlight;
    let error = false;
    let conflict = form.hasAttribute("data-conflict");
    let drag;
    let editSequence = 0;

    function message(text, failed = false) {
        feedback.textContent = text;
        feedback.classList.toggle("publication-error", failed);
        error = failed;
        syncActions();
    }

    function syncActions() {
        for (const button of actions.querySelectorAll("button")) button.disabled = busy || conflict || Boolean(pending.length);
        save.disabled = busy || conflict || Boolean(pending.length);
        retry.hidden = !(error && !conflict && (dirty || pending.length));
        retry.disabled = busy;
        cancel.hidden = !pending.length;
        cancel.disabled = busy;
        discard.hidden = !state.revision;
        discard.disabled = busy;
        settings.disabled = busy || conflict || Boolean(pending.length);
    }

    async function request(url, data) {
        const response = await fetch(url, {
            method: "POST", headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
            body: data, redirect: "error", signal: AbortSignal.timeout(90000),
        });
        if (!response.ok) {
            const details = await response.json().catch(() => ({}));
            const issue = new Error(labels[details.error] || (response.status === 413 ? labels.fileLimit : labels.failed));
            issue.conflict = response.status === 409;
            throw issue;
        }
        return response.json();
    }

    function revisionData() {
        const data = new FormData();
        data.set("revision", state.revision);
        data.set("baseVersion", state.baseVersion);
        return data;
    }

    function failed(problem) {
        conflict = Boolean(problem.conflict);
        message(problem.message && Object.values(labels).includes(problem.message) ? problem.message : labels.failed, true);
    }

    function markChanged() {
        editSequence++;
        dirty = true;
        message(labels.pending);
        clearTimeout(saveTimer);
        if (!pending.length && !busy) saveTimer = setTimeout(() => persist().catch(failed), 650);
    }

    function saveRequest(snapshot, upload) {
        const data = revisionData();
        data.set("state", JSON.stringify(snapshot));
        if (upload) {
            data.set("media", upload.file);
            data.set("target", upload.kind);
        }
        return request(form.dataset.save, data);
    }

    function mergeSaved(result, sequence) {
        state.baseVersion = result.baseVersion;
        state.revision = result.revision;
        dirty = sequence !== editSequence;
        if (dirty) message(labels.pending);
        else message(labels.saved);
    }

    async function persist(force = false) {
        clearTimeout(saveTimer);
        if (inFlight) await inFlight;
        if (!dirty && !(force && !state.revision)) return;
        const sequence = editSequence;
        const snapshot = structuredClone(state);
        message(labels.saving);
        const saving = saveRequest(snapshot).then((result) => mergeSaved(result, sequence));
        inFlight = saving;
        try {
            await saving;
        } finally {
            if (inFlight === saving) inFlight = null;
        }
    }

    function refreshSelected() {
        const frame = state.frames[selected];
        const story = state.mode === "story";
        frameSettings.hidden = !frame;
        find("[data-frame-options]").hidden = !story;
        const sortable = story && state.frames.length > 1;
        find("[data-move='-1']").hidden = find("[data-move='1']").hidden = !sortable;
        find("[data-move='-1']").disabled = selected === 0;
        find("[data-move='1']").disabled = selected + 1 >= state.frames.length;
        stageAdd.hidden = Boolean(frame);
        const url = frame && (localPhotos.get(frame.source) || frame.photo);
        if (url && stagePhoto.getAttribute("src") !== url) {
            stagePhoto.hidden = true;
            stageStatus.hidden = false;
            stageStatus.textContent = labels.loading;
            stagePhoto.src = url;
        } else if (!url) {
            stagePhoto.hidden = stageStatus.hidden = true;
            stagePhoto.removeAttribute("src");
        }
        stage.classList.toggle("publication-stage-empty", !frame);
        refreshCaption();
        if (frame) {
            form.elements.duration.value = frame.duration / 1000;
            form.elements.caption.value = frame.caption;
        }
    }

    function refreshCaption() {
        const caption = state.mode === "story" ? state.frames[selected]?.caption : "";
        stageCaption.textContent = caption || "";
        stageCaption.hidden = !caption || stagePhoto.hidden;
    }

    stagePhoto.addEventListener("load", () => {
        stagePhoto.hidden = false;
        stageStatus.hidden = true;
        refreshCaption();
    });
    stagePhoto.addEventListener("error", () => {
        if (!stagePhoto.hasAttribute("src")) return;
        stagePhoto.hidden = true;
        stageStatus.hidden = false;
        stageStatus.textContent = labels.missing_media;
        refreshCaption();
    });

    function select(index, focus = false) {
        selected = index;
        Array.from(list.children).forEach((row, position) => {
            row.querySelector("[data-select-frame]").setAttribute("aria-pressed", String(position === index));
        });
        const button = list.children[index]?.querySelector("[data-select-frame]");
        if (focus) button?.focus();
        button?.scrollIntoView({ block: "nearest", inline: "nearest", container: "nearest" });
        refreshSelected();
    }

    function renderMedia() {
        list.replaceChildren();
        const story = state.mode === "story";
        for (const source of localPhotos.keys()) {
            if (!state.frames.some((frame) => frame.source === source)) localPhotos.delete(source);
        }
        picker.multiple = story;
        find("[data-filmstrip]").hidden = !story || !state.frames.length;
        add.disabled = state.frames.length >= 20;
        for (const [index, frame] of (story ? state.frames : []).entries()) {
            const row = template.content.firstElementChild.cloneNode(true);
            row.dataset.index = index;
            const button = row.querySelector("[data-select-frame]");
            const image = row.querySelector("img");
            image.src = localPhotos.get(frame.source) || frame.thumb;
            row.querySelector("[data-frame-number]").textContent = String(index + 1);
            button.setAttribute("aria-label", labels.frames + " " + (index + 1));
            row.querySelector("[data-drag-frame]").hidden = state.frames.length < 2;
            button.addEventListener("click", () => select(index));
            button.addEventListener("keydown", (event) => {
                if (!story || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
                const target = index + (event.key === "ArrowRight" ? 1 : -1);
                if (target < 0 || target >= state.frames.length) return;
                event.preventDefault();
                if (event.altKey) move(index, target, true);
                else select(target, true);
            });
            list.appendChild(row);
        }
        select(Math.max(0, Math.min(selected, state.frames.length - 1)));
        audioRoot.hidden = !story;
        find("[data-audio-indicator]").hidden = !state.audio;
        audio.update(state.audio);
    }

    function move(from, to, focus = false) {
        if (from === to || to < 0 || to >= state.frames.length) return;
        const [frame] = state.frames.splice(from, 1);
        state.frames.splice(to, 0, frame);
        selected = to;
        renderMedia();
        if (focus) select(to, true);
        markChanged();
    }

    function endDrag(apply) {
        if (!drag) return;
        const { from, to } = drag;
        drag = null;
        for (const row of list.children) row.classList.remove("publication-drag-target");
        if (apply) move(from, to, true);
    }

    list.addEventListener("pointerdown", (event) => {
        if (!event.target.closest("[data-drag-frame]") || event.button !== 0 || !event.isPrimary) return;
        const from = Number(event.target.closest("li").dataset.index);
        drag = { from, to: from, id: event.pointerId };
        list.setPointerCapture(event.pointerId);
    });
    list.addEventListener("pointermove", (event) => {
        if (drag?.id !== event.pointerId) return;
        const bounds = list.getBoundingClientRect();
        if (event.clientX > bounds.right - 28) list.scrollLeft += 18;
        if (event.clientX < bounds.left + 28) list.scrollLeft -= 18;
        const row = document.elementFromPoint(event.clientX, event.clientY)?.closest("li[data-index]");
        if (!row || row.parentElement !== list) return;
        drag.to = Number(row.dataset.index);
        for (const item of list.children) item.classList.toggle("publication-drag-target", item === row);
    });
    list.addEventListener("pointerup", (event) => { if (drag?.id === event.pointerId) endDrag(true); });
    list.addEventListener("lostpointercapture", () => endDrag(false));
    form.addEventListener("keydown", (event) => { if (event.key === "Escape") endDrag(false); });

    const crop = setupFrameCrop(document.querySelector("[data-crop-dialog]"), labels, (source, transform, rendered) => {
        const frame = state.frames.find((entry) => entry.source === source);
        if (!frame) return;
        Object.assign(frame, transform);
        localPhotos.set(source, rendered);
        const thumb = list.children[selected]?.querySelector("img");
        if (thumb) thumb.src = rendered;
        refreshSelected();
        markChanged();
    });
    const audio = setupAudioEditor(audioRoot, labels, (track) => {
        state.audio = track;
        markChanged();
    });
    audioRoot.addEventListener("toggle", () => {
        if (audioRoot.open) audio.update(state.audio);
        else audio.stop();
    });

    async function uploadPending() {
        if (busy) return;
        busy = true;
        syncActions();
        audio.stop();
        try {
            clearTimeout(saveTimer);
            if (inFlight) await inFlight;
            while (pending.length) {
                const item = pending[0];
                const snapshot = structuredClone(state);
                if (item.kind === "photo") {
                    const frame = { ...frameDefaults, source: "upload" };
                    if (item.index === undefined) snapshot.frames.push(frame);
                    else {
                        const { duration, caption } = snapshot.frames[item.index];
                        snapshot.frames[item.index] = { ...frame, duration, caption };
                    }
                }
                message(labels.loading);
                const result = await saveRequest(snapshot, item);
                selected = item.kind === "photo" ? item.index ?? result.frames.length - 1 : selected;
                state = result;
                dirty = false;
                pending.shift();
                renderMedia();
            }
            message(labels.saved);
        } catch (problem) {
            failed(problem);
        } finally {
            busy = false;
            syncActions();
        }
    }

    function queue(files, kind, index) {
        if (!files.length) return;
        if (kind === "photo" && index === undefined && state.frames.length + files.length > 20) {
            message(labels.limit, true);
            return;
        }
        pending = files.map((file) => ({ kind, file, index }));
        uploadPending();
    }

    add.addEventListener("click", () => picker.click());
    stageAdd.addEventListener("click", () => picker.click());
    picker.addEventListener("change", () => { queue(Array.from(picker.files), "photo"); picker.value = ""; });
    find("[data-replace-photo]").addEventListener("click", () => replacement.click());
    replacement.addEventListener("change", () => {
        queue(Array.from(replacement.files), "photo", selected);
        replacement.value = "";
    });
    find("[data-remove-photo]").addEventListener("click", () => {
        state.frames.splice(selected, 1);
        renderMedia();
        (list.children[selected]?.querySelector("[data-select-frame]") || stageAdd).focus();
        markChanged();
    });
    for (const button of form.querySelectorAll("[data-move]")) {
        button.addEventListener("click", () => move(selected, selected + Number(button.dataset.move), true));
    }
    find("[data-edit-crop]").addEventListener("click", () => {
        audio.stop();
        crop(state.frames[selected]);
    });
    find("[data-pick-audio]").addEventListener("click", () => audioPicker.click());
    audioPicker.addEventListener("change", () => { queue(Array.from(audioPicker.files), "audio"); audioPicker.value = ""; });
    find("[data-remove-audio]").addEventListener("click", () => {
        state.audio = null;
        find("[data-audio-indicator]").hidden = true;
        audio.update(null);
        markChanged();
    });

    form.elements.mode.value = state.mode;
    form.elements.screens.value = state.screens;
    form.elements.short_description.value = state.text;
    form.elements.sort_order.value = state.sort;

    function updateTags() {
        state.tags = Array.from(form.querySelectorAll('input[name="tag_ids"]:checked'), (tag) => Number(tag.value));
        find("[data-tag-count]").textContent = state.tags.length ? "(" + state.tags.length + ")" : "";
    }

    form.addEventListener("input", (event) => {
        if (event.target === form.elements.short_description) state.text = event.target.value;
        else if (event.target === form.elements.caption) {
            state.frames[selected].caption = event.target.value;
            refreshCaption();
        }
        else return;
        markChanged();
    });

    form.addEventListener("change", (event) => {
        switch (event.target.name) {
            case "mode": {
                const mode = event.target.value;
                if (mode === "post") {
                    const frame = state.frames[selected];
                    const substantial = state.frames.length > 1 || state.audio || (frame &&
                        (frame.caption || frame.duration !== frameDefaults.duration));
                    if (substantial && !confirm(labels.confirmMode)) {
                        form.elements.mode.value = state.mode;
                        return;
                    }
                    state.frames = frame ? [{ ...frame, caption: "", duration: frameDefaults.duration }] : [];
                    state.audio = null;
                }
                state.mode = mode;
                renderMedia();
                break;
            }
            case "duration": {
                const seconds = Number(form.elements.duration.value);
                state.frames[selected].duration = Math.max(1000, Math.min(60000, Math.round(seconds * 1000)));
                form.elements.duration.value = state.frames[selected].duration / 1000;
                break;
            }
            case "screens": state.screens = event.target.value; break;
            case "sort_order": state.sort = event.target.valueAsNumber || 0; break;
            case "tag_ids": updateTags(); break;
            default: return;
        }
        markChanged();
    });

    async function runAction(action) {
        busy = true;
        syncActions();
        audio.stop();
        try {
            await persist(true);
            await action();
        } catch (problem) {
            failed(problem);
        } finally {
            busy = false;
            syncActions();
        }
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (busy || conflict || pending.length) return;
        runAction(async () => {
            message(labels.publishing);
            const result = await request(form.dataset.publish, revisionData());
            dirty = false;
            location.assign(result.url);
        });
    });
    find("[data-editor-preview]").addEventListener("click", () => runAction(() => showPostPreview(form.dataset.preview)));
    save.addEventListener("click", () => runAction(() => message(labels.saved)));
    retry.addEventListener("click", () => {
        if (pending.length) uploadPending();
        else runAction(() => message(labels.saved));
    });
    cancel.addEventListener("click", () => {
        pending = [];
        message(dirty ? labels.pending : state.revision ? labels.saved : labels.idle);
        if (dirty) markChanged();
    });
    discard.addEventListener("click", async () => {
        if (!confirm(labels.confirmDiscard)) return;
        busy = true;
        syncActions();
        clearTimeout(saveTimer);
        try {
            if (inFlight) await inFlight;
            await request(form.dataset.discard, revisionData());
            dirty = false;
            location.reload();
        } catch (problem) {
            failed(problem);
        } finally {
            busy = false;
            syncActions();
        }
    });

    window.addEventListener("beforeunload", (event) => {
        if (dirty || pending.length || inFlight) event.preventDefault();
    });
    window.addEventListener("pagehide", audio.stop);
    const viewport = window.visualViewport;
    let viewportFrame;
    viewport?.addEventListener("resize", () => {
        window.cancelAnimationFrame(viewportFrame);
        viewportFrame = window.requestAnimationFrame(() => {
            const field = document.activeElement;
            if (!field?.matches("textarea, input[type=number], input[type=search]") ||
                !field.closest(".publication-editor, .publication-dialog")) return;
            const bounds = field.getBoundingClientRect();
            if (bounds.top < viewport.offsetTop || bounds.bottom > viewport.offsetTop + viewport.height) {
                field.scrollIntoView({ block: "start", inline: "nearest", behavior: "instant" });
            }
        });
    });
    renderMedia();
    updateTags();
    message(conflict ? labels.conflict : state.revision ? labels.restore : labels.idle, conflict);
}

const publicationForm = document.querySelector("[data-story-editor]");
if (publicationForm) setupStoryEditor(publicationForm);
