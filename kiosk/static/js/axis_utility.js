(() => {
    const container = document.getElementById("utility");
    let id;
    document.addEventListener("axis-form", ({detail: data}) => {
        window.AxisPassword?.reset(container, true);
        if (!data) {
            container.replaceChildren();
            id = null;
            return;
        }
        const form = document.createElement("form");
        form.className = "panel stack desktop-utility";
        form.autocomplete = "off";
        const fields = new Map();
        const actions = document.createElement("div");
        actions.className = "row";
        const more = document.createElement("details");
        const extra = document.createElement("div");
        extra.className = "row";
        function submit(index) {
            const closing = ["back", "cancel"].includes(data.items[index].key);
            window.AxisPassword?.reset(form);
            if (data.items[index].key === "network_enable" && !form.reportValidity()) return;
            const values = {};
            for (const [i, field] of fields) {
                const item = data.items[i];
                if (item.show && closing) field.value = "";
                values[i] = field.type === "checkbox" ? field.checked : field.value;
                if (item.show) field.value = "";
            }
            window.axisAction("form", {id: data.id, values, index});
        }
        form.onsubmit = event => {
            event.preventDefault();
            actions.querySelector("button:not(:disabled)")?.click();
        };
        data.items.forEach((item, index) => {
            if (item.hidden) return;
            if (item.kind === "button") {
                const button = document.createElement("button");
                button.type = "button";
                button.dataset.control = item.key;
                button.disabled = Boolean(item.disabled);
                button.textContent = item.text;
                if (item.primary) button.className = "primary";
                button.onclick = () => submit(index);
                if (item.group) {
                    if (!more.firstChild) {
                        const summary = document.createElement("summary");
                        summary.textContent = item.group;
                        more.append(summary, extra);
                    }
                    extra.append(button);
                } else actions.append(button);
                return;
            }
            if (["input", "select", "check"].includes(item.kind)) {
                const label = document.createElement("label");
                label.textContent = item.text;
                const field = document.createElement(item.kind === "select" ? "select" : "input");
                field.required = Boolean(item.required);
                if (item.kind === "check") {
                    field.type = "checkbox";
                    field.checked = item.value;
                    label.className = "toggle";
                    label.prepend(field);
                } else {
                    if (item.kind === "select") {
                        for (const option of item.choices) field.add(new Option(item.labels?.[option] || option, option));
                    } else if (item.show) {
                        field.type = "password";
                        field.autocomplete = "new-password";
                        field.autocapitalize = "off";
                        field.spellcheck = false;
                        field.setAttribute("autocorrect", "off");
                        field.id = "utility-secret-" + index;
                    } else if (item.choices) {
                        const options = document.createElement("datalist");
                        options.id = "choices-" + index;
                        for (const option of item.choices) options.append(new Option(option, option));
                        field.setAttribute("list", options.id);
                        label.append(options);
                    }
                    field.value = item.show ? "" : item.value;
                    label.append(field);
                }
                if (item.change) field.onchange = () => submit(index);
                fields.set(index, field);
                form.append(label);
                if (item.show && (item.key === "password" || item.reveal) && window.AxisPassword && container.dataset.showPassword) {
                    form.append(window.AxisPassword.control(field, item.reveal ? container.dataset.showCode : container.dataset.showPassword, item.text));
                }
                return;
            }
            const element = document.createElement(({title: "h2", code: "strong", qr: "img", lines: "pre"})[item.kind] || "p");
            if (item.groups) {
                element.className = "fingerprint";
                window.Desktop.groups(element, item.text);
            } else if (item.kind === "qr") {
                element.src = "data:image/png;base64," + item.text;
                element.alt = "QR";
            } else element.textContent = item.text;
            form.append(element);
        });
        form.append(actions);
        if (more.firstChild) form.append(more);
        container.replaceChildren(form);
        if (id !== data.id) fields.get(data.focus)?.focus();
        id = data.id;
    });
})();
