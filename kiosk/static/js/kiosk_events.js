const eventsScreen = document.querySelector(".events-screen");
const eventCard = document.querySelector("[data-event-card]");
const emptyState = document.querySelector("[data-empty-state]");
const cardCounter = document.querySelector("[data-card-counter]");
const previousButton = document.querySelector("[data-previous-event]");
const nextButton = document.querySelector("[data-next-event]");
const tagList = document.querySelector("[data-tag-list]");
const allTags = document.querySelector("[data-all-tags]");
const tagsModal = document.querySelector("[data-tags-modal]");
const openTagsButton = document.querySelector("[data-open-tags]");
const closeTagsButton = document.querySelector("[data-close-tags]");
const contentVersion = document.querySelector("[data-content-version]");
const allEventsButton = document.querySelector("[data-tag-filter='all']");
const inactivityWarning = document.querySelector("[data-inactivity-warning]");
const inactivityWarningCountdown = document.querySelector("[data-inactivity-warning-countdown]");
const inactivityWarningMessage = document.querySelector("[data-inactivity-warning-message]");
const inactivityWarningDelaySeconds = 120;
const inactivityWarningCountdownSeconds = 30;
const labels = eventsScreen.dataset;

let allEvents = [];
let events = [];
let tags = [];
let currentEventIndex = 0;
let inactivityTimer = null;
let inactivityWarningTimer = null;
let inactivityCountdownTimer = null;
let inactivityWarningDeadline = null;
let selectedTagId = "all";
let kioskStory = null;
let storyText = null;

function hideInactivityWarning() {
    if (!inactivityWarning) {
        return;
    }

    inactivityWarning.hidden = true;
    inactivityWarningDeadline = null;
    window.clearInterval(inactivityCountdownTimer);
    inactivityCountdownTimer = null;
}

function updateInactivityWarningCountdown() {
    if (inactivityWarningDeadline === null) {
        return;
    }

    const secondsLeft = Math.max(0, Math.ceil((inactivityWarningDeadline - Date.now()) / 1000));
    if (inactivityWarningCountdown) {
        inactivityWarningCountdown.textContent = String(secondsLeft);
    }

    if (inactivityWarningMessage) {
        inactivityWarningMessage.textContent = inactivityWarningMessage.dataset.warningTemplate;
    }

    if (secondsLeft <= 0) {
        window.location.href = "/kiosk";
    }
}

function showInactivityWarning() {
    if (!inactivityWarning) {
        return;
    }

    inactivityWarning.hidden = false;
    inactivityWarningDeadline = Date.now() + (inactivityWarningCountdownSeconds * 1000);
    if (inactivityWarningCountdown) {
        inactivityWarningCountdown.textContent = String(inactivityWarningCountdownSeconds);
    }
    updateInactivityWarningCountdown();
    window.clearInterval(inactivityCountdownTimer);
    inactivityCountdownTimer = window.setInterval(updateInactivityWarningCountdown, 1000);
}

function resetInactivityTimer() {
    window.clearTimeout(inactivityTimer);
    window.clearTimeout(inactivityWarningTimer);
    hideInactivityWarning();
    inactivityTimer = window.setTimeout(() => {
        showInactivityWarning();
        inactivityWarningTimer = window.setTimeout(() => {
            window.location.href = "/kiosk";
        }, inactivityWarningCountdownSeconds * 1000);
    }, inactivityWarningDelaySeconds * 1000);
}

function createTextElement(tagName, className, text) {
    const element = document.createElement(tagName);
    element.className = className;
    element.textContent = text;
    return element;
}

function replaceMissingKioskImage(image) {
    const placeholder = createTextElement("span", "event-image-placeholder", labels.imageArea);
    image.replaceWith(placeholder);
}

function stopKioskStory() {
    if (kioskStory) {
        kioskStory.destroy();
        kioskStory = null;
        storyText = null;
    }
}

function eventText(event) {
    return [
        ["p", "event-date", event.event_date || labels.datePlaceholder],
        ["h2", "event-title", event.title],
        ["p", "event-description", event.short_description || event.full_description || labels.descriptionPlaceholder],
        ["p", "event-place", event.place || labels.placePlaceholder],
    ];
}

