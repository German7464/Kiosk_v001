(() => {
    window.TrainingSceneDisplay = (ctx, scene) => {
        const { anchor, text, body, node, focus, choose, wrong, entry, advance, review, attempt } = scene;
        const id = ctx.step.id;
        const tv = id === "tv" || id === "exit";
        let stage, player;

        function observe(condition, success) {
            let polls = 0;
            function check() {
                if (!ctx.same()) return;
                const state = player?.snapshot();
                if (state?.image?.state === "loaded" && condition(state)) return success(state);
                if (state?.image?.state === "failed" || state?.story?.audio?.state === "failed") return ctx.failure("offline");
                if (++polls > 160) return ctx.failure("timeout");
                ctx.timer(check, 120);
            }
            check();
        }

        function open() {
            anchor.dataset.playerPreview = "";
            ctx.signal.addEventListener("abort", () => { delete anchor.dataset.playerPreview; }, { once: true });
            stage = node("div", "", body);
            stage.className = "scenario-stage";
            const frame = node("iframe", "", stage);
            frame.title = ctx.step.chapter.title;
            frame.inert = true;
            frame.tabIndex = -1;
            frame.allow = "autoplay";
            ctx.explain(text.loading);
            focus();
            ctx.listen(frame, "load", () => {
                if (!ctx.same() || frame.contentDocument?.URL === "about:blank") return;
                player = frame.contentWindow?.TrainingPlayer;
                if (!player) return ctx.failure("unavailable");
                if (id === "story" || id === "volume") player.filter();
                ctx.timer(() => observe(() => true, ready), 0);
            });
            frame.src = ctx.data.prefix + (tv ? "/scenario-tv" : "/scenario-kiosk");
            ctx.timer(() => { if (!player && ctx.same()) ctx.failure("timeout"); }, 16000);
        }

        function turn(before) {
            let pointer;
            const next = choose("next", text.turn, move);
            function move() {
                if (next.disabled || !ctx.same()) return;
                next.disabled = true;
                attempt();
                player.next();
                observe(state => state.id !== before.id && state.count === before.count, () => review(text.switched));
            }
            stage.dataset.swipe = "";
            ctx.listen(stage, "pointerdown", event => {
                if (!event.isPrimary || event.button) return;
                pointer = { y: event.clientY, id: event.pointerId };
                stage.setPointerCapture(event.pointerId);
            });
            ctx.listen(stage, "pointercancel", () => { pointer = null; });
            ctx.listen(stage, "pointerup", event => {
                if (pointer?.id !== event.pointerId) return;
                if (pointer.y - event.clientY >= 48) ctx.run(move);
                pointer = null;
            });
            focus(next, stage);
        }

        function story() {
            let paused = false;
            focus(choose("pause", text.pause, button => {
                player.pause(!paused);
                const result = player.snapshot();
                if (!result.story || result.paused !== !paused) return ctx.failure("target");
                if (!paused) {
                    paused = true;
                    button.dataset.sceneAction = "play";
                    button.textContent = text.play;
                    ctx.explain(text.play);
                } else {
                    button.disabled = true;
                    observe(state => !state.paused && (state.story.slide !== result.story.slide
                        || state.story.elapsed > result.story.elapsed), advance);
                }
            }));
        }

        function volume() {
            const slider = node("input", "", scene.actions);
            slider.type = "range";
            slider.min = "0";
            slider.max = "100";
            slider.value = "0";
            slider.dataset.sceneLevel = "";
            slider.setAttribute("aria-label", text.volume);
            const output = node("output", "0%", scene.actions);
            ctx.listen(slider, "input", () => {
                output.textContent = slider.value + "%";
                player.volume(slider.valueAsNumber);
            });
            ctx.listen(slider, "change", () => {
                if (!ctx.same() || !slider.valueAsNumber || slider.disabled) return;
                attempt();
                slider.disabled = true;
                const level = slider.valueAsNumber;
                const playing = ({ story }) => story.audio?.state === "playing" && story.audio.volume === level / 100
                    && story.audio.currentTime > 0;
                const confirm = () => review(output.textContent);
                observe(state => playing(state) || state.story.audio?.state === "blocked", state => {
                    if (playing(state)) return confirm();
                    ctx.explain(text.enableSound);
                    focus(choose("enable-sound", text.enableSound, button => {
                        button.disabled = true;
                        player.volume(level);
                        observe(playing, confirm);
                    }));
                });
            });
            focus(slider);
        }

        function expand() {
            let entered = false;
            const root = document.documentElement;
            function leave() {
                if (entered && document.fullscreenElement === root) return document.exitFullscreen();
            }
            ctx.signal.addEventListener("abort", () => leave()?.catch(() => {}), { once: true });
            const button = choose("expand", text.enter, async control => {
                control.disabled = true;
                const before = stage.clientHeight;
                try {
                    if (document.fullscreenEnabled && !document.fullscreenElement) {
                        await root.requestFullscreen();
                        entered = document.fullscreenElement === root;
                    }
                } catch {}
                if (!ctx.same()) return leave();
                anchor.dataset.expanded = "";
                if (!entered && stage.clientHeight <= before) return ctx.failure("unavailable");
                scene.actions.replaceChildren();
                focus(choose("collapse", text.leave, async () => {
                    await leave();
                    delete anchor.dataset.expanded;
                    if (entered && document.fullscreenElement === root) return ctx.failure("unavailable");
                    if (ctx.same() && !anchor.hasAttribute("data-expanded")) return advance();
                    if (ctx.same()) ctx.failure("unavailable");
                }));
            });
            focus(button);
        }

        function ready(state) {
            ctx.explain("");
            if (id === "touch") return review(text.auto);
            if (id === "turn") return turn(state);
            if (id === "filter") {
                focus(choose("filter", ctx.t.events, button => {
                    button.disabled = true;
                    player.filter();
                    observe(value => value.tag === "2" && value.count === 1 && value.story?.total === 2, () => review(text.filtered));
                }));
            } else if (id === "story") story();
            else if (id === "volume") volume();
            else if (id === "tv") {
                ctx.explain(text.auto);
                observe(first => first.id === 1 && first.image.width > first.image.height, () => {
                    observe(second => second.id === 2 && second.image.height > second.image.width, () => {
                        ctx.explain(text.second);
                        focus(choose("landscape", text.landscape, () => wrong()), choose("portrait", text.portrait, advance));
                    });
                });
            } else expand();
        }

        if (id === "touch" || id === "tv") entry(tv ? "[data-training-tv]" : "[data-training-feed]", open);
        else open();
    };
})();
