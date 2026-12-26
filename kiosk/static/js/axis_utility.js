(() => {
    const container = document.getElementById("utility");
    let id;
    document.addEventListener("axis-form", ({detail: data}) => {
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
        function submit(index) {
            const values = {};
            for (const [i, field] of fields) {
                values[i] = field.type === "checkbox" ? field.checked : field.value;
                if (field.type === "password") field.value = "";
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
                actions.append(button);
                return;
            }
            if (["input", "select", "check"].includes(item.kind)) {
                const label = document.createElement("label");
                label.textContent = item.text;
                const field = document.createElement(item.kind === "select" ? "select" : "input");
                if (item.kind === "check") {
                    field.type = "checkbox";
                    field.checked = item.value;
                    label.className = "row";
                    label.prepend(field);
                } else {
                    if (item.kind === "select") {
                        for (const option of item.choices) field.add(new Option(option, option));
                    } else if (item.show) {
                        field.type = "password";
                        field.autocomplete = "new-password";
                    } else if (item.choices) {
                        const options = document.createElement("datalist");
                        options.id = "choices-" + index;
                        for (const option of item.choices) options.append(new Option(option, option));
                        field.setAttribute("list", options.id);
                        label.append(options);
                    }
                    field.value = item.value;
                    label.append(field);
                }
                if (item.change) field.onchange = () => submit(index);
                fields.set(index, field);
                form.append(label);
                return;
            }
            const element = document.createElement(({title: "h2", code: "strong", qr: "img", lines: "pre"})[item.kind] || "p");
            if (item.kind === "qr") {
                element.src = "data:image/png;base64," + item.text;
                element.alt = "QR";
            } else element.textContent = item.text;
            form.append(element);
        });
        form.append(actions);
        container.replaceChildren(form);
        if (id !== data.id) fields.get(data.focus)?.focus();
        id = data.id;
    });
})();
