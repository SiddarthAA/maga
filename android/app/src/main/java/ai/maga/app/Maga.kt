package ai.maga.app

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Handler
import android.os.Looper
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.sqrt

/** In-app screens the server can send her to. */
sealed interface Screen {
    data object Home : Screen
    data class Photos(val person: String?) : Screen
    data class Camera(val id: String, val purpose: String) : Screen
    data object Family : Screen
    data object Pair : Screen        // first run: scan the son's QR
    data object Onboard : Screen     // permissions walkthrough
}

/** A question on screen. `reminder` = the medicine reminder (warm card, "हाँ, ले ली" / "अभी नहीं", a chime). */
data class Ask(val id: String, val question: String, val reminder: Boolean = false, val item: String = "",
               val shownAt: Long = android.os.SystemClock.uptimeMillis()) {
    /** (header or null, yes, no) in her current language. */
    fun labels(lang: String): Triple<String?, String, String> {
        val en = lang.startsWith("en")
        return if (reminder) Triple(if (en) "Medicine time" else "दवाई का समय",   // the card shows the medicine itself, large
            if (en) "Yes, taken" else "हाँ, ले ली", if (en) "Later" else "बाद में")
        else Triple(null, if (en) "Yes" else "हाँ", if (en) "No" else "नहीं")
    }
}

/** One label per state, in her language, with Maga's self-gender from maga_voice (DECISIONS 54). */
fun statusLabel(s: String, en: Boolean): String {
    val rh = Maga.rh()
    return when (s) {
        "listening" -> if (en) "Listening…" else "सुन $rh हूँ…"
        "thinking" -> if (en) "Understanding…" else "समझ $rh हूँ…"
        "speaking" -> if (en) "Speaking… (tap to stop)" else "बोल $rh हूँ…"
        "acting" -> if (en) "Doing it…" else "कर $rh हूँ…"
        "offline" -> if (en) "No internet" else "इंटरनेट नहीं है"
        else -> if (en) "Tap to talk" else "बोलने के लिए दबाइए"
    }
}

/** Her words saying no (Hindi or English): while a card is open they block a yes tap. */
val NEGATIVE = Regex("नहीं|नही|बाद में|मत |\\bno\\b|\\bnot\\b|\\blater\\b", RegexOption.IGNORE_CASE)

/** A scam warning or an emergency, shown full screen until she taps OK. */
data class Urgent(val kind: String, val text: String, val say: String = "", val at: Long = System.currentTimeMillis())

/** Process-wide session: config, UI state, the WebSocket, mic and speaker. */
@SuppressLint("StaticFieldLeak")
object Maga {
    private const val TAG = "Maga"
    val TENANT: String get() = prefs.getString("tenant", "maga")!!
    /** Her name as the son entered it (from pairing), e.g. "Amma". */
    val name: String get() = prefs.getString("name", null) ?: USER.replaceFirstChar { it.uppercase() }
    /** Paired by QR, or set up by hand (--es host) before pairing existed: never show pairing to those phones. */
    val paired: Boolean get() = prefs.contains("paired") || prefs.contains("host")

    /**
     * maga://pair?host=…&tenant=…&user=…&code=… (DECISIONS #44): claim the code, store who this phone belongs to.
     * If the claim route isn't reachable, the QR's own tenant/user are used so the phone still works.
     */
    fun pair(uri: android.net.Uri, done: (String) -> Unit) {
        val host = uri.getQueryParameter("host")?.removePrefix("http://")?.removePrefix("https://")?.trimEnd('/')
        val code = uri.getQueryParameter("code").orEmpty()
        Thread {
            val base = "http://${host ?: this.host}"
            val claim = runCatching {
                val body = JSONObject().put("code", code).toString().toRequestBody("application/json".toMediaType())
                http.newCall(Request.Builder().url("$base/v1/pair/claim").post(body).build()).execute()
                    .use { r -> if (r.isSuccessful) JSONObject(r.body!!.string()) else null }
            }.getOrNull()
            val e = prefs.edit()
            host?.let { e.putString("host", it) }
            e.putString("tenant", claim?.optString("tenant")?.ifBlank { null } ?: uri.getQueryParameter("tenant") ?: "maga")
            e.putString("user", claim?.optString("user")?.ifBlank { null } ?: uri.getQueryParameter("user") ?: "amma")
            claim?.optString("name")?.ifBlank { null }?.let { e.putString("name", it) }
            claim?.optString("mode")?.ifBlank { null }?.let { e.putString("mode", it) }
            claim?.optJSONObject("guardian")?.let { g -> e.putString("guardian", g.optString("name")).putString("guardian_hi", g.optString("name_hi")) }
            e.putBoolean("paired", true).commit()
            Log.i(TAG, "paired: claim=${claim != null} user=$USER host=${this.host}")
            main.post { modeFlow.value = mode; reconnect(); done(name) }
        }.start()
    }
    /** The elder on this phone (household: amma, appa); `--es user appa` switches it. */
    var USER: String
        get() = prefs.getString("user", "amma")!!
        set(v) { prefs.edit().putString("user", v).apply(); reconnect() }

