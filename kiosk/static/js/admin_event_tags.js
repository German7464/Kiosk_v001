(() => {
    const search = document.querySelector("[data-tag-search]");
    if (!search) return;
    const list = document.querySelector("[data-tag-list]");
    const create = document.querySelector("[data-create-tag]");
    const feedback = document.querySelector("[data-tag-feedback]");

    const empty = document.querySelector("[data-no-matches]");
    function filter() {
        const query = search.value.trim().toLowerCase();
        let exact = false;
        for (const item of list.querySelectorAll("[data-tag-item]")) {
            item.hidden = !item.dataset.tagName.includes(query);
            exact ||= item.dataset.tagName === query;
        }
        if (empty) empty.hidden = Boolean(list.querySelector("[data-tag-item]:not([hidden])"));
        if (create) create.hidden = !query || exact;
        if (feedback) feedback.hidden = true;
    }

    search.addEventListener("input", filter);
    search.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.isComposing) {
            event.preventDefault();
            const match = list.querySelector("[data-tag-item]:not([hidden]) :is(input[type=checkbox],a)");
            if (match) match.focus();
            else if (create && !create.hidden) create.focus();
        }
    });
    if (!create) return;
    list.addEventListener("change", () => { feedback.hidden = true; });

    window.connectTagCreation = ({ runAction, request, labels, selected, persist, isFrozen }) => {
        create.addEventListener("click", () => {
            const name = search.value.trim();
            if (!name || create.hidden) return;
            runAction(async () => {
                const data = new FormData();
                data.set("name", name);
                data.set("editor", "select");
                let tag;
                try {
                    tag = await request(create.dataset.createTag, data);
                } catch (issue) {
                    if (issue.message === labels.maintenance || issue.rejected) throw issue;
                    throw new Error(labels.tagRetry);
                }
                if (isFrozen() || !Number.isSafeInteger(tag.id) || tag.name !== name) throw new Error();
                let input = list.querySelector('input[value="' + tag.id + '"]');
                if (!input) {
                    const item = document.createElement("label");
                    item.dataset.tagItem = "";
                    item.dataset.tagName = tag.name.toLowerCase();
                    item.className = "admin-tag-option";
                    input = document.createElement("input");
                    input.type = "checkbox";
                    input.name = "tag_ids";
                    input.value = String(tag.id);
                    const label = document.createElement("span");
                    label.textContent = tag.name;
                    item.append(input, label);
                    list.prepend(item);
                }
                list.hidden = false;
                search.value = "";
                filter();
                input.checked = true;
                selected();
                feedback.textContent = labels.tagSelected + " · " + tag.name;
                feedback.hidden = false;
                await persist();
            }).finally(() => {
                if (!isFrozen() && !search.matches(":disabled")) search.focus({ preventScroll: true });
            });
        });
    };
})();
