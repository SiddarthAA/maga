package ai.maga.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import kotlinx.coroutines.delay

/** Devanagari for the names families use, so the Hindi greeting reads naturally. */
fun hindiName(n: String): String = mapOf("amma" to "अम्मा", "appa" to "अप्पा", "maa" to "माँ", "papa" to "पापा",
    "dadi" to "दादी", "nani" to "नानी", "dada" to "दादा", "nana" to "नाना")[n.trim().lowercase()] ?: n

/**
 * Is our accessibility service on? Asked from AccessibilityManager's enabled list, because the service's own
 * `instance` can be null in this process while the system has it bound (that showed 'चालू करें' when it was on).
 */
fun a11yOn(ctx: android.content.Context): Boolean = MagaA11yService.instance != null ||
    ctx.getSystemService(android.view.accessibility.AccessibilityManager::class.java)
        .getEnabledAccessibilityServiceList(android.accessibilityservice.AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
        .any { it.resolveInfo.serviceInfo.packageName == ctx.packageName }

private fun pairUri(text: String?): Uri? = text?.takeIf { it.startsWith("maga://pair") }?.let(Uri::parse)

fun startPairing(uri: Uri) {
    Maga.pair(uri) { Maga.screen.value = Screen.Onboard }
}

// ---- first run: scan the QR the son made on the web ------------------------------------------

@Composable
fun PairScreen() {
    val ctx = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var camOk by remember { mutableStateOf(ContextCompat.checkSelfPermission(ctx, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) }
    var busy by remember { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { camOk = it }
    LaunchedEffect(Unit) { if (!camOk) ask.launch(Manifest.permission.CAMERA) }

    Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("नमस्ते!", fontSize = 40.sp, fontWeight = FontWeight.Bold, color = Indigo)
        Text("आपके परिवार ने आपके लिए मगा भेजा है।", fontSize = 30.sp, fontWeight = FontWeight.SemiBold, color = Indigo, lineHeight = 40.sp)
        Text("उनके फ़ोन पर जो QR है, उसके सामने यह फ़ोन रखिए।", fontSize = 24.sp, color = Indigo, lineHeight = 32.sp)
        Text("Hold this phone up to the QR code on your family's screen.", fontSize = 20.sp, color = MutedInk)
        Box(Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(28.dp)).background(Indigo).border(4.dp, Marigold, RoundedCornerShape(28.dp)),
            contentAlignment = Alignment.Center) {
            if (busy) Text("जुड़ रहा है…", color = Paper, fontSize = 30.sp)
            else if (camOk) AndroidView({ c ->
                PreviewView(c).also { pv ->
                    val reader = MultiFormatReader().apply { setHints(mapOf(DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE))) }
                    val analysis = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                    analysis.setAnalyzer(ContextCompat.getMainExecutor(c)) { img ->
                        val y = img.planes[0]
                        val data = ByteArray(y.buffer.remaining()).also(y.buffer::get)
                        val text = runCatching {
                            reader.decodeWithState(BinaryBitmap(HybridBinarizer(
                                PlanarYUVLuminanceSource(data, y.rowStride, img.height, 0, 0, img.width, img.height, false)))).text
                        }.getOrNull()
                        reader.reset(); img.close()
                        pairUri(text)?.let { if (!busy) { busy = true; startPairing(it) } }
                    }
                    val f = ProcessCameraProvider.getInstance(c)
                    f.addListener({
                        runCatching {
                            val p = f.get(); p.unbindAll()
                            p.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, Preview.Builder().build().also { it.surfaceProvider = pv.surfaceProvider }, analysis)
                        }
                    }, ContextCompat.getMainExecutor(c))
                }
            }, Modifier.fillMaxSize())
            else Text("कैमरा चालू करने की अनुमति दीजिए", color = Paper, fontSize = 24.sp)
        }
    }
}

// ---- after pairing: the permissions, one sentence of why each ---------------------------------

/** One permission: what to call it, why (Hindi + English), what Maga says, how to check it, how to open it. */
private class Step(val key: String, val hi: String, val why: String, val whyEn: String, val line: String,
                   val done: () -> Boolean, val open: () -> Unit, val hint: List<String>? = null)

private fun report(step: String, done: Boolean) = Thread {   // the son's web app shows these ticks
    runCatching {
        val body = org.json.JSONObject().put("step", step).put("done", done).toString()
            .toRequestBody("application/json".toMediaType())
        okhttp3.OkHttpClient().newCall(okhttp3.Request.Builder()
            .url("http://${Maga.host}/v1/tenants/${Maga.TENANT}/users/${Maga.USER}/onboarding").post(body).build()).execute().close()
    }
}.start()

/**
 * Voice-guided onboarding (DECISIONS 55): one big step per screen, Maga says what to do, the marigold arrow points
 * inside Settings once the screen helper is on, Maga comes back to the front by itself after each grant, and it ends
 * with a short "say नमस्ते मगा" test.
 */
