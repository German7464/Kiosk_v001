function setupFrameCrop(dialog, labels, apply, { transparent = false } = {}) {
    const stage = dialog.querySelector("[data-crop-stage]");
    const image = stage.querySelector("img");
    const status = stage.querySelector("[data-crop-status]");
    const fields = Array.from(dialog.querySelectorAll("[data-crop-edge]"));
    const buttons = Array.from(dialog.querySelectorAll(".publication-crop-tools button:not([data-crop-cancel])"));
    const tools = dialog.querySelector(".publication-crop-tools");
    const full = { rotation: 0, crop: [0, 0, 1000, 1000] };
    let cropper;
    let source;
    let ready = false;
    let resizing = false;
    if (document.querySelector("[data-practice]")) {
        dialog.practiceSelection = () => ready && cropper ? selection() : null;
    }

    function dimensions(rotation) {
        const { naturalWidth, naturalHeight } = cropper.getImageData();
        return rotation % 180 ? [naturalHeight, naturalWidth] : [naturalWidth, naturalHeight];
    }

    function normalized([x, y, width, height]) {
        const left = Math.max(0, Math.min(990, Math.round(x)));
        const top = Math.max(0, Math.min(990, Math.round(y)));
        const right = Math.max(left + 10, Math.min(1000, Math.round(x + width)));
        const bottom = Math.max(top + 10, Math.min(1000, Math.round(y + height)));
        return [left, top, right - left, bottom - top];
    }

    function selection() {
        const data = cropper.getData();
        const rotation = (data.rotate + 360) % 360;
        const [width, height] = dimensions(rotation);
        return {
            rotation,
            crop: normalized([data.x / width, data.y / height, data.width / width, data.height / height]
                .map((part) => part * 1000)),
        };
    }

    function syncFields() {
        if (!ready || resizing || fields.includes(document.activeElement)) return;
        const { crop } = selection();
        fields.forEach((field, index) => { field.value = crop[index] / 10; });
    }

    function showSelection(transform) {
        const [width, height] = dimensions(transform.rotation);
        const [x, y, w, h] = transform.crop.map((part, index) => part * (index % 2 ? height : width) / 1000);
        const area = cropper.getContainerData();
        const fit = Math.min((area.width - 24) / width, (area.height - 24) / height, 4);
        const scale = Math.min((area.width - 24) / w, (area.height - 24) / h, fit * 8);
        resizing = true;
        cropper.clear();
        cropper.rotateTo(transform.rotation);
        cropper.setCanvasData({
            width: width * scale,
            left: (area.width - w * scale) / 2 - x * scale,
            top: (area.height - h * scale) / 2 - y * scale,
        });
        cropper.crop();
        cropper.setData({ x, y, width: w, height: h });
        resizing = false;
        fields.forEach((field, index) => { field.value = transform.crop[index] / 10; });
    }

    function available(value) {
        ready = value;
        for (const control of [...buttons, ...fields]) control.disabled = !value;
        stage.setAttribute("aria-busy", String(!value && status.textContent === labels.loading));
    }

    function build(transform) {
        cropper?.destroy();
        available(false);
        const instance = new Cropper(image, {
            viewMode: 1,
            dragMode: "move",
            autoCrop: false,
            background: false,
            checkOrientation: false,
            responsive: false,
            scalable: false,
            toggleDragModeOnDblclick: false,
            minContainerWidth: 0,
            minContainerHeight: 0,
            minCropBoxWidth: 0,
            minCropBoxHeight: 0,
            ready() {
                requestAnimationFrame(() => {
                    if (!dialog.open || instance !== cropper) return;
                    status.textContent = "";
                    available(true);
                    showSelection(transform);
                });
            },
            crop: syncFields,
        });
        cropper = instance;
    }

    for (const field of fields) {
        field.addEventListener("change", () => {
            const values = fields.map((input) => input.valueAsNumber * 10);
            if (values.every(Number.isFinite)) showSelection({ ...selection(), crop: normalized(values) });
            else {
                const { crop } = selection();
                fields.forEach((input, index) => { input.value = crop[index] / 10; });
            }
        });
    }
    for (const button of dialog.querySelectorAll("[data-crop-zoom]")) {
        button.addEventListener("click", () => cropper.zoom(Number(button.dataset.cropZoom)));
    }
    dialog.querySelector("[data-crop-rotate]")?.addEventListener("click", () => {
        const { rotation, crop: [x, y, width, height] } = selection();
        showSelection({ rotation: (rotation + 90) % 360, crop: [1000 - y - height, x, height, width] });
    });
    dialog.querySelector("[data-reset-crop]").addEventListener("click", () => showSelection(full));
    stage.addEventListener("keydown", (event) => {
        if (!ready) return;
        const step = event.shiftKey ? 20 : 2;
        const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
        if (moves[event.key]) cropper.move(...moves[event.key]);
        else if (event.key === "+" || event.key === "=") cropper.zoom(0.15);
        else if (event.key === "-") cropper.zoom(-0.15);
        else return;
        event.preventDefault();
    });
    new ResizeObserver(() => {
        if (!ready) return;
        const size = cropper.getContainerData();
        if (stage.clientWidth !== size.width || stage.clientHeight !== size.height) build(selection());
    }).observe(stage);

    tools.addEventListener("submit", (event) => {
        event.preventDefault();
        if (!ready) return;
        const transform = selection();
        showSelection(transform);
        const rendered = cropper.getCroppedCanvas({
            maxWidth: 1080, maxHeight: 1080, fillColor: transparent ? "transparent" : "#000",
        });
        dialog.close("apply");
        apply(source, transform, rendered.toDataURL(transparent ? "image/png" : "image/jpeg", .88));
    });
    function releaseImage() {
        cropper?.destroy();
        cropper = null;
        image.onload = image.onerror = null;
        image.removeAttribute("src");
        available(false);
    }

    dialog.addEventListener("close", () => {
        if (!dialog.open) releaseImage();
    });

    return (selected) => {
        releaseImage();
        source = selected.source;
        status.textContent = labels.loading;
        available(false);
        dialog.showModal();
        image.onload = () => build(selected);
        image.onerror = () => {
            status.textContent = labels.missing_media;
            available(false);
        };
        image.src = selected.url;
    };
}