function renderEvent() {
    const event = events[currentEventIndex];
    if (event) {
        previousButton.disabled = events.length < 2;
        nextButton.disabled = events.length < 2;
        cardCounter.textContent = `${currentEventIndex + 1} / ${events.length}`;
    }
    const playlist = event && event.story_slides && storyPlaylist(event, "kiosk");
    const text = event ? eventText(event) : [];
    if (kioskStory && playlist && kioskStory.key === playlist.key) {
        storyText.forEach((element, index) => {
            const value = text[index][2];
            if (element.textContent !== value) element.textContent = value;
        });
        return;
    }
    stopKioskStory();
    eventCard.innerHTML = "";

    if (!event) {
        eventCard.appendChild(emptyState);
        previousButton.disabled = true;
        nextButton.disabled = true;
        cardCounter.textContent = "0 / 0";
        return;
    }

    const eventBody = document.createElement("div");
    eventBody.className = "event-card-body";

    if (playlist) {
        eventBody.classList.add("event-card-body--story");
        const area = document.createElement("div");
        area.className = "kiosk-story";
        eventBody.appendChild(area);
        kioskStory = mountStory(area, playlist, labels, { manual: true });
    } else if (event.image_kiosk) {
        const image = document.createElement("img");
        image.className = "event-card-image";
        image.src = event.image_kiosk;
        image.alt = event.title;
        image.addEventListener("error", () => replaceMissingKioskImage(image), { once: true });
        eventBody.appendChild(image);
    } else {
        eventBody.appendChild(createTextElement("span", "event-image-placeholder", labels.imageArea));
    }

    const elements = text.map(([tag, className, value]) => createTextElement(tag, className, value));
    elements.forEach((element) => eventBody.appendChild(element));
    if (playlist) storyText = elements;
    eventCard.appendChild(eventBody);
}

function eventHasTag(event, tagId) {
    return (event.tags || []).some((tag) => String(tag.id) === String(tagId));
}

function tagExists(tagId) {
    return tagId === "all" || tags.some((tag) => String(tag.id) === String(tagId));
}

function filteredEvents() {
    if (selectedTagId === "all") {
        return allEvents;
    }

    return allEvents.filter((event) => eventHasTag(event, selectedTagId));
}

function updateActiveTagButtons() {
    document.querySelectorAll("[data-tag-filter]").forEach((button) => {
        button.classList.toggle("active", button.dataset.tagFilter === String(selectedTagId));
    });
}

function applySelectedFilter(resetIndex) {
    const currentEvent = events[currentEventIndex];
    events = filteredEvents();

    if (resetIndex) {
        currentEventIndex = 0;
    } else if (currentEvent) {
        const nextIndex = events.findIndex((event) => event.id === currentEvent.id);
        currentEventIndex = nextIndex >= 0 ? nextIndex : 0;
    } else {
        currentEventIndex = 0;
    }

    updateActiveTagButtons();
    renderEvent();
}

function selectTag(tagId) {
    selectedTagId = String(tagId);
    applySelectedFilter(true);
    tagsModal.hidden = true;
    resetInactivityTimer();
}

function createTagButton(tag, className) {
    const button = document.createElement("button");
    button.className = className;
    button.type = "button";
    button.dataset.tagFilter = String(tag.id);
    button.textContent = tag.name;
    button.addEventListener("click", () => selectTag(tag.id));
    return button;
}

function renderTags(nextTags) {
    tagList.innerHTML = "";
    allTags.innerHTML = "";

    if (nextTags.length === 0) {
        allTags.appendChild(createTextElement("p", "modal-empty", labels.noTags));
        return;
    }

    nextTags.slice(0, 4).forEach((tag) => {
        tagList.appendChild(createTagButton(tag, "tag-button"));
    });

    nextTags.forEach((tag) => {
        allTags.appendChild(createTagButton(tag, "modal-tag"));
    });
}

function moveEvent(direction) {
    if (events.length < 2) {
        return;
    }

    currentEventIndex = (currentEventIndex + direction + events.length) % events.length;
    renderEvent();
    resetInactivityTimer();
}

function applyEventsData(data) {
    allEvents = data.events;
    tags = data.tags;
    contentVersion.textContent = `${labels.versionLabel} ${data.content_version}`;

    if (!tagExists(selectedTagId)) {
        selectedTagId = "all";
    }

    renderTags(tags);
    applySelectedFilter(false);
}

previousButton.addEventListener("click", () => moveEvent(-1));
nextButton.addEventListener("click", () => moveEvent(1));
allEventsButton.addEventListener("click", () => selectTag("all"));
openTagsButton.addEventListener("click", () => {
    tagsModal.hidden = false;
    resetInactivityTimer();
});
closeTagsButton.addEventListener("click", () => {
    tagsModal.hidden = true;
    resetInactivityTimer();
});

["click", "pointerdown", "keydown", "touchstart"].forEach((eventName) => {
    window.addEventListener(eventName, resetInactivityTimer, { passive: true });
});

window.addEventListener("pagehide", stopKioskStory);
window.addEventListener("pageshow", (event) => {
    if (event.persisted) renderEvent();
});

watchDisplay(labels, {
    snapshot: true,
    apply: applyEventsData,
    onError() {
        contentVersion.textContent = labels.versionUnavailable;
        renderEvent();
    },
});
resetInactivityTimer();