@Composable
fun OnboardScreen() {
    val ctx = LocalContext.current
    val mic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
    fun go(i: Intent) = runCatching { ctx.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
    val maa = Maga.address
    val steps = remember {
        listOf(
            Step("mic", "माइक", "ताकि आप मुझसे बात कर सकें।", "So you can talk to Maga.",
                "$maa, पहले माइक चालू करते हैं, ताकि आप मुझसे बात कर सकें। नीचे वाला बड़ा बटन दबाइए, फिर अनुमति दीजिए।",
                { ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED },
                { mic.launch(Manifest.permission.RECORD_AUDIO) }),
            Step("accessibility", "स्क्रीन मदद", "ताकि मैं स्क्रीन पर बता सकूँ कहाँ दबाना है।", "So Maga can point at what to tap.",
                "अब स्क्रीन मदद चालू करनी है। बटन दबाइए, फिर मगा पर दबाइए, और ऊपर वाला बटन चालू कर दीजिए।",
                { a11yOn(ctx) }, { go(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                hint = listOf("मगा", "मगा का इस्तेमाल करें")),
            Step("notifications", "सूचनाएँ", "ताकि मैं धोखे वाले मैसेज पहचान सकूँ।", "So Maga can catch scam messages.",
                "अब सूचनाएँ। बटन दबाइए, फिर मगा के आगे वाला बटन चालू कीजिए। मैं तीर से दिखाता हूँ।",
                { Settings.Secure.getString(ctx.contentResolver, "enabled_notification_listeners")?.contains(ctx.packageName) == true },
                { go(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }),
            Step("overlay", "दूसरे ऐप में साथ", "ताकि मैं दूसरे ऐप में भी आपके साथ रहूँ।", "So Maga stays with you in other apps.",
                "आख़िरी चीज़। बटन दबाइए, और मगा के लिए यह अनुमति चालू कर दीजिए।",
                { Settings.canDrawOverlays(ctx) }, { go(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${ctx.packageName}"))) }),
        )
    }
    var i by remember { mutableIntStateOf(steps.indexOfFirst { !it.done() }.let { if (it < 0) steps.size else it }) }
    // speak each step once, guide inside Settings, and come back to the front as soon as it's granted
    LaunchedEffect(i) {
        if (i < steps.size) {
            Maga.onboard(steps[i].key, steps[i].line)
            Maga.guiding = true
        } else { Maga.guiding = false; MagaA11yService.instance?.guideSettings(false) }
    }
    LaunchedEffect(Unit) {
        while (true) {
            delay(700)
            if (i < steps.size && steps[i].done()) {
                report(steps[i].key, true)
                if (!Maga.foreground) Maga.bringToFront()
                i = steps.indexOfFirst { !it.done() }.let { if (it < 0) steps.size else it }
            }
        }
    }

    if (i >= steps.size) return VoiceTest()
    val s = steps[i]
    Column(Modifier.fillMaxSize().padding(28.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Text("${i + 1} / ${steps.size}", fontSize = 22.sp, color = MutedInk)
        Text(s.hi, fontSize = 44.sp, fontWeight = FontWeight.Bold, color = Indigo)
        Text(s.why, fontSize = 28.sp, color = Indigo, lineHeight = 38.sp)
        Text(s.whyEn, fontSize = 20.sp, color = MutedInk)
        s.hint?.let { (row, toggle) -> SettingsHint(row, toggle) }   // before the arrow can work, a picture of what to tap
        Spacer(Modifier.weight(1f))
        BigButton("अब यह बटन दबाइए", Marigold, Modifier.fillMaxWidth().height(104.dp)) { s.open() }
        QuietButton("बाद में करेंगे", Modifier.fillMaxWidth()) {
            report(s.key, false)
            i = (i + 1..steps.size).firstOrNull { it == steps.size || !steps[it].done() } ?: steps.size
        }
    }
}

/** A drawn stand-in for the Settings screens: tap the 'Maga' row, then switch it on. */
@Composable
private fun SettingsHint(row: String, toggle: String) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Paper).border(1.dp, Stone, RoundedCornerShape(18.dp)).padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("1", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = MarigoldInk, modifier = Modifier.width(30.dp))
            Text(row, fontSize = 24.sp, color = Indigo, modifier = Modifier.weight(1f).border(3.dp, Marigold, RoundedCornerShape(12.dp)).padding(12.dp))
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("2", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = MarigoldInk, modifier = Modifier.width(30.dp))
            Text(toggle, fontSize = 22.sp, color = Indigo, modifier = Modifier.weight(1f))
            Box(Modifier.width(56.dp).height(32.dp).clip(RoundedCornerShape(50)).background(Tulsi), contentAlignment = Alignment.CenterEnd) {
                Box(Modifier.padding(4.dp).size(24.dp).clip(RoundedCornerShape(50)).background(Paper))
            }
        }
    }
}

/** Ten seconds: "बोलकर देखिए: नमस्ते मगा". Any words heard count as a pass. */
@Composable
private fun VoiceTest() {
    val heard by Maga.heard.collectAsState()
    val status by Maga.status.collectAsState()
    var left by remember { mutableIntStateOf(10) }
    var ok by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        Maga.heard.value = ""; Maga.said.value = ""
        Maga.onboard("voice_test", "अब बोलकर देखिए: नमस्ते मगा।")
        delay(2600)   // let her hear the line before the mic opens
        Maga.listen()
        while (left > 0 && !ok) { delay(1000); left-- }
        report("voice_test", ok)
        delay(if (ok) 2200 else 1500)
        Maga.screen.value = Screen.Home
    }
    LaunchedEffect(heard) { if (heard.isNotBlank()) ok = true }
    Column(Modifier.fillMaxSize().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Spacer(Modifier.height(24.dp))
        Text(if (ok) "बहुत बढ़िया!" else "बोलकर देखिए:", fontSize = 34.sp, color = if (ok) Tulsi else MutedInk, fontWeight = FontWeight.SemiBold)
        Text(if (ok) "“$heard”" else "“नमस्ते मगा”", fontSize = 44.sp, fontWeight = FontWeight.Bold, color = Indigo, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
        Spacer(Modifier.weight(1f))
        TalkButton(status)
        Text(if (ok) "मैंने सुन लिया।" else if (left > 0) "$left" else "कोई बात नहीं, बाद में बात करेंगे।", fontSize = 30.sp, color = Indigo)
        Spacer(Modifier.height(12.dp))
    }
}
