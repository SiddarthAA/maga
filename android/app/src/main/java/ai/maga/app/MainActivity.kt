package ai.maga.app

import android.Manifest
import android.content.ContentUris
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.os.Bundle
import android.provider.MediaStore
import android.util.Base64
import android.util.Size
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin


class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Maga.init(this)
        if (!Maga.paired) Maga.screen.value = Screen.Pair   // fresh install: the son's QR first
        debugIntent(intent)
        // permissions are asked one at a time: inside onboarding, or when a feature needs one (never a burst at launch)
        val ask = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            val p = Maga.askPermission.value; Maga.askPermission.value = null
            if (granted && p == Manifest.permission.RECORD_AUDIO) { startForegroundService(Intent(this, VoiceService::class.java)); Maga.listen() }
        }
        lifecycleScope.launch { Maga.askPermission.collect { p -> if (p != null) ask.launch(p) } }
        // the mic service can only start from the foreground; once up, it also listens for "Hey Maga"
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED)
            startForegroundService(Intent(this, VoiceService::class.java))
        setContent { MagaTheme { App() } }
        val light = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
        window.insetsController?.setSystemBarsAppearance(light, light)  // dark icons on the cream background
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        debugIntent(intent)
    }

    /**
     * adb hooks: --es host 10.0.2.2:8700 | --es tool '{"name":"open_photos","args":{"person":"Priya"}}'
     * | --es pcm ravi.pcm (16 kHz s16le in /sdcard/Android/data/ai.maga.app/files/, spoken as if into the mic)
     */
    private fun debugIntent(i: Intent) {
        i.data?.takeIf { it.scheme == "maga" && it.host == "pair" }?.let { startPairing(it); return }   // QR link opened directly
        i.getStringExtra("host")?.let { Maga.host = it }
        i.getStringExtra("user")?.let { Maga.USER = it }
        when (i.getStringExtra("screen")) { "pair" -> Maga.screen.value = Screen.Pair; "onboard" -> Maga.screen.value = Screen.Onboard; "home" -> Maga.screen.value = Screen.Home }
        if (i.getBooleanExtra("fakemedia", false)) fakeMedia()
        i.getStringExtra("wakepcm")?.let { f -> Maga.mic.inject = runCatching { java.io.File(getExternalFilesDir(null), f).inputStream() }.getOrNull() }
        i.getStringExtra("pcm")?.let { f ->
            Maga.listen()
            Maga.mic.inject = runCatching { java.io.File(getExternalFilesDir(null), f).inputStream() }.getOrNull()
        }
        i.getStringExtra("tool")?.let { t ->
            val o = JSONObject(t)
            window.decorView.postDelayed({ Tools.run(o.optString("id", "adb"), o.getString("name"), o.optJSONObject("args") ?: JSONObject()) }, 300)
        }
    }

    /** Debug: a playing media session titled "Hanuman Chalisa" that obeys play/pause, for media/media_control tests. */
    private fun fakeMedia() {
        val ms = android.media.session.MediaSession(this, "maga-test")
        fun set(state: Int) = ms.setPlaybackState(android.media.session.PlaybackState.Builder()
            .setActions(android.media.session.PlaybackState.ACTION_PLAY or android.media.session.PlaybackState.ACTION_PAUSE)
            .setState(state, 0, 1f).build())
        ms.setMetadata(android.media.MediaMetadata.Builder().putString(android.media.MediaMetadata.METADATA_KEY_TITLE, "Hanuman Chalisa").build())
        ms.setCallback(object : android.media.session.MediaSession.Callback() {
            override fun onPlay() = set(android.media.session.PlaybackState.STATE_PLAYING)
            override fun onPause() = set(android.media.session.PlaybackState.STATE_PAUSED)
        })
        set(android.media.session.PlaybackState.STATE_PLAYING); ms.isActive = true
    }

    override fun onResume() { super.onResume(); Maga.foreground = true; MagaA11yService.instance?.syncOrb() }
    override fun onPause() { super.onPause(); Maga.foreground = false; MagaA11yService.instance?.syncOrb() }
}

