function setupStoryEditor(editor) {
    const form = editor.closest("form");
    const list = editor.querySelector("[data-story-photos-list]");
    const template = editor.querySelector("[data-story-row]");
    const picker = editor.querySelector("[data-story-picker]");
    const replacement = editor.querySelector("[data-story-replacement]");
    const addButton = editor.querySelector("[data-add-photos]");
    const message = editor.querySelector("[data-story-message]");
    const photos = JSON.parse(editor.dataset.storyPhotos);
    const limit = Number(editor.dataset.storyLimit);
    const fallback = form.querySelector("[data-story-fallback]");
    let replaceIndex = -1;

    if (!("onformdata" in form)) {
        return;
    }

    function selectedPhoto(file) {
        return { file, url: URL.createObjectURL(file) };
    }

    function discardPhoto(photo) {
        if (photo.file) {
            URL.revokeObjectURL(photo.url);
        }
    }

    function render(focusIndex, focusSelector) {
        list.textContent = "";
        photos.forEach((photo, index) => {
            const row = template.content.firstElementChild.cloneNode(true);
            const image = row.querySelector("img");
            image.hidden = !photo.url;
            if (photo.url) image.src = photo.url;
            row.querySelector(".admin-story-photo-label").textContent = index === 0
                ? editor.dataset.storyCover
                : `${editor.dataset.storyPhoto} ${index + 1}`;
            row.querySelectorAll("[data-move]").forEach((button) => {
                const next = index + Number(button.dataset.move);
                button.disabled = next < 0 || next >= photos.length;
                button.addEventListener("click", () => {
                    [photos[index], photos[next]] = [photos[next], photos[index]];
                    render(next, `[data-move="${button.dataset.move}"]`);
                });
            });
            row.querySelector("[data-replace-photo]").addEventListener("click", () => {
                replaceIndex = index;
                replacement.click();
            });
            row.querySelector("[data-remove-photo]").addEventListener("click", () => {
                const [removed] = photos.splice(index, 1);
                discardPhoto(removed);
                render(Math.min(index, photos.length - 1), "[data-remove-photo]");
            });
            list.appendChild(row);
        });
        addButton.disabled = photos.length >= limit;
        if (focusSelector) {
            const row = list.children[focusIndex];
            const target = row && (row.querySelector(`${focusSelector}:enabled`) || row.querySelector("[data-replace-photo]"));
            (target || addButton).focus();
        }
        setAdminFormPreviewImage(photos.length ? photos[0].url : "");
    }

    addButton.addEventListener("click", () => picker.click());
    picker.addEventListener("change", () => {
        const files = Array.from(picker.files);
        picker.value = "";
        if (photos.length + files.length > limit) {
            message.textContent = editor.dataset.storyLimitMessage;
            return;
        }
        message.textContent = "";
        const firstNew = photos.length;
        photos.push(...files.map(selectedPhoto));
        if (files.length) render(firstNew, "[data-replace-photo]");
    });
    replacement.addEventListener("change", () => {
        const file = replacement.files[0];
        replacement.value = "";
        if (!file || replaceIndex < 0) return;
        discardPhoto(photos[replaceIndex]);
        photos[replaceIndex] = selectedPhoto(file);
        render(replaceIndex, "[data-replace-photo]");
    });

    const removeAudio = form.elements.story_remove_audio;
    if (removeAudio) {
        const audio = form.elements.story_audio;
        audio.addEventListener("change", () => {
            if (audio.files.length) removeAudio.checked = false;
        });
        removeAudio.addEventListener("change", () => {
            if (removeAudio.checked) audio.value = "";
        });
    }

    form.addEventListener("formdata", ({ formData }) => {
        const order = photos.map((photo, index) => {
            if (!photo.file) return photo.reference;
            formData.append(`story_photo_${index}`, photo.file);
            return `new:${index}`;
        });
        formData.set("story_order", JSON.stringify(order));
    });
    fallback.hidden = true;
    fallback.querySelector("input").disabled = true;
    editor.hidden = false;
    render();
}

const storyEditor = document.querySelector("[data-story-editor]");
if (storyEditor) setupStoryEditor(storyEditor);
