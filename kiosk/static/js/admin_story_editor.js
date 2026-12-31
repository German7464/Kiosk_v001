function setupStoryEditor(form) {
    const find = (selector) => form.querySelector(selector);
    const labels = JSON.parse(document.getElementById("post-editor-labels").textContent);
    let state = JSON.parse(form.dataset.state);
    const add = find("[data-add-photos]");
    const stage = find("[data-photo-stage]");
    const stageAdd = find("[data-stage-add]");
    const photoHint = find("[data-photo-hint]");
    const stagePhoto = find("[data-selected-photo]");
    const stageCaption = find("[data-stage-caption]");
    const stageStatus = find("[data-stage-status]");
    const picker = find("[data-photo-picker]");
    const replacement = find("[data-photo-replacement]");
    const frameSettings = find("[data-frame-settings]");
    const settings = find("[data-editor-fields]");
    const feedback = find("[data-editor-status]");
    const publicationStatus = document.querySelector("[data-publication-status]");
    const changesNotice = document.querySelector("[data-unpublished-changes]");
    const retry = find("[data-editor-retry]");
    const cancel = find("[data-editor-cancel]");
    const discard = find("[data-editor-discard]");
    const actions = find("[data-publication-actions]");
    const save = find("[data-editor-save]");
    const back = document.querySelector("[data-editor-back]");
    const publish = find("[data-publish-button]");
    const publishLabel = find("[data-publish-label]");
    const publishSpinner = find("[data-publish-spinner]");
    const audioRoot = find("[data-audio-editor]");
    const audioPicker = find("[data-audio-picker]");
    const audioLoop = find("[data-loop-audio]");
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    const fullCrop = [0, 0, 1000, 1000];
    const frameDefaults = { rotation: 0, crop: fullCrop, caption: "", duration: 5000 };
    const localPhotos = new Map();
    let selected = 0;
    let pending = [];
    let saveTimer;
    let dirty = false;
    let busy = false;
    let leaving = false;
    let inFlight;
    let error = false;
    let conflict = form.hasAttribute("data-conflict");
    let deliveryChanged = false;
    let panel = "frame";
    let displayed = 0;
    let editSequence = 0;
    let frozen = false;
    let unknown = null;
    let checking = false;
    const retryLabel = retry.textContent;
    let localSaved = true;
    let localWrites = Promise.resolve();
    let localRevision = 0;
    const recovery = setupEditorRecovery(form, labels);
    const recipients = find("[data-recipients]") ? setupRecipients(find("[data-recipients]"), () => state, markChanged) : null;

    function currentCopy() {
        return { format: 1, state, pending, dirty, unknown, editSequence };
    }

    function checkpoint() {
        const copy = structuredClone(currentCopy());
        const revision = ++localRevision;
        localSaved = false;
        const write = localWrites.then(() => recovery.store(copy));
        localWrites = write.catch(() => {});
        return write.then(() => {
            if (localRevision === revision) localSaved = true;
            return true;
        }, () => {
            recovery.warn(labels.localFailed);
            return false;
        });
    }

    function workExists() {
        return Boolean(dirty || pending.length || unknown);
    }

    function message(text, failed = false) {
        feedback.textContent = text;
        feedback.classList.toggle("publication-error", failed);
        error = failed;
        syncActions();
    }

    function blocked() {
        return frozen || leaving || busy || checking || conflict || Boolean(unknown && !inFlight);
    }

    function unchangedPublication() {
        return Boolean(form.dataset.publishedUrl && !state.revision && !dirty);
    }

    function syncActions() {
        const disabled = blocked() || Boolean(pending.length);
        const published = unchangedPublication();
        if (publicationStatus && changesNotice) {
            const editing = !published || workExists() || conflict;
            publicationStatus.hidden = editing && !deliveryChanged;
            changesNotice.hidden = !editing || conflict || leaving || unknown?.kind === "publish" ||
                publish.hasAttribute("aria-busy");
        }
        for (const button of actions.querySelectorAll("button")) button.disabled = disabled;
        if (published && !form.dataset.publishedPreview) find("[data-editor-preview]").disabled = true;
        publish.type = published ? "button" : "submit";
        if (!publish.hasAttribute("aria-busy")) publishLabel.textContent = published ? form.dataset.publishedLabel : labels.publish;
        if (published) publish.setAttribute("aria-describedby", "publication-status");
        else if (recipients) publish.setAttribute("aria-describedby", "screen-notice");
        else publish.removeAttribute("aria-describedby");
        if (!published && recipients && !recipients.valid()) publish.disabled = true;
        save.disabled = disabled || published;
        retry.hidden = busy || leaving || Boolean(inFlight) || !(unknown || (!conflict && (pending.length || (error && dirty))));
        retry.textContent = unknown ? labels.checkResult : retryLabel;
        retry.disabled = frozen || busy || checking;
        cancel.hidden = !pending.length;
        cancel.disabled = busy || checking || Boolean(unknown);
        discard.hidden = !state.revision;
        discard.disabled = busy || leaving || checking || Boolean(unknown);
        settings.disabled = disabled;
        if (busy || leaving || checking) back.setAttribute("aria-disabled", "true");
        else back.removeAttribute("aria-disabled");
    }

    async function request(url, data) {
        if (window.verifyPersonalSession && !await window.verifyPersonalSession()) throw new Error(labels.unknownResult);
        const response = await fetch(url, {
            method: "POST", headers: { "X-CSRF-Token": csrf, Accept: "application/json" },
            body: data, redirect: "error", signal: AbortSignal.timeout(90000),
        });
        if (!response.ok) {
            const details = await response.json().catch(() => ({}));
            const issue = new Error(labels[details.error] || (response.status === 413 ? labels.fileLimit : labels.failed));
            issue.invalidMedia = data.has("media") && (response.status === 413 ||
                ["invalid_photo", "invalid_audio"].includes(details.error));
            issue.conflict = response.status === 409;
            issue.rejected = response.status < 500 || (response.status === 503 && details.error === "maintenance");
            if (details.error === "maintenance" && response.headers.get("X-Kiosk-Update") === details.operation) {
                window.kioskMaintenance?.begin(details.operation);
            }
            throw issue;
        }
        return response.json();
    }

    async function trackedRequest(url, data, kind) {
        if (frozen || unknown) throw new Error(frozen ? labels.maintenance : labels.unknownResult);
        unknown = { id: adminWorkId(), kind, sequence: editSequence };
        data.set("operation", unknown.id);
        try {
            await Promise.race([checkpoint(), new Promise((resolve) => setTimeout(resolve, 3500))]);
            if (frozen) {
                const issue = new Error(labels.maintenance);
                issue.rejected = true;
                throw issue;
            }
            return await request(url, data);
        } catch (issue) {
            if (!issue.rejected && !frozen && unknown) {
                const submitted = unknown;
                let result;
                try {
                    result = await resultFor(submitted);
                } catch {
                    throw new Error(labels.unknownResult);
                }
                if (frozen || unknown !== submitted) throw new Error(labels.unknownResult);
                if (result.kind === "publish") return result;
                if (result.kind === "draft") {
                    if (result.state) return result.state;
                    reportConflict();
                    throw new Error(labels.conflict);
                }
            }
            if (issue.rejected || !frozen) {
                unknown = null;
                checkpoint();
            }
            throw issue;
        }
    }

    function revisionData() {
        const data = new FormData();
        data.set("revision", state.revision);
        data.set("baseVersion", state.baseVersion);
        return data;
    }

    function failed(problem) {
        conflict ||= Boolean(problem.conflict);
        message(problem.message && Object.values(labels).includes(problem.message) ? problem.message : labels.failed, true);
    }

    function scheduleSave() {
        clearTimeout(saveTimer);
        if (dirty && !blocked() && !unknown && !pending.length) saveTimer = setTimeout(() => persist().catch(failed), 650);
    }

    function markChanged() {
        editSequence++;
        dirty = true;
        message(labels.pending);
        checkpoint();
        scheduleSave();
    }

    function saveRequest(snapshot, upload) {
        const data = revisionData();
        data.set("state", JSON.stringify(snapshot));
        if (upload) {
            data.set("media", upload.file);
            data.set("target", upload.kind);
        }
        return trackedRequest(form.dataset.save, data, upload ? "upload" : "draft");
    }

    function mergeSaved(result, sequence) {
        state.baseVersion = result.baseVersion;
        state.revision = result.revision;
        dirty = sequence !== editSequence;
        unknown = null;
        checkpoint();
        scheduleSave();
        if (dirty) message(labels.pending);
        else message(labels.saved);
    }

    async function persist(force = false) {
        clearTimeout(saveTimer);
        if (inFlight) await inFlight;
        if (frozen || unknown) throw new Error(frozen ? labels.maintenance : labels.unknownResult);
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
        frameSettings.hidden = !frame || (story && panel !== "frame");
        audioRoot.hidden = !story || !state.audio || panel !== "audio";
        find("[data-frame-options]").hidden = !story;
        const sortable = story && state.frames.length > 1;
        find("[data-move='-1']").hidden = find("[data-move='1']").hidden = !sortable;
        find("[data-move='-1']").disabled = selected === 0;
        find("[data-move='1']").disabled = selected + 1 >= state.frames.length;
        showFrame(selected);
        if (frame) {
            form.elements.duration.value = frame.duration / 1000;
            form.elements.caption.value = frame.caption;
        }
    }

    function showFrame(index) {
        displayed = index;
        const frame = state.frames[index];
        stageAdd.hidden = Boolean(frame);
        photoHint.hidden = Boolean(frame) || state.mode === "story";
        const url = frame && (localPhotos.get(frame.source) || frame.photo);
        if (url && stagePhoto.getAttribute("src") !== url) {
            stagePhoto.hidden = true;
            stageStatus.hidden = false;
            stageStatus.textContent = labels.preparingPhoto;
            stagePhoto.src = url;
        } else if (!url) {
            stagePhoto.hidden = stageStatus.hidden = true;
            stagePhoto.removeAttribute("src");
        }
        stage.classList.toggle("publication-stage-empty", !frame);
        refreshCaption();
    }

    function refreshCaption() {
        const caption = state.mode === "story" ? state.frames[displayed]?.caption : "";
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

    function select(index, focus = false, seek = true) {
        selected = index;
        panel = "frame";
        refreshSelected();
        if (seek) timeline.select(index, focus);
        else timeline.highlight(index, false);
    }

    function imageFor(frame) {
        return localPhotos.get(frame.source) || frame.thumb;
    }

    function renderMedia() {
        for (const source of localPhotos.keys()) {
            if (!state.frames.some((frame) => frame.source === source)) localPhotos.delete(source);
        }
        picker.multiple = state.mode === "story";
        add.disabled = state.frames.length >= 20;
        selected = Math.max(0, Math.min(selected, state.frames.length - 1));
        refreshSelected();
        timeline.render(state, selected, imageFor);
        timeline.highlight(selected, panel === "audio");
        syncAudioSettings();
    }

    function move(from, to, focus = false) {
        if (from === to || to < 0 || to >= state.frames.length) return;
        const [frame] = state.frames.splice(from, 1);
        state.frames.splice(to, 0, frame);
        selected = to;
        renderMedia();
        if (focus) timeline.select(to, true);
        markChanged();
    }

    function setDuration(value) {
        state.frames[selected].duration = value;
        form.elements.duration.value = value / 1000;
        timeline.refreshDurations();
        markChanged();
    }

    function syncAudioSettings() {
        audioLoop.checked = Boolean(state.audio?.loop);
        audioLoop.disabled = !state.audio?.duration;
    }

    function setAudio(track) {
        state.audio = track;
        if (!track) {
            panel = "frame";
            refreshSelected();
            timeline.highlight(selected, false);
        }
        timeline.refreshTrack(track);
        syncAudioSettings();
        markChanged();
    }

    const timeline = setupStoryTimeline(find("[data-timeline]"), labels, {
        showFrame(index) { if (state.mode === "story") showFrame(index); },
        selectFrame: select,
        moveFrame: move,
        setDuration,
        setAudio,
        pickAudio() { audioPicker.click(); },
        selectAudio(open) {
            panel = open ? "audio" : "frame";
            refreshSelected();
        },
    });

    const crop = setupFrameCrop(document.querySelector("[data-crop-dialog]"), {
        loading: labels.preparingPhoto, missing_media: labels.missing_media,
    }, (source, transform, rendered) => {
        const frame = state.frames.find((entry) => entry.source === source);
        if (!frame) return;
        Object.assign(frame, transform);
        localPhotos.set(source, rendered);
        timeline.refreshImages(imageFor);
        refreshSelected();
        markChanged();
    });
    async function uploadPending() {
        if (blocked()) return;
        busy = true;
        message(labels.loading);
        timeline.stop();
        try {
            clearTimeout(saveTimer);
            if (inFlight) await inFlight;
            const total = pending.length;
            while (pending.length && !frozen) {
                const item = pending[0];
                const snapshot = structuredClone(state);
                if (item.kind === "photo") {
                    const frame = { ...frameDefaults, source: "upload" };
                    if (item.index === undefined) snapshot.frames.push(frame);
                    else {
                        const { duration, caption } = snapshot.frames[item.index];
                        snapshot.frames[item.index] = { ...frame, duration, caption };
                    }
                } else snapshot.audio = { source: "upload", fit: true };
                message(total > 1 ? `${labels.loading} ${total - pending.length + 1}/${total}` : labels.loading);
                const result = await saveRequest(snapshot, item);
                selected = item.kind === "photo" ? item.index ?? result.frames.length - 1 : selected;
                state = result;
                dirty = false;
                pending.shift();
                unknown = null;
                checkpoint();
                renderMedia();
            }
            if (!pending.length) message(labels.saved);
        } catch (problem) {
            if (problem.invalidMedia && problem.rejected && !unknown && !frozen) {
                pending.shift();
                checkpoint();
                scheduleSave();
            }
            failed(problem);
        } finally {
            busy = false;
            syncActions();
        }
    }

    function queue(files, kind, index) {
        if (!files.length || blocked() || pending.length) return;
        if (files.some((file) => file.size > Number(form.dataset.fileLimit))) {
            message(labels.fileLimit, true);
            return;
        }
        if (kind === "photo" && index === undefined && state.frames.length + files.length > 20) {
            message(labels.limit, true);
            return;
        }
        pending = files.map((file) => ({ kind, file, index }));
        checkpoint();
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
        if (state.mode === "story" && state.frames.length) timeline.select(selected, true);
        else stageAdd.focus();
        markChanged();
    });
    for (const button of form.querySelectorAll("[data-move]")) {
        button.addEventListener("click", () => move(selected, selected + Number(button.dataset.move), true));
    }
    find("[data-edit-crop]").addEventListener("click", () => {
        timeline.stop();
        crop(state.frames[selected]);
    });
    find("[data-pick-audio]").addEventListener("click", () => audioPicker.click());
    audioPicker.addEventListener("change", () => { queue(Array.from(audioPicker.files), "audio"); audioPicker.value = ""; });
    find("[data-remove-audio]").addEventListener("click", () => {
        setAudio(null);
        find("[data-add-audio]").focus();
    });
    audioLoop.addEventListener("change", () => {
        const { duration, end } = state.audio;
        const loop = audioLoop.checked;
        setAudio({ ...state.audio, end: end ?? (loop ? null : duration), loop });
    });

    function fillForm() {
        recipients?.render();
        form.elements.mode.value = state.mode;
        form.elements.screens.value = state.screens;
        form.elements.short_description.value = state.text;
        form.elements.sort_order.value = state.sort;
        for (const tag of form.querySelectorAll('input[name="tag_ids"]')) tag.checked = state.tags.includes(Number(tag.value));
        updateTags();
        renderMedia();
    }

    function updateTags() {
        state.tags = Array.from(form.querySelectorAll('input[name="tag_ids"]:checked'), (tag) => Number(tag.value));
        find("[data-tag-count]").textContent = state.tags.length ? "(" + state.tags.length + ")" : "";
    }

    window.connectTagCreation?.({
        runAction, request, labels, persist, isFrozen: () => frozen || leaving,
        selected: () => { updateTags(); markChanged(); },
    });

    form.addEventListener("input", (event) => {
        if (event.target === form.elements.short_description) state.text = event.target.value;
        else if (event.target === form.elements.caption) {
            state.frames[selected].caption = event.target.value;
            refreshCaption();
        } else if (event.target === form.elements.duration && state.frames[selected] && Number.isFinite(event.target.valueAsNumber)) {
            state.frames[selected].duration = Math.max(1000, Math.min(60000, Math.round(event.target.valueAsNumber * 1000)));
            timeline.refreshDurations();
        } else if (event.target === form.elements.sort_order && Number.isFinite(event.target.valueAsNumber)) {
            state.sort = event.target.valueAsNumber;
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
                panel = "frame";
                renderMedia();
                break;
            }
            case "duration": {
                const seconds = form.elements.duration.valueAsNumber;
                setDuration(Number.isFinite(seconds) ? Math.max(1000, Math.min(60000, Math.round(seconds * 1000)))
                    : state.frames[selected].duration);
                return;
            }
            case "screens":
                state.screens = event.target.value;
                recipients?.filter();
                break;
            case "sort_order": state.sort = event.target.valueAsNumber || 0; break;
            case "tag_ids": updateTags(); break;
            default: return;
        }
        markChanged();
    });

    async function runAction(action, publishing = false) {
        if (blocked() || pending.length) return;
        busy = true;
        if (publishing) {
            publishLabel.textContent = labels.publishing;
            publishSpinner.hidden = false;
            publish.setAttribute("aria-busy", "true");
            message(labels.publishing);
        }
        syncActions();
        timeline.stop();
        try {
            await persist(!unchangedPublication());
            if (publishing) message(labels.publishing);
            await action();
        } catch (problem) {
            failed(problem);
        } finally {
            busy = false;
            publishLabel.textContent = labels.publish;
            publishSpinner.hidden = true;
            publish.removeAttribute("aria-busy");
            syncActions();
        }
    }

    function navigate(url) {
        if (frozen || leaving) return;
        leaving = true;
        syncActions();
        try {
            location.assign(url);
        } catch (issue) {
            leaving = false;
            throw issue;
        }
    }

    async function afterPublish(url) {
        if (form.practice) await window.TrainingSettings?.whenClosed();
        navigate(url);
    }

    back.addEventListener("click", event => {
        if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) return;
        if (leaving || busy || checking) {
            event.preventDefault();
            return;
        }
        if (form.practice || !dirty || error || blocked() || pending.length) return;
        event.preventDefault();
        runAction(() => navigate(back.href));
    });

    window.addEventListener("pageshow", event => {
        if (event.persisted && leaving) location.reload();
    });

    form.addEventListener("delivery-changed", () => {
        deliveryChanged = true;
        form.dataset.publishedUrl = back.href;
        form.dataset.publishedLabel = form.dataset.postsLabel;
        delete form.dataset.publishedPreview;
        syncActions();
    });

    publish.addEventListener("click", event => {
        if (!unchangedPublication()) return;
        event.preventDefault();
        if (!publish.disabled) navigate(form.dataset.publishedUrl);
    });

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (unchangedPublication() || (recipients && !recipients.valid())) return;
        runAction(async () => {
            const result = await trackedRequest(form.dataset.publish, revisionData(), "publish");
            dirty = false;
            unknown = null;
            await checkpoint();
            await afterPublish(result.url);
        }, true);
    });
    find("[data-editor-preview]").addEventListener("click", () => runAction(async () => {
        if (form.practice) await window.TrainingSettings?.whenClosed();
        if (!frozen) {
            const mode = state.screens === "both" ? recipients?.previewMode() : state.screens;
            showPostPreview(unchangedPublication() ? form.dataset.publishedPreview : form.dataset.preview, mode);
        }
    }));
    save.addEventListener("click", () => runAction(() => {
        const menu = save.closest("details");
        menu.open = false;
        menu.querySelector("summary").focus({ preventScroll: true });
        message(labels.saved);
    }));
    retry.addEventListener("click", async () => {
        if (unknown) await reconcile();
        else if (pending.length) uploadPending();
        else runAction(() => message(labels.saved));
    });
    cancel.addEventListener("click", () => {
        pending = [];
        checkpoint();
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
            await checkpoint();
            location.reload();
        } catch (problem) {
            failed(problem);
        } finally {
            busy = false;
            syncActions();
        }
    });

    window.addEventListener("beforeunload", (event) => {
        if (document.documentElement.hidden) return;
        if (workExists() && !localSaved) event.preventDefault();
    });
    window.addEventListener("pagehide", timeline.stop);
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
    function reportConflict() {
        conflict = true;
        recovery.warn(labels.recoveryConflict);
        find("[data-recovery-current]").hidden = false;
        message(labels.conflict, true);
    }

    async function resultFor(operation) {
        if (checking) throw new Error(labels.unknownResult);
        checking = true;
        message(labels.checking);
        try {
            const response = await fetch(form.dataset.result.replace(/0$/, operation.id), {
                headers: { Accept: "application/json" }, cache: "no-store", signal: AbortSignal.timeout(3500),
            });
            if (!response.ok || response.redirected) throw new Error(labels.unknownResult);
            const result = await response.json();
            if (result?.result === null && Object.keys(result).length === 1) return result;
            const expected = operation.kind === "publish" ? "publish" : "draft";
            if (result?.kind !== expected || String(result.post) !== form.dataset.postId ||
                (expected === "publish" ? !result.url : !result.revision)) throw new Error(labels.unknownResult);
            return result;
        } finally {
            checking = false;
            syncActions();
        }
    }

    async function reconcile() {
        if (!unknown) return true;
        const submitted = unknown;
        try {
            const result = await resultFor(submitted);
            if (unknown?.id !== submitted.id) return localSaved;
            if (result.kind === "publish") {
                if (frozen) {
                    recovery.warn(labels.publishedCheck, false);
                    const link = find("[data-recovery-current]");
                    link.href = result.url;
                    link.hidden = false;
                    conflict = true;
                } else await afterPublish(result.url);
                dirty = false;
            } else if (result.kind === "draft") {
                if (!result.state) reportConflict();
                else {
                    if (submitted.kind === "upload") {
                        state = result.state;
                        pending.shift();
                        fillForm();
                    } else {
                        state.revision = result.revision;
                        state.baseVersion = result.baseVersion;
                    }
                    dirty = submitted.sequence !== editSequence;
                    message(dirty ? labels.restoredLocal : labels.saved);
                }
            } else message(labels.failed, true);
            unknown = null;
            syncActions();
            return checkpoint();
        } catch {
            message(labels.unknownResult, true);
            return localSaved;
        }
    }

    async function restore(copy) {
        if (busy || checking || frozen || workExists()) return false;
        let candidate = copy;
        try {
            if (copy.format === 1 && copy.unknown) {
                const result = await resultFor(copy.unknown);
                if (result.kind === "publish") {
                    await recovery.remove(copy.key);
                    await afterPublish(result.url);
                    return true;
                }
                if (result.result === null) candidate = { ...copy, unknown: null };
                if (result.kind === "draft" && result.state && result.revision === state.revision) {
                    const same = copy.editSequence === copy.unknown.sequence;
                    candidate = {
                        ...copy, unknown: null, dirty: !same,
                        state: copy.unknown.kind === "upload" ? result.state :
                            { ...copy.state, revision: result.revision, baseVersion: result.baseVersion },
                        pending: copy.unknown.kind === "upload" ? copy.pending.slice(1) : copy.pending,
                    };
                }
            }
            if (copy.format !== 1 || candidate.unknown || candidate.state.revision !== state.revision || candidate.state.baseVersion !== state.baseVersion || conflict) {
                message(labels.recoveryConflict, true);
                recovery.warn(labels.recoveryConflict, false);
                find("[data-recovery-current]").hidden = false;
                return false;
            }
            if (form.hasAttribute("data-practice")) {
                for (const frame of candidate.state.frames) {
                    const saved = state.frames.find(item => item.source === frame.source);
                    if (saved) Object.assign(frame, { url: saved.url, photo: saved.photo, thumb: saved.thumb });
                }
                if (state.audio && candidate.state.audio?.source === state.audio.source) {
                    candidate.state.audio.url = state.audio.url;
                }
            }
            state = candidate.state;
            pending = candidate.pending;
            unknown = candidate.unknown;
            editSequence = candidate.editSequence;
            dirty = candidate.dirty;
            fillForm();
            message(labels.restoredLocal);
            if (!(await checkpoint())) return false;
            await recovery.remove(copy.key);
            return true;
        } catch {
            const reason = copy.unknown ? labels.unknownResult : labels.localFailed;
            message(reason, true);
            recovery.warn(reason, false);
            return false;
        }
    }

    if (form.hasAttribute("data-practice")) {
        form.practice = {
            snapshot: () => ({ ...currentCopy(), busy, conflict, failed: error, state: structuredClone(state) }),
            example: (file, kind = "photo") => queue([file], kind),
            stop: timeline.stop,
            pause() {
                frozen = true;
                clearTimeout(saveTimer);
                timeline.stop();
                return checkpoint();
            },
        };
    }

    window.kioskMaintenance?.attach({
        async freeze() {
            frozen = true;
            clearTimeout(saveTimer);
            timeline.cancel();
            timeline.stop();
            syncActions();
            if (!workExists()) return true;
            return Promise.race([checkpoint(), new Promise((resolve) => setTimeout(() => resolve(false), 3500))]);
        },
        resume() { frozen = false; syncActions(); },
        reconcile,
        hasWork: workExists,
        exportWork() { recovery.exportWork(currentCopy()); },
    });
    fillForm();
    const recoveryReady = recovery.list(restore, currentCopy);
    if (form.practice) form.practice.ready = recoveryReady;
    message(conflict ? labels.conflict : state.revision ? labels.restore : labels.idle, conflict);
    form.removeAttribute("inert");
    form.removeAttribute("aria-busy");
    const loading = document.querySelector("[data-editor-loading]");
    if (loading) loading.hidden = true;
}

const publicationForm = document.querySelector("[data-story-editor]");
if (publicationForm) setupStoryEditor(publicationForm);
