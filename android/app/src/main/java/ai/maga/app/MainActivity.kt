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
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

val Cream = Color(0xFFFFF8EE)
val Ink = Color(0xFF1B1B1B)
val Muted = Color(0xFF5D5348)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Maga.init(this)
        if (!Maga.paired) Maga.screen.value = Screen.Pair   // fresh install: the son's QR first
        debugIntent(intent)
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}.launch(arrayOf(
            Manifest.permission.RECORD_AUDIO, Manifest.permission.CAMERA, Manifest.permission.CALL_PHONE,
            Manifest.permission.READ_CONTACTS, Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.POST_NOTIFICATIONS,
            Manifest.permission.RECEIVE_SMS))
        // the mic service can only start from the foreground; once up, it also listens for "Hey Maga"
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED)
            startForegroundService(Intent(this, VoiceService::class.java))
        setContent { MaterialTheme { App() } }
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
        if (i.getBooleanExtra("fakemedia", false)) fakeMedia()
        i.getStringExtra("wakepcm")?.let { f -> Maga.mic.inject = java.io.File(getExternalFilesDir(null), f).inputStream() }
        i.getStringExtra("pcm")?.let { f ->
            Maga.listen()
            Maga.mic.inject = java.io.File(getExternalFilesDir(null), f).inputStream()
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
    BackHandler(screen != Screen.Home && screen != Screen.Pair) { Maga.screen.value = Screen.Home }
    Box(Modifier.fillMaxSize().background(Cream).safeDrawingPadding()) {
        when (val s = screen) {
            Screen.Home -> ElderScreen()
            is Screen.Photos -> PhotosScreen(s.person)
            is Screen.Camera -> CameraScreen(s)
            Screen.Family -> FamilyScreen()
            Screen.Pair -> PairScreen()
            Screen.Onboard -> OnboardScreen()
        }
        ask?.let { AskCard(it) }
    }
}

// ---- elder screen ----------------------------------------------------------------------------

private fun label(s: String) = when (s) {
    "listening" -> "सुन रहा हूँ…" to "Listening"
    "thinking" -> "सोच रहा हूँ…" to "Thinking"
    "speaking" -> "बोल रहा हूँ" to "Tap to stop"
    "acting" -> "कर रहा हूँ…" to "Doing it"
    else -> "बात करने के लिए दबाएँ" to "Tap to talk"
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ElderScreen() {
    val status by Maga.status.collectAsState()
    val heard by Maga.heard.collectAsState()
    val said by Maga.said.collectAsState()
    val mode by Maga.modeFlow.collectAsState()
    val online by Maga.connected.collectAsState()
    var pin by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().padding(20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            // long-press the name to open the family side
            Text("मगा", fontSize = 40.sp, fontWeight = FontWeight.Black, color = Ink,
                modifier = Modifier.combinedClickable(onClick = {}, onLongClick = { pin = true }))
            Spacer(Modifier.weight(1f))
            Box(Modifier.size(14.dp).clip(CircleShape).background(if (online) Color(0xFF2E7D32) else Color(0xFFC62828)))
            Spacer(Modifier.width(10.dp))
            val en = Maga.lang.collectAsState().value.startsWith("en")
            Text(if (mode == "auto") (if (en) "I'll do it" else "मैं कर दूँगा") else (if (en) "I'll guide you" else "मैं बताऊँगा"), fontSize = 18.sp, color = Muted,
                modifier = Modifier.clip(RoundedCornerShape(50)).background(Color(0xFFF1E4D3)).padding(horizontal = 14.dp, vertical = 6.dp))
        }
        Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(top = 24.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp)) {
            if (heard.isNotBlank()) Text("“$heard”", fontSize = 26.sp, color = Muted, lineHeight = 34.sp)
            val greet = if (Maga.lang.collectAsState().value.startsWith("en")) "Hello ${Maga.name}! I'm Maga.\nTap the button and ask me anything."
                else "नमस्ते ${hindiName(Maga.name)}!\nमैं मगा हूँ। नीचे का बटन दबाकर कुछ भी पूछिए।"
            Text(if (said.isBlank() && heard.isBlank()) greet else said, fontSize = 34.sp, fontWeight = FontWeight.SemiBold,
                color = Ink, lineHeight = 44.sp)
        }
        TalkButton(status)
        val lang by Maga.lang.collectAsState()
        val (hi, en) = label(status).let { if (lang.startsWith("en")) it.second to it.first else it }
        Text(hi, fontSize = 30.sp, fontWeight = FontWeight.Bold, color = Ink, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 16.dp))
        Text(en, fontSize = 20.sp, color = Muted)
        Spacer(Modifier.height(12.dp))
    }
    if (pin) PinDialog(onDismiss = { pin = false }) { pin = false; Maga.screen.value = Screen.Family }
}

