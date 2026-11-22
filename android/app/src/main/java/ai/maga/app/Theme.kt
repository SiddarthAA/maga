package ai.maga.app

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// Design tokens (Phone polish, contracts.md): the parent app matches the son's web app. White page, mint surfaces,
// apple-green primary with dark text on it (never white on green), forest text, tomato for alerts, amber for due.
val Cotton = Color(0xFFFFFFFF)     // background
val Paper = Color(0xFFF7FAF4)      // mint surfaces
val Indigo = Color(0xFF1E3A2B)     // forest: text
val Marigold = Color(0xFF7CC242)   // apple green: the one primary (talk orb, main buttons)
val OnGreen = Color(0xFF0F2418)    // text and icons on green
val MarigoldInk = Color(0xFF9A6410) // amber for text on white ("due"); amber itself is a fill
val Amber = Color(0xFFF2A93B)      // due
val Tulsi = Color(0xFF3F8F2F)      // all good (darker green so it reads as text)
val Sindoor = Color(0xFFE5533D)    // tomato: scam / emergency / alerts
val Stone = Color(0xFFE1EADB)      // hairlines
val MutedInk = Color(0xFF5B6B60)   // secondary text

// older names used across the app, now pointing at the tokens
val Cream = Cotton
val Ink = Indigo
val Muted = MutedInk

/** Mukta covers Devanagari and Latin, so Hindi and English lines share one voice. */
val Mukta = FontFamily(
    Font(R.font.mukta_regular, FontWeight.Normal),
    Font(R.font.mukta_medium, FontWeight.Medium),
    Font(R.font.mukta_semibold, FontWeight.SemiBold),
    Font(R.font.mukta_bold, FontWeight.Bold),
)

@Composable
fun MagaTheme(content: @Composable () -> Unit) {
    val base = TextStyle(fontFamily = Mukta, color = Indigo)
    MaterialTheme(
        colorScheme = lightColorScheme(primary = Marigold, onPrimary = OnGreen, background = Cotton, surface = Paper,
            onSurface = Indigo, onBackground = Indigo, secondaryContainer = Stone, error = Sindoor),
        typography = Typography(
            bodyLarge = base.copy(fontSize = 22.sp), bodyMedium = base.copy(fontSize = 20.sp), bodySmall = base.copy(fontSize = 18.sp),
            titleLarge = base.copy(fontSize = 28.sp, fontWeight = FontWeight.SemiBold), titleMedium = base.copy(fontSize = 22.sp, fontWeight = FontWeight.SemiBold),
            labelLarge = base.copy(fontSize = 20.sp, fontWeight = FontWeight.SemiBold), labelMedium = base.copy(fontSize = 18.sp),
            headlineLarge = base.copy(fontSize = 40.sp, fontWeight = FontWeight.Bold),
        ),
        content = content,
    )
}