    lateinit var app: Context
    private val prefs by lazy { app.getSharedPreferences("maga", 0) }
    var host: String
        get() = prefs.getString("host", "10.0.2.2:8700")!!
        set(v) { prefs.edit().putString("host", v).apply(); reconnect() }
    var mode: String
        get() = prefs.getString("mode", "instruct")!!
        set(v) { prefs.edit().putString("mode", v).apply(); modeFlow.value = v; reconnect() }

    // UI state
    val status = MutableStateFlow("idle")       // idle | listening | thinking | speaking | acting
    val heard = MutableStateFlow("")            // her words (live caption)
    val said = MutableStateFlow("")             // Maga's words
    val level = MutableStateFlow(0f)            // mic loudness 0..1
    val outLevel = MutableStateFlow(0f)         // Maga's own voice loudness 0..1, from the audio actually playing
    /** maga_voice (DECISIONS 54): Maga's Hindi self-gender follows the son or daughter voice. */
    @Volatile var female = false
    fun rh() = if (female) "रही" else "रहा"
    /** How Maga addresses her (settings.address, e.g. "माँ"). */
    @Volatile var address = "माँ"
    /** Onboarding is on: the accessibility service points at the right row and switch inside Settings. */
    @Volatile var guiding = false
    @Volatile private var lastSayAt = 0L
    private var tts: android.speech.tts.TextToSpeech? = null

    /**
     * Onboarding line for `step`: the server speaks it in Maga's voice ({type:'onboard', step}); if no `say` comes back
     * within 1.5 s (route not there, offline), the phone's own Hindi voice says `line` so she's never left in silence.
     */
    fun onboard(step: String, line: String) {
        val sent = System.currentTimeMillis()
        send(frame("onboard").put("step", step))
        main.postDelayed({
            if (lastSayAt < sent) {
                if (tts == null) tts = android.speech.tts.TextToSpeech(app) { ok ->
                    if (ok == android.speech.tts.TextToSpeech.SUCCESS) { tts?.language = java.util.Locale("hi", "IN"); tts?.speak(line, 0, null, step) }
                } else tts?.speak(line, 0, null, step)
                said.value = line
            }
        }, 1500)
    }
    fun listeningTag() = if (lang.value.startsWith("en")) "Listening…" else "सुन ${rh()} हूँ…"
    /** While Maga works out the answer, the bubble says so instead of still showing her words. */
    fun thinkingLine() = statusLabel("thinking", lang.value.startsWith("en"))

    /**
     * A home-button tap ('भजन लगा दो', 'गाड़ी बुला दो', 'सिद्धार्थ को फ़ोन लगाओ'): sent as her turn, exactly as if she had
     * said it ({type:'text', text}). The answer comes back like any spoken turn; a question back opens a mic window.
     */
    fun sendText(text: String) {
        if (status.value == "speaking") { player.stop(); send(frame("barge_in")) }
        connect()
        heard.value = text; said.value = ""
        send(frame("text").put("text", text).put("lang", if (lang.value.startsWith("en")) "en-IN" else "hi-IN"))
        setStatus("thinking")
    }
    val connected = MutableStateFlow(false)
    val modeFlow = MutableStateFlow("instruct")
    val lang = MutableStateFlow("hi-IN")        // language of the latest transcript/say: labels follow it
    val ask = MutableStateFlow<Ask?>(null)
    val urgent = MutableStateFlow<Urgent?>(null)
    val ack = MutableStateFlow<String?>(null)
    /** A family task running on her phone (contracts.md 'Family tasks'): the banner text, or null. */
    val taskBanner = MutableStateFlow<String?>(null)
    @Volatile var taskId: String? = null      // the running family task; only then are screenshots sent to the son
    private val doneIds = LinkedHashSet<String>()   // confirm ids already answered
    /** The family member Maga talks about: (name, Hindi name), e.g. ("Siddarth", "सिद्धार्थ"); null until known. */
    val guardian = MutableStateFlow<Pair<String, String>?>(null)
    val screen = MutableStateFlow<Screen>(Screen.Home)
    val alerts = MutableStateFlow<List<JSONObject>>(emptyList())
    @Volatile var foreground = false            // MainActivity resumed
    @Volatile var talking = false               // she started a conversation (tap) and hasn't gone quiet
    @Volatile private var deferred: String? = null
    @Volatile private var lastFrame = 0L
    @Volatile private var quietUntil = 0L     // mic closes after this unless she keeps talking
    private var askWindow = false             // the confirm's voice window is open; its closing idle keeps the card
    private var windowMs = 0L                 // a server listening window, started once Maga stops speaking