@Composable
fun App() {
    val screen by Maga.screen.collectAsState()
    val ask by Maga.ask.collectAsState()
    val urgent by Maga.urgent.collectAsState()
    BackHandler(screen != Screen.Home && screen != Screen.Pair) { Maga.screen.value = Screen.Home }
    Box(Modifier.fillMaxSize().background(Cotton).safeDrawingPadding()) {
        when (val s = screen) {
            Screen.Home -> ElderScreen()
            is Screen.Photos -> PhotosScreen(s.person)
            is Screen.Camera -> CameraScreen(s)
            Screen.Family -> FamilyScreen()
            Screen.Pair -> PairScreen()
            Screen.Onboard -> OnboardScreen()
        }
        urgent?.let { UrgentScreen(it) }
        ask?.let { AskCard(it) }
        Maga.ack.collectAsState().value?.let { t ->   // "✓ लिख लिया": calm, brief, then gone
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text(t, fontSize = 34.sp, fontWeight = FontWeight.Bold, color = Tulsi,
                    modifier = Modifier.clip(RoundedCornerShape(24.dp)).background(Paper).border(3.dp, Tulsi, RoundedCornerShape(24.dp))
                        .padding(horizontal = 36.dp, vertical = 22.dp))
            }
        }
    }
}

// ---- elder screen: one greeting, one button, what was said -----------------------------------

/** (what the button is doing, what she can do now) in her language. */
private fun label(s: String, en: Boolean): Pair<String, String> = when (s) {
    "listening" -> if (en) "Listening…" to "Speak now" else "सुन ${Maga.rh()} हूँ…" to "बोलिए"
    "thinking" -> if (en) "Thinking…" to "" else "सोच ${Maga.rh()} हूँ…" to ""
    "speaking" -> if (en) "Maga is speaking" to "Tap to stop" else "मगा बोल ${Maga.rh()} है" to "रोकने के लिए दबाइए"
    "acting" -> if (en) "Doing it…" to "" else "कर ${Maga.rh()} हूँ…" to ""
    else -> if (en) "Tap to talk" to "or say “Hey Maga”" else "बोलने के लिए दबाइए" to "या कहिए “हे मगा”"
}

private fun greeting(en: Boolean): String {
    val h = java.util.Calendar.getInstance().get(java.util.Calendar.HOUR_OF_DAY)
    val name = if (en) Maga.name else hindiName(Maga.name)
    val hello = when (h) {
        in 4..11 -> if (en) "Good morning" else "सुप्रभात"
        in 12..16 -> if (en) "Good afternoon" else "नमस्ते"
        in 17..20 -> if (en) "Good evening" else "शुभ संध्या"
        else -> if (en) "Hello" else "नमस्ते"
    }
    return "$hello, $name"
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ElderScreen() {
    val status by Maga.status.collectAsState()
    val heard by Maga.heard.collectAsState()
    val said by Maga.said.collectAsState()
    val online by Maga.connected.collectAsState()
    val en = Maga.lang.collectAsState().value.startsWith("en")
    var pin by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.fillMaxWidth()) {
            // long-press the greeting to open the family side
            Text(greeting(en), fontSize = 40.sp, fontWeight = FontWeight.Bold, color = Indigo, lineHeight = 48.sp,
                modifier = Modifier.combinedClickable(onClick = {}, onLongClick = { pin = true }))
            Text(SimpleDateFormat("EEEE, d MMMM", if (en) Locale.ENGLISH else Locale("hi", "IN")).format(Date()), fontSize = 22.sp, color = MutedInk)
            Row(Modifier.padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(12.dp).clip(CircleShape).background(if (online) Tulsi else Sindoor))
                Spacer(Modifier.width(10.dp))
                Text(if (online) (if (en) "Maga is connected" else "मगा जुड़ा हुआ है")
                     else (if (en) "No internet right now. I'll keep trying." else "अभी इंटरनेट नहीं मिल रहा। मैं कोशिश कर रहा हूँ।"),
                    fontSize = 22.sp, color = if (online) MutedInk else Sindoor)
            }
        }
        Maga.taskBanner.collectAsState().value?.let { t ->   // a family task: who asked, and what's happening
            Text(t, fontSize = 24.sp, fontWeight = FontWeight.SemiBold, color = Indigo,
                modifier = Modifier.padding(top = 14.dp).fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Paper)
                    .border(2.dp, Marigold, RoundedCornerShape(18.dp)).padding(horizontal = 20.dp, vertical = 14.dp))
        }
        // what she said and what Maga said back, large; a gentle hint when nothing has been said yet
        Box(Modifier.weight(1f).fillMaxWidth().padding(vertical = 20.dp), contentAlignment = Alignment.Center) {
            if (heard.isBlank() && said.isBlank()) {
                // instead of repeating "press the button", show what she can say
                val she = Maga.name.lowercase() in setOf("amma", "maa", "dadi", "nani", "mummy", "aai")
                Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(if (en) "You can say:" else "आप कह ${if (she) "सकती" else "सकते"} हैं:", fontSize = 24.sp, color = MutedInk)
                    val g = Maga.guardian.collectAsState().value
                    val call = if (en) "Call ${g?.first ?: "my son"}" else "${g?.second?.ifBlank { null } ?: g?.first ?: "बेटे"} को फ़ोन लगाओ"
                    (if (en) listOf(call, "Play bhajans", "When is my medicine?")
                     else listOf(call, "भजन लगा दो", "मेरी दवाई कब है?")).forEach {
                        Text("“$it”", fontSize = 28.sp, fontWeight = FontWeight.Medium, color = Indigo)
                    }
                }
            } else {
                // a long reply scrolls, and follows the words as they arrive so the newest line is always in view
                val scroll = rememberScrollState()
                LaunchedEffect(said) { scroll.animateScrollTo(scroll.maxValue) }
                Column(Modifier.fillMaxWidth().align(Alignment.TopCenter).clip(RoundedCornerShape(18.dp)).background(Paper)
                .border(1.dp, Stone, RoundedCornerShape(18.dp)).verticalScroll(scroll).padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)) {
                if (heard.isNotBlank()) Text("“$heard”", fontSize = 24.sp, color = MutedInk, lineHeight = 32.sp, maxLines = 3,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                if (said.isNotBlank()) Text(said, fontSize = 30.sp, fontWeight = FontWeight.SemiBold, color = Indigo, lineHeight = 40.sp)
                }
            }
        }
        TalkButton(status, if (said.length > 70) 200.dp else 280.dp)   // a long reply gets the room
        val (main, sub) = label(status, en)
        Text(main, fontSize = 30.sp, fontWeight = FontWeight.Bold, color = Indigo, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 14.dp))
        Text(sub.ifBlank { " " }, fontSize = 22.sp, color = MutedInk, textAlign = TextAlign.Center)
    }
    if (pin) PinDialog(onDismiss = { pin = false }) { pin = false; Maga.screen.value = Screen.Family }
}

