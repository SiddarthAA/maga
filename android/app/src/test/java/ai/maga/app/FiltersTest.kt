package ai.maga.app

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FiltersTest {
    @Test fun skipLabel() {
        listOf("Skip", "Skip ad", "Skip Ads", " skip ads ", "विज्ञापन छोड़ें").forEach { assertTrue(it, SKIP_LABEL.matches(it)) }
        listOf("Skip intro", "Skip to 2:30", "Hanuman Chalisa", "Ad · 0:05").forEach { assertFalse(it, SKIP_LABEL.matches(it)) }
    }

    @Test fun ownTelegramAlerts() {
        assertTrue(ownAlert("org.telegram.messenger", "MagaNotifyBot", "CRITICAL: possible scam"))
        assertTrue(ownAlert("org.telegram.messenger", "Maga", "anything"))
        assertTrue(ownAlert("org.telegram.messenger", "Family", "[Maga alert] amma got a KYC SMS"))
        assertFalse(ownAlert("org.telegram.messenger", "Ravi", "Amma send me the OTP"))
        assertFalse(ownAlert("com.google.android.apps.messaging", "MagaNotifyBot", "Maga alert"))
    }

    @Test fun youtubeResults() {
        val real = "Shree Hanuman Chalisa | Hariharan - 10 minutes, 2 seconds - Go to channel - T-Series - 4B views - play video"
        assertTrue(VIDEO_RESULT.containsMatchIn(real) && !NOT_VIDEO.containsMatchIn(real))
        assertTrue(NOT_VIDEO.containsMatchIn("Shorts - Bhajan clip - 30 seconds - play video"))
        assertTrue(NOT_VIDEO.containsMatchIn("Sponsored - Ad - Buy now - 15 seconds"))
        assertFalse(VIDEO_RESULT.containsMatchIn("Search YouTube"))
    }

    @Test fun staleIdLabels() {
        assertTrue(sameLabel("Where to?", "where to? "))
        assertTrue(sameLabel("Uber Auto ₹140-190 Affordable rides for", "Uber Auto ₹140-190 Affordable rides for everyday trips"))
        assertFalse(sameLabel("Where to?", "Rate your driver"))
        assertFalse(sameLabel("Book", "Book Uber Auto"))   // short labels must match exactly
        assertFalse(sameLabel("", "Where to?"))
    }

    @Test fun negativeWordsBlockYes() {
        listOf("अभी नहीं", "नही", "बाद में", "no", "not now", "Later please").forEach { assertTrue(it, NEGATIVE.containsMatchIn(it)) }
        listOf("हाँ, ले ली", "ले लिया", "yes I took it", "हाँ").forEach { assertFalse(it, NEGATIVE.containsMatchIn(it)) }
    }

    @Test fun geocoderMatches() {
        assertFalse(goodMatch("Phoenix Mall", "Meenakshi Sky Lounge, PHOENIX Tower, Bengaluru"))
        assertTrue(goodMatch("Phoenix Mall", "Phoenix Marketcity Mall, Whitefield Main Road, Bengaluru"))
        assertTrue(goodMatch("Sri Venkateswara Temple, Malleswaram, Bengaluru", "Sri Venkateswara Swamy Temple, 4th Cross, Malleswaram, Bengaluru"))
        assertFalse(goodMatch("Apollo Hospital", "Apollo Pharmacy, Jayanagar, Bengaluru"))
    }

    @Test fun uberProductList() {
        assertTrue(UBER_PRODUCTS.containsMatchIn("Choose a ride"))
        assertTrue(UBER_PRODUCTS.containsMatchIn("Uber Auto ₹142.50 4 min away"))
        assertFalse(UBER_PRODUCTS.containsMatchIn("Where to?"))
        assertFalse(UBER_PRODUCTS.containsMatchIn("Services Activity Account"))
    }
}
