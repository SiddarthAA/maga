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
}