@Composable
fun TalkButton(status: String, btn: androidx.compose.ui.unit.Dp = 280.dp) {
    val t by rememberInfiniteTransition(label = "t").animateFloat(0f, 1f, infiniteRepeatable(tween(1600, easing = LinearEasing)), label = "p")
    val lvl by Maga.level.collectAsState()
    val level by animateFloatAsState(lvl, label = "lvl")
    val outRaw by Maga.outLevel.collectAsState()
    val out by animateFloatAsState(outRaw, label = "out")
    val sz by androidx.compose.animation.core.animateDpAsState(btn, label = "btn")
    Canvas(Modifier.size(sz).pointerInput(Unit) {
        detectTapGestures(onPress = {
            val t0 = System.currentTimeMillis()
            val started = Maga.press()
            tryAwaitRelease()
            Maga.release(System.currentTimeMillis() - t0, started)
        })
    }) {
        val c = center
        val r = size.minDimension * 0.34f
        val wave = (sin(t * 2 * PI).toFloat() + 1) / 2
        when (status) {
            "listening" -> {   // a live level ring: the louder she speaks, the wider it opens
                drawCircle(Marigold.copy(alpha = 0.22f), r * (1.1f + level * 0.32f), c)
                drawCircle(Marigold, r * (1.1f + level * 0.32f), c, style = Stroke(r * 0.05f))
            }
            "speaking" -> {   // pulses with Maga's real voice
                drawCircle(Marigold.copy(alpha = 0.25f + out * 0.35f), r * (1.08f + out * 0.38f), c)
                for (i in 0..1) {
                    val p = (t + i / 2f) % 1f
                    drawCircle(Marigold.copy(alpha = (1 - p) * 0.5f), r * (1.08f + p * 0.3f), c, style = Stroke(r * 0.05f))
                }
            }
            "thinking" -> {   // full halo + a thick turning arc, mic dimmed: clearly "working on it"
                drawCircle(Marigold.copy(alpha = 0.28f), r * 1.3f, c)
                drawArc(Indigo.copy(alpha = 0.85f), t * 360f, 130f, false, Offset(c.x - r * 1.18f, c.y - r * 1.18f),
                    androidx.compose.ui.geometry.Size(r * 2.36f, r * 2.36f), style = Stroke(r * 0.11f, cap = androidx.compose.ui.graphics.StrokeCap.Round))
            }
            "acting" -> for (i in 0..2) {
                val a = (t + i / 3f) * 2 * PI
                drawCircle(Indigo, r * 0.08f, Offset(c.x + cos(a).toFloat() * r * 1.2f, c.y + sin(a).toFloat() * r * 1.2f))
            }
            else -> drawCircle(Marigold.copy(alpha = 0.16f), r * (1.06f + 0.05f * wave), c)
        }
        drawCircle(Marigold, r, c)
        drawCircle(Paper, r, c, style = Stroke(r * 0.05f))
        drawIntoCanvas { drawMic(it.nativeCanvas, c.x, c.y, r * 0.95f, android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG),
            if (status == "thinking" || status == "acting") Indigo.copy(alpha = 0.4f).toArgb() else Indigo.toArgb()) }
    }
}

