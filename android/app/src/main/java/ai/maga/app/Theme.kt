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

// Design tokens from context/design/web-design-plan.md (DECISIONS #49-50): the parent app shares the son's web app palette.
val Cotton = Color(0xFFFAF7F1)     // background
val Paper = Color(0xFFFFFFFF)      // raised surfaces
val Indigo = Color(0xFF1F2547)     // text
val Marigold = Color(0xFFE39B2D)   // the one accent: the talk button, now/active
val MarigoldInk = Color(0xFF9E610D) // marigold for text on paper (AA); marigold itself is never body text
val Tulsi = Color(0xFF4E7B5B)      // all good
val Sindoor = Color(0xFFB9402F)    // scam / emergency only
val Stone = Color(0xFFE6DFD3)      // hairlines, inactive tracks
val MutedInk = Color(0xFF5D6280)   // secondary text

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
        colorScheme = lightColorScheme(primary = Marigold, onPrimary = Indigo, background = Cotton, surface = Paper,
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