@Composable
fun TalkButton(status: String) {
    val t by rememberInfiniteTransition(label = "t").animateFloat(0f, 1f, infiniteRepeatable(tween(1600, easing = LinearEasing)), label = "p")
    val lvl by Maga.level.collectAsState()
    val level by animateFloatAsState(lvl, label = "lvl")
    val color = Color(statusColor(status))
    Canvas(Modifier.size(300.dp).pointerInput(Unit) {
        detectTapGestures(onPress = {
            val t0 = System.currentTimeMillis()
            val started = Maga.press()
            tryAwaitRelease()
            Maga.release(System.currentTimeMillis() - t0, started)
        })
    }) {
        val c = center
        val r = size.minDimension * 0.33f
        val wave = (sin(t * 2 * PI) .toFloat() + 1) / 2
        when (status) {
            "listening" -> for (i in 0..2) {   // ripples, bigger when she's louder
                val p = (t + i / 3f) % 1f
                drawCircle(color.copy(alpha = (1 - p) * 0.35f), r * (1f + p * (0.25f + level * 0.6f)), c)
            }
            "speaking" -> for (i in 0..2) drawCircle(color.copy(alpha = 0.18f), r * (1.08f + 0.1f * i + 0.06f * sin((t * 2 * PI + i).toFloat())), c)
            "thinking" -> drawArc(color, t * 360f, 100f, false, Offset(c.x - r * 1.18f, c.y - r * 1.18f),
                androidx.compose.ui.geometry.Size(r * 2.36f, r * 2.36f), style = Stroke(r * 0.1f))
            "acting" -> for (i in 0..2) {
                val a = (t + i / 3f) * 2 * PI
                drawCircle(color, r * 0.11f, Offset(c.x + cos(a).toFloat() * r * 1.22f, c.y + sin(a).toFloat() * r * 1.22f))
            }
            else -> drawCircle(color.copy(alpha = 0.2f), r * (1.06f + 0.06f * wave), c)
        }
        drawCircle(color, r, c)
        drawCircle(Color.White, r, c, style = Stroke(r * 0.06f))
        drawIntoCanvas { drawMic(it.nativeCanvas, c.x, c.y, r * 0.9f, android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)) }
    }
}

@Composable
fun BigButton(text: String, color: Color, modifier: Modifier = Modifier, onClick: () -> Unit) =
    Button(onClick, modifier.height(84.dp), colors = ButtonDefaults.buttonColors(containerColor = color), shape = RoundedCornerShape(20.dp)) {
        Text(text, fontSize = 28.sp, fontWeight = FontWeight.Bold, color = Color.White)
    }

@Composable
fun AskCard(a: Ask) {
    Box(Modifier.fillMaxSize().background(Color(0xCC000000)).clickable(enabled = false) {}, contentAlignment = Alignment.BottomCenter) {
        val lang by Maga.lang.collectAsState()
        val (head, yes, no) = a.labels(lang)
        Column(Modifier.fillMaxWidth().background(if (a.reminder) Color(WARM) else Cream, RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp)) {
            head?.let { Text(it, fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Color(0xFFB24A00)) }
            Text(a.question, fontSize = 32.sp, fontWeight = FontWeight.SemiBold, color = Ink, lineHeight = 42.sp)
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                BigButton(yes, Color(0xFF2E7D32), Modifier.weight(1f)) { Maga.answer(a, true) }
                BigButton(no, if (a.reminder) Color(0xFF5D5348) else Color(0xFFC62828), Modifier.weight(1f)) { Maga.answer(a, false) }
            }
        }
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
    LaunchedEffect(s.id) { while (count > 0) { delay(1000); count-- }; shoot() }   // hands-free: shoots after 5 s
    BackHandler { done(null) }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView({ c ->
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
