function createFeedInformation(dialog) {
    const labels = dialog.dataset;
    const language = document.documentElement.lang;
    const decimal = new Intl.NumberFormat(language, { maximumFractionDigits: 1 });
    const timestamp = new Intl.DateTimeFormat(language, {
        year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    const rows = [...dialog.querySelectorAll("[data-information-row]")].map((row) => ({
        row, key: row.dataset.informationRow, label: row.querySelector("dt").textContent, value: row.querySelector("dd"),
    }));
    const copyButton = dialog.querySelector("[data-copy-information]");
    const fallback = dialog.querySelector("[data-information-fallback]");
    const status = dialog.querySelector("[data-information-status]");
    let copyText;

    function fileName(url) {
        if (!url) return "";
        const name = url.split(/[?#]/, 1)[0].split("/").at(-1);
        try {
            return decodeURIComponent(name);
        } catch {
            return name;
        }
    }

    function clock(seconds) {
        const whole = Math.floor(seconds || 0);
        return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
    }

    function imageDetails(image) {
        if (!image) return labels.missing;
        const size = image.width && image.height ? `${image.width} × ${image.height} px` : "";
        return [fileName(image.url), size, labels[image.state]].filter(Boolean).join(" · ");
    }

    function audioDetails(audio) {
        if (!audio) return labels.noAudio;
        const duration = Number.isFinite(audio.duration) ? clock(audio.duration) : labels.durationUnknown;
        return [fileName(audio.url), `${clock(audio.currentTime)} / ${duration}`, `${decimal.format(audio.volume * 100)}%`,
            labels[audio.state]].filter(Boolean).join(" · ");
    }

    copyButton.addEventListener("click", async () => {
        const text = copyText;
        let copied = false;
        try {
            if (navigator.clipboard) {
                await navigator.clipboard.writeText(text);
                copied = true;
            }
        } catch {}
        if (!dialog.open || copyText !== text) return;
        if (!copied) {
            fallback.hidden = false;
            fallback.value = text;
            fallback.select();
            try {
                copied = document.execCommand("copy");
            } catch {}
            if (copied) {
                fallback.hidden = true;
                copyButton.focus();
            }
        }
        status.textContent = copied ? labels.copied : labels.copyManually;
    });

    return {
        open({ build, version, post, tag, position, total, story, image }) {
            const values = {
                app: build,
                content: version ?? labels.unavailable,
                time: timestamp.format(Date.now()),
                post: post ? `#${post} · ${position} / ${total}` : labels.unavailable,
                tag,
                photo: story && labels.photoTiming
                    .replace("{index}", story.slide).replace("{count}", story.total)
                    .replace("{elapsed}", decimal.format(story.elapsed / 1000))
                    .replace("{remaining}", decimal.format(story.remaining / 1000)),
                image: imageDetails(story?.image || image),
                audio: audioDetails(story?.audio),
            };
            const lines = [];
            for (const { row, key, label, value } of rows) {
                row.hidden = !values[key];
                if (row.hidden) continue;
                value.textContent = values[key];
                lines.push(`${label}: ${values[key]}`);
            }
            copyText = lines.join("\n");
            fallback.hidden = true;
            status.textContent = "";
            dialog.showModal();
        },
    };
}