/** The one primary action per screen is marigold with indigo text (AA); everything else is a quiet outline. */
@Composable
fun BigButton(text: String, color: Color, modifier: Modifier = Modifier, onClick: () -> Unit) =
    Button(onClick, modifier.height(84.dp), colors = ButtonDefaults.buttonColors(containerColor = color), shape = RoundedCornerShape(20.dp)) {
        Text(text, fontSize = 28.sp, fontWeight = FontWeight.Bold, color = if (color == Marigold) Indigo else Color.White)
    }

@Composable
fun QuietButton(text: String, modifier: Modifier = Modifier, onClick: () -> Unit) =
    androidx.compose.material3.OutlinedButton(onClick, modifier.height(72.dp), shape = RoundedCornerShape(20.dp),
        border = androidx.compose.foundation.BorderStroke(2.dp, Stone)) {
        Text(text, fontSize = 26.sp, fontWeight = FontWeight.SemiBold, color = Indigo)
    }

@Composable
fun AskCard(a: Ask) {
    Box(Modifier.fillMaxSize().background(Indigo.copy(alpha = 0.55f)).clickable(enabled = false) {}, contentAlignment = Alignment.BottomCenter) {
        val lang by Maga.lang.collectAsState()
        val (head, yes, no) = a.labels(lang)
        Column(Modifier.fillMaxWidth().background(Paper, RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)).padding(28.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp)) {
            if (a.reminder) {
                Text(head ?: "", fontSize = 26.sp, fontWeight = FontWeight.SemiBold, color = MarigoldInk)
                Text(a.item.ifBlank { a.question }, fontSize = 40.sp, fontWeight = FontWeight.Bold, color = Indigo, lineHeight = 48.sp)
                if (a.item.isNotBlank()) Text(a.question, fontSize = 26.sp, color = Indigo, lineHeight = 36.sp)
            } else Text(a.question, fontSize = 32.sp, fontWeight = FontWeight.SemiBold, color = Indigo, lineHeight = 42.sp)
            Spacer(Modifier.height(4.dp))
            CardButton(yes, true) { Maga.answer(a, true, "card") }
            CardButton(no, false) { Maga.answer(a, false, "card") }
        }
    }
}

/** A card answer button that only counts a real press (held >= 80 ms); stray contact is shorter. */
@Composable
fun CardButton(text: String, primary: Boolean, onTap: () -> Unit) {
    val shape = RoundedCornerShape(20.dp)
    Box(Modifier.fillMaxWidth().height(if (primary) 96.dp else 72.dp).clip(shape)
        .background(if (primary) Marigold else Paper).border(if (primary) 0.dp else 2.dp, Stone, shape)
        .pointerInput(Unit) {
            detectTapGestures(onPress = {
                val t0 = System.currentTimeMillis()
                if (tryAwaitRelease() && System.currentTimeMillis() - t0 >= 80) onTap()
            })
        }, contentAlignment = Alignment.Center) {
        Text(text, fontSize = if (primary) 28.sp else 26.sp, fontWeight = FontWeight.Bold, color = Indigo)
    }
}

