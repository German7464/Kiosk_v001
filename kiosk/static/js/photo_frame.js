function createPhotoFrame(container, label, { fill = false, onError } = {}) {
    const frame = document.createElement("div");
    frame.className = "photo-frame";
    const placeholder = document.createElement("span");
    placeholder.className = "story-placeholder";
    placeholder.textContent = label;
    frame.appendChild(placeholder);
    container.replaceChildren(frame);

    let image;
    let preview;
    let thumbnail;
    let canvas;
    let info;
    let ready;
    let state;
    let paintedSource;
    let retryTimer;
    let failures = 0;
    let activeRetry = false;
    const soft = fill && new URLSearchParams(location.search).get("fill") === "soft";
    const observer = fill && typeof ResizeObserver !== "undefined" ? new ResizeObserver(updateFill) : null;
    observer?.observe(frame);

    function clearFill() {
        if (thumbnail) {
            release(thumbnail);
            thumbnail = null;
        }
        canvas?.remove();
        canvas = null;
        paintedSource = null;
    }

    function paint(source, url) {
        if (paintedSource === url || !source.naturalWidth || !source.naturalHeight) return;
        if (!canvas) {
            canvas = document.createElement("canvas");
            canvas.className = "photo-fill";
            canvas.setAttribute("aria-hidden", "true");
            frame.appendChild(canvas);
        }
        const context = canvas.getContext("2d");
        if (!context) return;
        const blur = !soft && "filter" in context;
        const size = blur ? 160 : 20;
        const scale = size / Math.max(source.naturalWidth, source.naturalHeight);
        const width = canvas.width = Math.max(1, Math.round(source.naturalWidth * scale));
        const height = canvas.height = Math.max(1, Math.round(source.naturalHeight * scale));
        if (blur) context.filter = "blur(7px)";
        context.drawImage(source, -width * .15, -height * .15, width * 1.3, height * 1.3);
        if (blur) context.filter = "none";
        context.fillStyle = "#18222755";
        context.fillRect(0, 0, width, height);
        paintedSource = url;
    }

    function updateFill() {
        const front = ready ? image : preview;
        if (!fill || !front || !frame.clientWidth || !frame.clientHeight) return;
        const frameRatio = frame.clientWidth / frame.clientHeight;
        const imageRatio = front.naturalWidth / front.naturalHeight;
        if (Math.abs(frameRatio / imageRatio - 1) * Math.min(frame.clientWidth, frame.clientHeight) < 2) {
            clearFill();
            return;
        }
        const small = info.thumbnail || info.url;
        if (paintedSource === small) return;
        if (front === preview || small === info.url) {
            paint(front, small);
        } else if (!thumbnail) {
            const preview = thumbnail = new Image();
            preview.onload = () => { if (thumbnail === preview) paint(preview, small); };
            preview.onerror = () => { if (thumbnail === preview) paint(image, info.url); };
            preview.src = small;
        }
    }

    function release(picture) {
        picture.onload = picture.onerror = null;
        picture.removeAttribute("src");
    }

    function clear() {
        window.clearTimeout(retryTimer);
        ready = false;
        clearFill();
        if (image) {
            release(image);
            image.remove();
            image = null;
        }
        clearPreview();
    }

    function clearPreview() {
        if (preview) {
            release(preview);
            preview.remove();
            preview = null;
        }
    }

    function show(photo, prefetched, { preserve = false, reportError = onError, retry = false } = {}, retrying = false) {
        if (preserve && info?.url === photo.url && (ready || (activeRetry && (state === "loading" || failures)))) return;
        if (info?.url !== photo.url) failures = 0;
        activeRetry = retry;
        if (preserve && ready && info.url === photo.thumbnail) {
            preview = image;
            preview.onload = preview.onerror = null;
            ready = false;
        } else {
            clear();
        }
        info = photo;
        state = photo.url ? "loading" : "missing";
        placeholder.hidden = Boolean(photo.url);
        if (!photo.url) return;
        const picture = image = prefetched || new Image();
        if (preview) picture.hidden = true;
        picture.className = "photo-front";
        picture.alt = "";
        picture.draggable = false;
        picture.onload = () => {
            if (image !== picture) return;
            picture.onload = picture.onerror = null;
            failures = 0;
            ready = true;
            state = "loaded";
            picture.hidden = false;
            placeholder.hidden = true;
            updateFill();
            clearPreview();
        };
        picture.onerror = () => {
            if (image !== picture) return;
            picture.onload = picture.onerror = null;
            ready = false;
            state = "failed";
            picture.hidden = true;
            placeholder.hidden = false;
            clearPreview();
            clearFill();
            if (!retrying) reportError?.();
            if (retry && !/^(?:blob|data):/.test(photo.url)) {
                const delay = Math.min(30000, 3000 * 2 ** Math.min(failures++, 4));
                retryTimer = window.setTimeout(() => show(photo, null, { reportError, retry }, true), delay);
            }
        };
        frame.appendChild(picture);
        if (!prefetched) {
            const separator = photo.url.includes("?") ? "&" : "?";
            picture.src = retrying ? `${photo.url}${separator}photo_retry=${Date.now()}` : photo.url;
        }
        if (picture.complete && picture.onload) {
            if (picture.naturalWidth) picture.onload();
            else picture.onerror();
        }
    }

    return {
        show,
        snapshot() {
            const displayed = ready ? image : preview;
            return {
                url: info?.url, width: displayed?.naturalWidth, height: displayed?.naturalHeight,
                state: preview ? "preview" : state,
            };
        },
        destroy() {
            observer?.disconnect();
            clear();
            frame.remove();
        },
    };
}
