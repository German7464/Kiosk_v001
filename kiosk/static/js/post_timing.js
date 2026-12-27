function postText(event) {
    return event.short_description || "";
}

function isTextOnlyPost(event, playlist) {
    return Boolean(event && !playlist && !event.image_kiosk && !event.image_tv && postText(event).trim());
}

function postReadingDuration(event, baseDuration) {
    const readingTime = postText(event).length * 70;
    return Math.min(24000, Math.max(8000, (baseDuration || 10000) + readingTime));
}

function postDisplayDuration(event, baseDuration) {
    const reading = postReadingDuration(event, baseDuration);
    return Math.max(reading, (event.story_slides || []).reduce((total, frame) => total + storyFrameDuration(frame), 0));
}
