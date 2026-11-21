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
import androidx.compose.runtime.Composable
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
        Text("मगा", fontSize = 40.sp, fontWeight = FontWeight.Black, color = Ink)
        Text("सिद्धार्थ ने मगा भेजा है।\nQR स्कैन कीजिए।", fontSize = 32.sp, fontWeight = FontWeight.SemiBold, color = Ink, lineHeight = 42.sp)
        Text("Siddarth sent you Maga. Scan the QR code on his screen.", fontSize = 18.sp, color = Muted)
        Box(Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(24.dp)).background(Color.Black), contentAlignment = Alignment.Center) {
            if (busy) Text("जुड़ रहा है…", color = Color.White, fontSize = 28.sp)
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
            else Text("कैमरा की अनुमति चाहिए", color = Color.White, fontSize = 24.sp)
        }
    }
}

// ---- after pairing: the permissions, one sentence of why each ---------------------------------

private class Step(val hi: String, val en: String, val why: String, val whyEn: String, val done: () -> Boolean, val open: () -> Unit)

@Composable
fun OnboardScreen() {
    val ctx = LocalContext.current
    var tick by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) { while (true) { delay(1000); tick++ } }   // re-check after she comes back from Settings
    val mic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { tick++ }
    fun go(i: Intent) = runCatching { ctx.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
    val steps = listOf(
        Step("माइक", "Microphone", "ताकि आप मगा से बात कर सकें।", "So you can talk to Maga.",
            { ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED },
            { mic.launch(Manifest.permission.RECORD_AUDIO) }),
        Step("स्क्रीन मदद", "Accessibility", "ताकि मगा स्क्रीन पर बता सके कहाँ दबाना है।", "So Maga can point at what to tap.",
            { MagaA11yService.instance != null }, { go(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }),
        Step("सूचनाएँ", "Notification access", "ताकि मगा धोखे वाले मैसेज पहचान सके।", "So Maga can catch scam messages.",
            { Settings.Secure.getString(ctx.contentResolver, "enabled_notification_listeners")?.contains(ctx.packageName) == true },
            { go(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }),
        Step("ऊपर दिखाना", "Display over apps", "ताकि मगा दूसरे ऐप में भी साथ रहे।", "So Maga stays with you in other apps.",
            { Settings.canDrawOverlays(ctx) }, { go(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${ctx.packageName}"))) }),
    )
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("नमस्ते ${hindiName(Maga.name)}!", fontSize = 36.sp, fontWeight = FontWeight.Black, color = Ink)
        Text("बस चार चीज़ें चालू करनी हैं।", fontSize = 24.sp, color = Ink)
        Text("Four quick settings. You can skip any of them.", fontSize = 16.sp, color = Muted)
        tick.let { _ ->
            steps.forEach { s ->
                val ok = s.done()
                Column(Modifier.fillMaxWidth().background(if (ok) Color(0xFFE5F2E5) else Color.White, RoundedCornerShape(20.dp)).padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(if (ok) "✓  ${s.hi}" else s.hi, fontSize = 28.sp, fontWeight = FontWeight.Bold, color = if (ok) Color(0xFF2E7D32) else Ink)
                    Text(s.why, fontSize = 20.sp, color = Ink)
                    Text("${s.en}: ${s.whyEn}", fontSize = 15.sp, color = Muted)
                    if (!ok) Row {
                        BigButton("चालू करें", Color(0xFFE8590C), Modifier.weight(1f)) { s.open() }
                    }
                }
            }
        }
        Spacer(Modifier.height(4.dp))
        BigButton("शुरू करें", Color(0xFF2E7D32), Modifier.fillMaxWidth()) { Maga.screen.value = Screen.Home }
        TextButton({ Maga.screen.value = Screen.Home }, Modifier.align(Alignment.CenterHorizontally)) { Text("बाद में  (Skip)", fontSize = 18.sp, color = Muted) }
    }
}