    private val main = Handler(Looper.getMainLooper())
    private val http = OkHttpClient.Builder().pingInterval(15, TimeUnit.SECONDS).build()
    private var ws: WebSocket? = null

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        prefs.getString("guardian", null)?.let { guardian.value = it to prefs.getString("guardian_hi", "").orEmpty() }
        modeFlow.value = mode
        connect()
    }

    // ---- WebSocket -------------------------------------------------------------------------

    private fun connect() {
        if (ws != null) return
        val url = "ws://$host/v1/session?tenant=$TENANT&user=$USER"
        ws = http.newWebSocket(Request.Builder().url(url).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                connected.value = true
                main.post { clearAsk() }   // a new session: any old question is dead
                loadGuardian()
                webSocket.send(JSONObject().put("type", "start").put("mode", mode).put("lang", "auto").toString())   // DECISIONS #39: the server detects her language per turn
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                Log.i(TAG, "<- ${text.take(200)}")
                lastFrame = System.currentTimeMillis()
                val o = runCatching { JSONObject(text) }.getOrNull() ?: return
                // keep audio brackets in order with the binary frames (which skip the main thread)
                when (o.optString("type")) { "audio_start" -> player.begin(); "audio_end" -> player.end() }
                main.post { runCatching { handle(o) }.onFailure { Log.w(TAG, "bad frame $text", it) } }
            }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = player.write(bytes.toByteArray())
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = dropped(webSocket)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.w(TAG, "ws failure: ${t.message}"); dropped(webSocket)
            }
        })
    }

    /**
     * Who to name in "Call ___": settings.guardian {name, name_hi} if the backend sends it, else the first son or
     * daughter in her people list, with a Devanagari alias that isn't just a relation word (बेटा, बेटी).
     */
    private fun loadGuardian() = Thread {
        runCatching {
            fun get(path: String) = http.newCall(Request.Builder().url("http://$host/v1/tenants/$TENANT/users/$USER$path").build())
                .execute().use { if (it.isSuccessful) it.body!!.string() else null }
            val settings = get("/settings")?.let { JSONObject(it) }
            female = settings?.optString("maga_voice") == "daughter"
            settings?.optString("address")?.ifBlank { null }?.let { address = it }
            val g = settings?.optJSONObject("guardian")?.let { it.optString("name") to it.optString("name_hi") }
                ?: get("/people")?.let { org.json.JSONArray(it) }?.let { a ->
                    (0 until a.length()).map(a::getJSONObject).firstOrNull { it.optString("relation") in setOf("son", "daughter") }?.let { p ->
                        val aliases = p.optJSONArray("aliases")?.let { x -> List(x.length()) { x.getString(it) } }.orEmpty()
                        p.optString("name") to (p.optString("name_hi").ifBlank { null }
                            ?: aliases.firstOrNull { al -> al.any { it in '\u0900'..'\u097F' } && al !in setOf("बेटा", "बेटी", "बिटिया", "बेटे") }.orEmpty())
                    }
                }
            if (g != null && g.first.isNotBlank()) {
                prefs.edit().putString("guardian", g.first).putString("guardian_hi", g.second).apply()
                guardian.value = g
            }
        }.onFailure { Log.w(TAG, "guardian lookup failed: ${it.message}") }
    }.start()

    private fun dropped(w: WebSocket) {
        if (ws !== w) return
        ws = null; connected.value = false
        main.post { player.stop(); talking = false; deferred = null; clearAsk(); setStatus("idle") }
        main.postDelayed(::connect, 2000)
    }

    private fun reconnect() { ws?.close(1000, "reconnect"); ws = null; connected.value = false; connect() }

    fun send(o: JSONObject) { if (ws?.send(o.toString()) != true) Log.w(TAG, "not sent: ${o.optString("type")}") }
    fun frame(type: String) = JSONObject().put("type", type)
    fun toolResult(id: String, ok: Boolean, data: JSONObject = JSONObject()) =
        send(frame("tool_result").put("id", id).put("ok", ok).put("data", data))

    private fun handle(o: JSONObject) {
        when (o.optString("type")) {
            "transcript" -> {
                heard.value = o.optString("text")
                if (ask.value != null && NEGATIVE.containsMatchIn(heard.value)) yesBlockedUntil = android.os.SystemClock.uptimeMillis() + 2000
                if (talking) MagaA11yService.instance?.caption("“${heard.value}”", unsolicited = true)   // her words beside the orb
                o.optString("lang").takeIf { it.isNotBlank() }?.let { lang.value = it }
                quietUntil = maxOf(quietUntil, System.currentTimeMillis() + 8000)   // she's mid-sentence: keep the mic
                said.value = ""   // her new turn: drop the old reply
            }
            "say" -> {   // backend sends the full reply so far, so replace
                said.value = o.optString("text")
                lastSayAt = System.currentTimeMillis()
                // Maga's own calm words: `say` streams the whole reply so far, so keep the latest for this warning
                urgent.value?.let { u -> if (System.currentTimeMillis() - u.at < 30_000) urgent.value = u.copy(say = said.value) }
                o.optString("lang").takeIf { it.isNotBlank() }?.let { lang.value = it }
                // unsolicited speech (she isn't in a conversation) is a guardian warning
                MagaA11yService.instance?.caption(said.value, unsolicited = !talking)
            }
            "audio_start" -> setStatus("speaking")
            "audio_end" -> {}
            "state" -> onState(o)
            "tool" -> Tools.run(o.optString("id"), o.optString("name"), o.optJSONObject("args") ?: JSONObject())
            "task" -> onTask(o)
            "confirm_done" -> confirmDone(o.optString("id"), o.optBoolean("confirmed"))
            "confirm" -> showAsk(o.optString("id"), o.optString("question"), o.optString("kind"), o.optString("medication"))
            "alert" -> {
                alerts.value = listOf(o) + alerts.value
                val text = o.optString("text")
                val kind = when {
                    text.contains("emergency", true) -> "emergency"
                    text.contains("scam", true) -> "scam"
                    else -> null
                }
                if (o.optString("severity") == "critical" && kind != null) {
                    urgent.value = Urgent(kind, text)
                    if (!foreground) bringToFront()
                }
            }
            else -> Log.i(TAG, "unhandled ${o.optString("type")}")
        }
    }

    /**
     * DECISIONS #31: the mic streams only after her tap/hold, the wake word, or a server `listening` that carries
     * `window_ms` (Maga just asked her something). `idle` ends it. A bare `listening` never opens the mic.
     */
    /** The listen the mic belongs to now (contracts.md 'Turn-scoped listen'): ours when she tapped, the server's for a window. */
    @Volatile private var currentListen: String? = null
    @Volatile private var listenAt = 0L
    private var listenSeq = 0

    private fun onState(o: JSONObject) {
        val s = o.optString("status")
        // a late idle from an earlier turn must never close the mic she just opened
        if (s == "idle") {
            val lid = o.optString("listen").ifBlank { null }
            val stale = if (lid != null) currentListen != null && lid != currentListen
                        else talking && System.currentTimeMillis() - listenAt < 1500   // server without listen ids
            if (stale) { Log.i(TAG, "ignored stale idle (listen=$lid, current=$currentListen)"); return }
        }
        if (s == "listening" && o.has("window_ms")) o.optString("listen").ifBlank { null }?.let { currentListen = it }
        if (s == "idle") { talking = false; if (ask.value != null) { if (askWindow) askWindow = false else clearAsk() } }
        if (s == "listening" && ask.value != null && o.has("window_ms")) askWindow = true
        if (s == "listening" && !talking && o.has("window_ms")) { talking = true; windowMs = o.optLong("window_ms", 6000) }
        setStatus(s)
    }

    private fun setStatus(s: String) {
        // while audio is still playing she should see "speaking"; apply the server's latest state when it drains
        if (s == "speaking") deferred = null else if (player.busy) { deferred = s; return }
        val v = if (s == "listening" && !talking) "idle" else s
        if (v == "listening" && windowMs > 0) { quietUntil = System.currentTimeMillis() + windowMs; windowMs = 0 }
        status.value = v
        MagaA11yService.instance?.onStatus(v)
    }

    // ---- talk button ---------------------------------------------------------------------

    /**
     * The one button. Press: idle -> listen, speaking -> interrupt and listen.
     * Release: after a hold (push-to-talk) or on a second tap, she's done -> end_of_speech (saves the server's
     * ~1 s silence wait). A quick first tap leaves the mic open and the server endpoints by itself.
     */
    fun press(): Boolean = when (status.value) {
        "speaking" -> { player.stop(); send(frame("barge_in")); listen(); true }
        "idle" -> { listen(); true }
        else -> false
    }

    fun release(heldMs: Long, started: Boolean) {
        if (status.value == "listening" && (!started || heldMs > 600)) {
            send(frame("end_of_speech")); setStatus("thinking")
            // nothing heard (silence) or the server went quiet: don't leave her staring at "thinking"
            val at = lastFrame
            main.postDelayed({ if (status.value == "thinking" && lastFrame == at) { talking = false; setStatus("idle") } }, 8000)
        }
    }

    /** A runtime permission a feature needs right now; MainActivity asks for it (never as a burst at launch). */
    val askPermission = MutableStateFlow<String?>(null)

    /** Her tap, hold or wake word: tell the server a turn starts, then stream (12 s of silence ends it). */
    fun listen() {
        if (app.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            askPermission.value = android.Manifest.permission.RECORD_AUDIO
            if (!foreground) bringToFront()
            return
        }
        connect()
        currentListen = "a${++listenSeq}"; listenAt = System.currentTimeMillis()
        send(frame("listen").put("id", currentListen))
        talking = true
        quietUntil = System.currentTimeMillis() + 12_000
        if (!mic.running) app.startForegroundService(Intent(app, VoiceService::class.java))
        setStatus("listening")
    }

    fun showAsk(id: String, question: String, kind: String = "", item: String = "") {
        if (id in doneIds) return   // already answered (e.g. by voice before the card arrived)
        val reminder = kind == "reminder" || question.contains("दवाई ले ली") || question.contains("medicine", ignoreCase = true)
        val a = Ask(id, question, reminder, item)
        if (reminder) runCatching {   // a gentle chime, so she looks up even across the room
            android.media.RingtoneManager.getRingtone(app, android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_NOTIFICATION))?.play()
        }
        ask.value = a; askWindow = false
        said.value = question
        if (!foreground) MagaA11yService.instance?.showAsk(a) ?: bringToFront()
        main.postDelayed({ if (ask.value === a) clearAsk() }, 60_000)   // the server gives up at 60 s too
    }

    /** A 'no' she just said blocks a yes tap for 2 s (a stray touch must never mark a dose she declined). */
    @Volatile private var yesBlockedUntil = 0L

    /**
     * A tap on the card. Ghost-tap guards (Pixel r2: phantom touches marked doses taken): a yes within 1.2 s of the card
     * appearing, or within 2 s of her saying no, is ignored. `via` = card | overlay, so the dose log says how.
     */
    fun answer(a: Ask, yes: Boolean, via: String = "card") {
        val now = android.os.SystemClock.uptimeMillis()
        if (yes && (now - a.shownAt < 1200 || now < yesBlockedUntil)) { Log.i(TAG, "ignored early/blocked yes on ${a.id}"); return }
        clearAsk()
        if (!doneIds.add(a.id)) return   // already answered by voice or timed out: a late tap answers nothing
        if (doneIds.size > 50) doneIds.remove(doneIds.first())
        toolResult(a.id, true, JSONObject().put("confirmed", yes).put("via", via))
        if (a.reminder && yes) acknowledge()
    }

    /**
     * {type:'task', title, state}: 'सिद्धार्थ की ओर से: मंदिर की गाड़ी' while it runs, 'सिद्धार्थ से पूछ रहा हूँ…' while
     * it waits for his OK; gone a few seconds after it ends.
     */
    private fun onTask(o: JSONObject) {
        val en = lang.value.startsWith("en")
        val who = guardian.value?.let { if (en) it.first else it.second.ifBlank { it.first } } ?: if (en) "your son" else "बेटे"
        val title = o.optString("title").ifBlank { o.optString("request") }
        // only these states are a live task; cancelled, done, declined, failed, offline or anything unknown ends it
        val text = when (o.optString("state")) {
            "needs_approval" -> if (en) "Asking $who…" else "$who से पूछ ${rh()} हूँ…"
            "running", "queued" -> if (en) "From $who: $title" else "$who की ओर से: $title"
            else -> null
        }
        if (text != null) {
            taskId = o.optString("id").ifBlank { o.optString("task") }.ifBlank { "task" }
            taskBanner.value = text; MagaA11yService.instance?.banner(text)
        } else {
            taskId = null   // screenshots stop the moment the task ends
            main.postDelayed({ taskBanner.value = null; MagaA11yService.instance?.banner(null) }, 4000)
        }
    }

    /** The server closed a confirm some other way (her voice, a timeout, a newer question): close that card. */
    private fun confirmDone(id: String, confirmed: Boolean) {
        doneIds.add(id)
        val a = ask.value?.takeIf { it.id == id } ?: return
        clearAsk()
        if (a.reminder && confirmed) acknowledge()
    }

    /** A short, calm "noted" after a medicine is marked taken (1.5 s), in the app or over other apps. */
    private fun acknowledge() {
        val text = if (lang.value.startsWith("en")) "✓ Noted" else "✓ लिख लिया"
        ack.value = text
        if (!foreground) MagaA11yService.instance?.ack(text)
        main.postDelayed({ if (ack.value == text) ack.value = null }, 1500)
    }

    /** A card must never outlive its question: a tap on it would answer a dead call id. */
    private fun clearAsk() {
        if (ask.value == null) return
        ask.value = null; askWindow = false
        MagaA11yService.instance?.hideAsk()
    }

    /** Start an activity even when we're in the background (a11y service context is BAL-exempt). */
    fun launch(i: Intent): Boolean = try {
        (MagaA11yService.instance ?: app).startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true
    } catch (e: Exception) { Log.w(TAG, "launch failed: $i", e); false }

    fun bringToFront() = launch(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))

    // ---- audio ---------------------------------------------------------------------------

    val mic = Mic()
    val player = Player()

    class Mic {
        @Volatile var running = false
        @Volatile var inject: java.io.InputStream? = null   // debug: a 16k PCM file replaces the mic (headless emulator)

        @SuppressLint("MissingPermission")
        fun start() {
            if (running) return
            running = true
            Thread {
                val frame = 640 // 20 ms of 16 kHz s16le mono
                val min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
                val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, 16000,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, frame * 8))
                if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(rec.audioSessionId)?.enabled = true
                if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(rec.audioSessionId)?.enabled = true
                val wake = runCatching { Wake() }.onFailure { Log.w(TAG, "wake word off", it) }.getOrNull()
                rec.startRecording()
                val buf = ByteArray(frame)
                while (running) {
                    val n = rec.read(buf, 0, frame)
                    if (n <= 0) continue
                    if (!talking) {   // not in a conversation: only the on-device wake word hears her
                        level.value = 0f
                        injectInto(buf, n)   // debug wakepcm
                        if (status.value == "idle" && wake?.heard(buf, n) == true) main.post { if (status.value == "idle") { chime(); listen() } }
                        continue
                    }
                    if (status.value != "listening") { level.value = 0f; continue }
                    // a debug clip is consumed only once frames can reach the server, so its start isn't lost
                    if (connected.value && injectInto(buf, n)) main.postDelayed({ release(0, false) }, 300)
                    ws?.send(buf.toByteString(0, n))
                    var sum = 0.0
                    for (i in 0 until n / 2) {
                        val s = ((buf[2 * i + 1].toInt() shl 8) or (buf[2 * i].toInt() and 0xff)).toShort().toDouble()
                        sum += s * s
                    }
                    level.value = (sqrt(sum / (n / 2)) / 6000.0).coerceIn(0.0, 1.0).toFloat()
                    // nothing heard in the window: close the mic (server VAD does the real endpointing)
                    if (System.currentTimeMillis() > quietUntil) { talking = false; main.post { setStatus("idle") } }
                }
                rec.stop(); rec.release()
            }.apply { name = "maga-mic" }.start()
        }

        /** Overwrites buf with the next frame of the debug clip; true when the clip just ended. */
        private fun injectInto(buf: ByteArray, n: Int): Boolean {
            val f = inject ?: return false
            val k = f.read(buf, 0, n)
            if (k >= n) return false
            java.util.Arrays.fill(buf, maxOf(k, 0), n, 0); f.close(); inject = null
            return true
        }

        fun stop() { running = false }
    }

    private val tone by lazy { android.media.ToneGenerator(android.media.AudioManager.STREAM_MUSIC, 70) }
    private fun chime() = tone.startTone(android.media.ToneGenerator.TONE_PROP_ACK, 150)

    /** "Hey Maga" / "Hi Maga" / "Hello Maga" with sherpa-onnx keyword spotting (assets/kws, ~5 MB). */
    class Wake {
        private val kws = com.k2fsa.sherpa.onnx.KeywordSpotter(app.assets, com.k2fsa.sherpa.onnx.KeywordSpotterConfig(
            featConfig = com.k2fsa.sherpa.onnx.FeatureConfig(sampleRate = 16000, featureDim = 80),
            modelConfig = com.k2fsa.sherpa.onnx.OnlineModelConfig(
                transducer = com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig(
                    encoder = "kws/encoder.onnx", decoder = "kws/decoder.onnx", joiner = "kws/joiner.onnx"),
                tokens = "kws/tokens.txt", numThreads = 1, provider = "cpu", modelType = "zipformer2"),
            keywordsFile = "kws/keywords.txt"))
        private val stream = kws.createStream()
        private val f = FloatArray(320)

        fun heard(b: ByteArray, n: Int): Boolean {
            val k = n / 2
            for (i in 0 until k) f[i] = ((b[2 * i + 1].toInt() shl 8) or (b[2 * i].toInt() and 0xff)).toShort() / 32768f
            stream.acceptWaveform(if (k == f.size) f else f.copyOf(k), 16000)
            while (kws.isReady(stream)) {
                kws.decode(stream)
                if (kws.getResult(stream).keyword.isNotBlank()) { kws.reset(stream); Log.i(TAG, "wake word"); return true }
            }
            return false
        }
    }

    class Player {
        private val q = LinkedBlockingQueue<ByteArray>()
        private val END = ByteArray(0)
        @Volatile private var dropping = false
        @Volatile var busy = false
        private val attrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
        private val track: AudioTrack = AudioTrack.Builder()
            .setAudioAttributes(attrs)
            .setAudioFormat(AudioFormat.Builder().setSampleRate(16000)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(maxOf(AudioTrack.getMinBufferSize(16000, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT), 3200))
            .setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()

        init {
            Thread {
                while (true) {
                    val b = q.take()
                    if (b === END) {
                        Thread.sleep(track.bufferSizeInFrames / 16L + 60) // let the buffer drain
                        if (q.isEmpty()) {
                            busy = false; focus(false); outLevel.value = 0f
                            main.post { val d = deferred ?: if (talking) "listening" else "idle"; deferred = null; if (status.value == "speaking") setStatus(d) }
                        }
                        continue
                    }
                    if (track.playState != AudioTrack.PLAYSTATE_PLAYING) track.play()
                    var sum = 0.0
                    for (i in 0 until b.size / 2) { val v = ((b[2 * i + 1].toInt() shl 8) or (b[2 * i].toInt() and 0xff)).toShort().toDouble(); sum += v * v }
                    outLevel.value = (sqrt(sum / maxOf(1, b.size / 2)) / 5000.0).coerceIn(0.0, 1.0).toFloat()
                    track.write(b, 0, b.size)
                }
            }.apply { name = "maga-tts" }.start()
        }

        fun begin() { dropping = false; busy = true; focus(true) }

        // transient duck focus: YouTube lowers its volume under Maga instead of pausing (DECISIONS #31)
        private val am by lazy { app.getSystemService(android.media.AudioManager::class.java) }
        private val focusReq by lazy {
            android.media.AudioFocusRequest.Builder(android.media.AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(attrs).build()
        }
        private fun focus(on: Boolean) { runCatching { if (on) am.requestAudioFocus(focusReq) else am.abandonAudioFocusRequest(focusReq) } }
        fun write(b: ByteArray) { if (!dropping) q.put(b) }
        fun end() { if (!dropping) q.put(END) }
        fun stop() { dropping = true; busy = false; q.clear(); track.pause(); track.flush(); focus(false) }
    }
}