/** Scam warning or emergency: full screen, calm. Sindoor marks it, the words do the work, one way out. */
@Composable
fun UrgentScreen(u: Urgent) {
    val en = Maga.lang.collectAsState().value.startsWith("en")
    val scam = u.kind == "scam"
    Column(Modifier.fillMaxSize().background(Color(0xFFF8ECE8)).clickable(enabled = false) {}.padding(28.dp),
        verticalArrangement = Arrangement.spacedBy(22.dp)) {
        Spacer(Modifier.height(24.dp))
        Box(Modifier.width(64.dp).height(6.dp).clip(RoundedCornerShape(50)).background(Sindoor))
        Text(if (scam) (if (en) "This message looks like a scam" else "यह मैसेज धोखा लगता है")
             else (if (en) "I'm right here with you" else "मैं आपके साथ हूँ, ${hindiName(Maga.name)}"),
            fontSize = 38.sp, fontWeight = FontWeight.Bold, color = Sindoor, lineHeight = 46.sp)
        Text(u.say.ifBlank {
            if (scam) (if (en) "Don't share any OTP, PIN or money, and don't call that number. I've told the family."
                       else "किसी को OTP, PIN या पैसे मत दीजिए। उस नंबर पर फ़ोन मत कीजिए। मैंने घरवालों को बता दिया है।")
            else Maga.guardian.value.let { g ->
                if (en) "I've told ${g?.first ?: "the family"}. Sit down comfortably and breathe slowly."
                else "मैंने ${g?.second?.ifBlank { null } ?: g?.first ?: "घरवालों"} को खबर कर दी है। आराम से बैठिए और धीरे-धीरे साँस लीजिए।"
            }
        }, fontSize = 28.sp, color = Indigo, lineHeight = 40.sp)
        Spacer(Modifier.weight(1f))
        BigButton(if (en) "OK" else "ठीक है", Marigold, Modifier.fillMaxWidth().height(96.dp)) { Maga.urgent.value = null }
    }
}

// ---- photos ----------------------------------------------------------------------------------

@Composable
fun PhotosScreen(person: String?) {
    val ctx = LocalContext.current
    var photos by remember { mutableStateOf<List<ImageBitmap>?>(null) }
    var big by remember { mutableStateOf<ImageBitmap?>(null) }
    LaunchedEffect(person) {
        photos = withContext(Dispatchers.IO) { serverPhotos(person).ifEmpty { devicePhotos(ctx, person) } }
    }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(person?.let { "$it की फ़ोटो" } ?: "परिवार की फ़ोटो", fontSize = 32.sp, fontWeight = FontWeight.Bold, color = Ink, modifier = Modifier.weight(1f))
            BigButton("वापस", Color(0xFF5D5348)) { Maga.screen.value = Screen.Home }
        }
        Spacer(Modifier.height(12.dp))
        when {
            photos == null -> Text("फ़ोटो खोल रहा हूँ…", fontSize = 26.sp, color = Muted)
            photos!!.isEmpty() -> Text("अभी कोई फ़ोटो नहीं है।", fontSize = 26.sp, color = Muted)
            else -> LazyVerticalGrid(GridCells.Fixed(2), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(photos!!) { b ->
                    Image(b, null, contentScale = ContentScale.Crop,
                        modifier = Modifier.aspectRatio(1f).clip(RoundedCornerShape(16.dp)).clickable { big = b })
                }
            }
        }
    }
    big?.let { b ->
        Box(Modifier.fillMaxSize().background(Color.Black).clickable { big = null }, contentAlignment = Alignment.Center) {
            Image(b, null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
        }
    }
}

/** Family photos from the backend (server/data/family/photos/<person>/); all people if that person has none. */
private suspend fun serverPhotos(person: String?): List<ImageBitmap> = runCatching {
    suspend fun urls(p: String?): List<String> {
        val m = JSONObject(Api.call("GET", "${Api.tenant}/photos" + (p?.let { "?person=" + android.net.Uri.encode(it) } ?: "")))
        return m.keys().asSequence().flatMap { k -> m.getJSONArray(k).let { a -> List(a.length()) { a.getString(it) } } }.toList()
    }
    (person?.let { urls(it) }?.ifEmpty { null } ?: urls(null)).take(30).mapNotNull { u ->
        val raw = Api.bytes(u)
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(raw, 0, raw.size, o)
        o.inSampleSize = maxOf(1, maxOf(o.outWidth, o.outHeight) / 1080); o.inJustDecodeBounds = false
        BitmapFactory.decodeByteArray(raw, 0, raw.size, o)?.asImageBitmap()
    }
}.getOrDefault(emptyList())

