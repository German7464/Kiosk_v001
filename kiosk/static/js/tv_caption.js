function playTvCaption(viewport, text, onEnd) {
    const startPause = 2000;
    const endPause = 3000;
    const words = text.textContent.trim().split(/\s+/u).length;
    const readingTime = words * 60000 / 130;
    let distance = 0;
    let progress = 0;
    let timer;
    let frame;

    function render() {
        text.style.transform = `translateY(${-distance * progress}px)`;
    }

    function measure() {
        distance = Math.max(0, text.offsetHeight - viewport.clientHeight);
        render();
    }

    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(viewport);
    observer?.observe(text);
    window.addEventListener("resize", measure);
    measure();

    timer = window.setTimeout(() => {
        const startedAt = performance.now();
        function scroll(now) {
            progress = Math.min(1, (now - startedAt) / readingTime);
            render();
            if (progress < 1) {
                frame = window.requestAnimationFrame(scroll);
            } else {
                timer = window.setTimeout(onEnd, endPause);
            }
        }
        frame = window.requestAnimationFrame(scroll);
    }, startPause);

    return () => {
        window.clearTimeout(timer);
        window.cancelAnimationFrame(frame);
        window.removeEventListener("resize", measure);
        observer?.disconnect();
    };
}
