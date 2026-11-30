package org.kiosk.harness.admin;

import org.junit.Test;
import org.kiosk.harness.publishing.ReviewNavigation;
import static org.junit.Assert.*;

public class ReviewNavigationTest {
    private static final String O = ReviewNavigation.ORIGIN;
    private static final String INDEX = ReviewNavigation.INDEX;

    @Test public void allowsOnlyTheFixedLocalResources() {
        for (String path : ReviewNavigation.RESOURCES) {
            assertTrue(path, ReviewNavigation.resource(O + path));
        }
        assertFalse(ReviewNavigation.resource(O + "/confirm"));
        assertFalse(ReviewNavigation.resource(O + "/index.html?x=1"));
        assertFalse(ReviewNavigation.resource(O + "/review.js?"));
        assertFalse(ReviewNavigation.resource(O + "/index.html#x"));
        assertFalse(ReviewNavigation.resource("https://review.kiosk.invalid:8443/index.html"));
        assertFalse(ReviewNavigation.resource("https://other.invalid/index.html"));
        assertFalse(ReviewNavigation.resource("http://review.kiosk.invalid/index.html"));
        assertFalse(ReviewNavigation.resource("https://user@review.kiosk.invalid/index.html"));
        assertFalse(ReviewNavigation.resource("javascript:alert(1)"));
    }

    @Test public void confirmNeedsTopFrameGestureExactPathAndReviewState() {
        String confirm = O + "/confirm";
        assertEquals(ReviewNavigation.Action.CONFIRM,
                ReviewNavigation.classify(INDEX, true, true, confirm, "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, confirm + "?", "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, false, true, confirm, "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, false, confirm, "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, confirm, "submitting"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, confirm + "?x=1", "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, confirm + "#x", "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(O + "/review.css", true, true, confirm, "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, "https://other.invalid/confirm", "review"));
    }

    @Test public void cancelRetryAndReturnAreStateBound() {
        assertEquals(ReviewNavigation.Action.CANCEL,
                ReviewNavigation.classify(INDEX, true, true, O + "/cancel", "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/cancel?", "review"));
        assertEquals(ReviewNavigation.Action.CANCEL,
                ReviewNavigation.classify(INDEX, true, true, O + "/cancel", "pending_retry"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/cancel", "approved"));
        assertEquals(ReviewNavigation.Action.RETRY,
                ReviewNavigation.classify(INDEX, true, true, O + "/retry", "pending_retry"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/retry?", "pending_retry"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/retry", "review"));
        assertEquals(ReviewNavigation.Action.RETURN,
                ReviewNavigation.classify(INDEX, true, true, O + "/return", "approved"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/return?", "approved"));
        assertEquals(ReviewNavigation.Action.RETURN,
                ReviewNavigation.classify(INDEX, true, true, O + "/return", "review"));
        assertEquals(ReviewNavigation.Action.BLOCK,
                ReviewNavigation.classify(INDEX, true, true, O + "/return", "submitting"));
    }

    @Test public void resourcesStayInsideTheLocalDocument() {
        assertEquals(ReviewNavigation.Action.RESOURCE,
                ReviewNavigation.classify(INDEX, true, false, INDEX, "review"));
        assertEquals(ReviewNavigation.Action.RESOURCE,
                ReviewNavigation.classify(INDEX, false, false, O + "/projection.json", "review"));
        assertTrue(ReviewNavigation.sameDocument(INDEX));
        assertFalse(ReviewNavigation.sameDocument(INDEX + "/"));
        assertFalse(ReviewNavigation.sameDocument(O + "/"));
    }
}