/** Fallback: photos on the phone, Pictures/<Person>/ first. */
private fun devicePhotos(ctx: android.content.Context, person: String?): List<ImageBitmap> {
    fun query(sel: String?, args: Array<String>?) = ctx.contentResolver.query(
        MediaStore.Images.Media.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.Images.Media._ID), sel, args,
        "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
        generateSequence { if (c.moveToNext()) c.getLong(0) else null }.take(40).toList()
    } ?: emptyList()
    val ids = person?.let { query("${MediaStore.Images.Media.BUCKET_DISPLAY_NAME} LIKE ?", arrayOf(it)) }?.ifEmpty { null } ?: query(null, null)
    return ids.mapNotNull { id ->
        runCatching { ctx.contentResolver.loadThumbnail(ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id), Size(720, 720), null).asImageBitmap() }.getOrNull()
    }
}

// ---- camera ----------------------------------------------------------------------------------

@Composable
fun CameraScreen(s: Screen.Camera) {
    val ctx = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val capture = remember { ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY).build() }
    var count by remember { mutableIntStateOf(5) }
    var busy by remember { mutableStateOf(false) }

    fun done(jpeg: ByteArray?, why: String = "cancelled") {
        if (jpeg != null) Maga.send(Maga.frame("image").put("id", s.id).put("jpeg_b64", Base64.encodeToString(jpeg, Base64.NO_WRAP)))
        else Maga.toolResult(s.id, false, JSONObject().put("error", why))
        Maga.screen.value = Screen.Home
    }
    fun shoot() {
        if (busy) return; busy = true
        capture.takePicture(ContextCompat.getMainExecutor(ctx), object : ImageCapture.OnImageCapturedCallback() {
            override fun onCaptureSuccess(img: ImageProxy) { val j = shrink(img); img.close(); done(j) }
            // ponytail: no camera (headless emulator) -> newest photo on the phone, so the beat still runs end to end
            override fun onError(e: ImageCaptureException) { done(newestPhoto(ctx), "no camera") }
        })
    }
    var camOk by remember { mutableStateOf(ctx.checkSelfPermission(Manifest.permission.CAMERA) == android.content.pm.PackageManager.PERMISSION_GRANTED) }
    val askCam = androidx.activity.compose.rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { camOk = it }
    LaunchedEffect(Unit) { if (!camOk) askCam.launch(Manifest.permission.CAMERA) }
    LaunchedEffect(s.id, camOk) { if (!camOk) return@LaunchedEffect; count = 5; while (count > 0) { delay(1000); count-- }; shoot() }   // hands-free: shoots after 5 s
    BackHandler { done(null) }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        if (camOk) AndroidView({ c ->
            PreviewView(c).also { pv ->
                val f = ProcessCameraProvider.getInstance(c)
                f.addListener({
                    runCatching {
                        val p = f.get(); p.unbindAll()
                        p.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, Preview.Builder().build().also { it.surfaceProvider = pv.surfaceProvider }, capture)
                    }
                }, ContextCompat.getMainExecutor(c))
            }
        }, Modifier.fillMaxSize())
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Color(0x99000000)).padding(20.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text(if (busy) "देख रहा हूँ…" else "फ़ोन स्थिर रखिए… $count", fontSize = 30.sp, color = Color.White, fontWeight = FontWeight.Bold)
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                BigButton("फ़ोटो लें", Color(0xFFE8590C), Modifier.weight(1f)) { shoot() }
                BigButton("रहने दें", Color(0xFF5D5348), Modifier.weight(1f)) { done(null) }
            }
        }
    }
}

private fun newestPhoto(ctx: android.content.Context): ByteArray? = runCatching {
    val id = ctx.contentResolver.query(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.Images.Media._ID), null, null,
        "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { if (it.moveToFirst()) it.getLong(0) else null } ?: return null
    val b = ctx.contentResolver.loadThumbnail(ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id), Size(1024, 1024), null)
    ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
}.getOrNull()

/** JPEG from CameraX, rotated upright and capped at 1024 px so the frame stays small. */
private fun shrink(img: ImageProxy): ByteArray? = runCatching {
    val buf = img.planes[0].buffer
    val raw = ByteArray(buf.remaining()).also(buf::get)
    var b = BitmapFactory.decodeByteArray(raw, 0, raw.size)
    val scale = 1024f / maxOf(b.width, b.height)
    val m = Matrix().apply { if (scale < 1f) postScale(scale, scale); postRotate(img.imageInfo.rotationDegrees.toFloat()) }
    b = Bitmap.createBitmap(b, 0, 0, b.width, b.height, m, true)
    ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
}.getOrNull()
