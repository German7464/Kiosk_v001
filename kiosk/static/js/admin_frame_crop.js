function setupFrameCrop(dialog, apply) {
    const canvas = dialog.querySelector("canvas");
    const context = canvas.getContext("2d");
    const edges = Array.from(dialog.querySelectorAll("[data-crop-edge]"));
    const applyButton = dialog.querySelector('[value="apply"]');
    let image;
    let frame;
    let box;
    let anchor;
    let loaded = false;
    const full = [0, 0, 1000, 1000];

    function draw() {
        if (!loaded) return;
        const { width, height } = canvas;
        context.save();
        context.translate(width / 2, height / 2);
        context.rotate(frame.rotation * Math.PI / 180);
        const sideways = frame.rotation % 180 !== 0;
        const w = sideways ? height : width;
        const h = sideways ? width : height;
        context.drawImage(image, -w / 2, -h / 2, w, h);
        context.restore();
        const [x, y, wBox, hBox] = box.map((part, index) => part / 1000 * (index % 2 ? height : width));
        context.fillStyle = "rgb(0 0 0 / 62%)";
        context.fillRect(0, 0, width, y);
        context.fillRect(0, y, x, hBox);
        context.fillRect(x + wBox, y, width - x - wBox, hBox);
        context.fillRect(0, y + hBox, width, height - y - hBox);
        context.strokeStyle = "#fff";
        context.lineWidth = Math.max(2, width / 180);
        context.strokeRect(x, y, wBox, hBox);
    }

    function sync() {
        edges.forEach((input, index) => { input.value = box[index] / 10; });
        draw();
    }

    function point(event) {
        const bounds = canvas.getBoundingClientRect();
        return [event.clientX - bounds.left, event.clientY - bounds.top].map((value, dimension) =>
            Math.round(Math.max(0, Math.min(1, value / (dimension ? bounds.height : bounds.width))) * 1000));
    }

    const readEdges = () => {
        const [x, y, w, h] = edges.map((edge) => Math.round(edge.valueAsNumber * 10));
        if (![x, y, w, h].every(Number.isFinite)) return sync();
        const left = Math.max(0, Math.min(990, x));
        const top = Math.max(0, Math.min(990, y));
        box = [left, top, Math.max(10, Math.min(1000 - left, w)), Math.max(10, Math.min(1000 - top, h))];
        sync();
    };

    for (const edge of edges) edge.addEventListener("change", readEdges);
    dialog.querySelector("[data-reset-crop]").addEventListener("click", () => { box = [...full]; sync(); });
    canvas.addEventListener("pointerdown", (event) => {
        if (!loaded || event.button !== 0 || !event.isPrimary) return;
        anchor = { point: point(event), previous: box };
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => {
        if (!anchor || !canvas.hasPointerCapture(event.pointerId)) return;
        const [x, y] = point(event);
        const width = Math.abs(x - anchor.point[0]);
        const height = Math.abs(y - anchor.point[1]);
        if (width < 10 || height < 10) return;
        box = [Math.min(x, anchor.point[0]), Math.min(y, anchor.point[1]), width, height];
        sync();
    });
    canvas.addEventListener("pointerup", () => { anchor = null; });
    canvas.addEventListener("lostpointercapture", () => {
        if (anchor) { box = anchor.previous; anchor = null; sync(); }
    });
    dialog.addEventListener("close", () => {
        if (dialog.returnValue === "apply" && loaded) apply(frame.source, box);
        image.onload = null;
        image.onerror = null;
        image.removeAttribute("src");
    });

    return (selected) => {
        frame = selected;
        box = [...frame.crop];
        loaded = false;
        applyButton.disabled = true;
        canvas.width = canvas.height = 1;
        dialog.returnValue = "";
        dialog.showModal();
        image = new Image();
        image.onload = () => {
            const sideways = frame.rotation % 180 !== 0;
            const width = sideways ? image.naturalHeight : image.naturalWidth;
            const height = sideways ? image.naturalWidth : image.naturalHeight;
            const scale = Math.min(1, 960 / width, 960 / height);
            canvas.width = Math.round(width * scale);
            canvas.height = Math.round(height * scale);
            loaded = true;
            applyButton.disabled = false;
            sync();
        };
        image.onerror = () => { canvas.hidden = true; };
        canvas.hidden = false;
        image.src = frame.url;
        sync();
    };
}
