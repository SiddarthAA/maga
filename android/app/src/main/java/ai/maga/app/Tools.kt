package ai.maga.app

import android.content.Intent
import android.net.Uri
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.provider.ContactsContract
import android.telecom.TelecomManager
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Device tools from the contracts.md table. Each replies with exactly one frame for its id. */
object Tools {
    private const val YT = "com.google.android.youtube"
    private const val MAPS = "com.google.android.apps.maps"

    // ponytail: hard-coded bhajans (DECISIONS #19); the server can also pass args.video_id directly
    private val bhajans = linkedMapOf(
        "hanuman" to "AETFvQonfV8",   // Shree Hanuman Chalisa, Hariharan / Gulshan Kumar
        "chalisa" to "AETFvQonfV8",
        "bhajan" to "AETFvQonfV8",
    )

    fun run(id: String, name: String, args: JSONObject) {
        Log.i("Maga", "tool $name $args")
        val a11y = MagaA11yService.instance
        val ok = { data: JSONObject -> Maga.toolResult(id, true, data) }
        val fail = { why: String -> Maga.toolResult(id, false, JSONObject().put("error", why)) }
        when (name) {
            "call_contact" -> {
                val name = args.optString("name")
                val number = args.optString("number").ifBlank { lookup(name) }
                if (number != null) { call(number, ok, fail); return }
                // not in the phone's contacts: the family's people list on the backend (name or alias)
                CoroutineScope(Dispatchers.IO).launch {
                    val n = runCatching { familyNumber(name) }.getOrNull()
                    withContext(Dispatchers.Main) { if (n != null) call(n, ok, fail) else fail("no number for $name") }
                }
            }
            "play_youtube" -> {
                val q = args.optString("query")
                // the same video is paused in YouTube: bring it back and resume instead of searching again
                val paused = MediaWatch.top()?.takeIf { it.packageName == YT && MediaWatch.state(it) == "paused" }
                val title = MediaWatch.title(paused)?.lowercase()
                if (paused != null && title != null && (q.isBlank() || q.lowercase().split(" ").any { it.length >= 4 && title.contains(it) })) {
                    Maga.app.packageManager.getLaunchIntentForPackage(YT)?.let { Maga.launch(it) }
                    paused.transportControls.play()
                    return ok(JSONObject().put("resumed", true).put("title", MediaWatch.title(paused)))
                }
                val vid = args.optString("video_id").ifBlank { bhajans.entries.firstOrNull { q.lowercase().contains(it.key) }?.value }
                    ?: bhajans.values.first().takeIf { q.isBlank() }
                val i = if (vid != null) Intent(Intent.ACTION_VIEW, Uri.parse("vnd.youtube:$vid"))
                        else Intent(Intent.ACTION_SEARCH).putExtra("query", q)
                // a fresh YouTube task: otherwise the old video's player comes back and the new one never loads
                if (Maga.launch(i.setPackage(YT).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK))) {
                    MagaA11yService.instance?.let { if (vid == null) it.playFirstResult() else it.skipAds() }
                    ok(JSONObject().put("video_id", vid ?: "").put("search", vid == null))
                } else fail("youtube missing")
            }
            "open_photos" -> {
                Maga.screen.value = Screen.Photos(args.optString("person").ifBlank { args.optString("album") }.ifBlank { null })
                Maga.bringToFront(); ok(JSONObject())
            }
            "open_camera_and_capture" -> {
                Maga.screen.value = Screen.Camera(id, args.optString("purpose")) // the camera screen replies with `image`
                Maga.bringToFront()
            }
            "open_ride" -> {
                // contracts.md open_ride: resolve the drop on the phone, open Uber with it set, so Maga never types or picks
                val query = args.optString("drop_query").ifBlank { args.optString("drop_name") }
                val name = args.optString("drop_name").ifBlank { query }
                if (query.isBlank()) return fail("no destination")
                if (!android.location.Geocoder.isPresent()) return fail("no geocoder on this phone")
                Thread {
                    val found = runCatching { geocode(query, args.optBoolean("accept")) }.onFailure { Log.w("Maga", "geocode failed", it) }.getOrNull()
                    Handler(Looper.getMainLooper()).post {
                        val (a, used) = found ?: return@post Maga.toolResult(id, false, JSONObject()
                            .put("error", if (candidate != null) "no good match" else "no match").apply { candidate?.let { put("candidate", it) } })
                        val line = a.getAddressLine(0) ?: name
                        val uri = "uber://?action=setPickup&pickup=my_location&dropoff[latitude]=${a.latitude}&dropoff[longitude]=${a.longitude}" +
                            "&dropoff[nickname]=${Uri.encode(name)}&dropoff[formatted_address]=${Uri.encode(line)}"
                        val i = Intent(Intent.ACTION_VIEW, Uri.parse(uri)).setPackage("com.ubercab").addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK)
                        if (!Maga.launch(i)) return@post fail("uber not installed")
                        val res = JSONObject().put("lat", a.latitude).put("lng", a.longitude).put("address", line).put("query", used).put("via", "geocoder")
                        val svc = MagaA11yService.instance ?: return@post ok(res.put("products", JSONObject.NULL))   // can't look: say so
                        // ok only when Uber really applied the drop and shows rides to choose from (watch up to 6 s)
                        val h = Handler(Looper.getMainLooper()); val until = System.currentTimeMillis() + 6000
                        h.post(object : Runnable {
                            override fun run() {
                                when {
                                    svc.uberProducts() -> ok(res.put("products", true))
                                    System.currentTimeMillis() > until -> Maga.toolResult(id, false, res.put("error", "uber did not apply the drop").put("products", false))
                                    else -> h.postDelayed(this, 400)
                                }
                            }
                        })
                    }
                }.start()
            }
            "open_maps" -> {
                val q = Uri.encode(args.optString("query"))
                val mode = args.optString("mode", "search")
                val nav = mode == "navigate" || mode == "drive"
                val travel = if (mode == "drive" || args.optString("travel") in setOf("drive", "d")) "d" else "w"   // she walks unless told to drive
                val uri = Uri.parse(if (nav) "google.navigation:q=$q&mode=$travel" else "geo:0,0?q=$q")
                // Maga.launch goes through the a11y service, so this works while we're in the background
                when {
                    Maga.launch(Intent(Intent.ACTION_VIEW, uri).setPackage(MAPS)) -> ok(JSONObject().put("opened", true).put("app", MAPS))
                    Maga.launch(Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=$q"))) -> ok(JSONObject().put("opened", true).put("app", "other"))
                    else -> fail("no maps app")
                }
            }
            "open_app" -> {
                val pkg = args.optString("package").ifBlank { findApp(args.optString("name")) } ?: return fail("app not found")
                // an optional deep link (e.g. Uber with the drop filled in), in that app; else the plain launch
                args.optString("uri").ifBlank { null }?.let { u ->
                    val deep = Intent(Intent.ACTION_VIEW, Uri.parse(u)).setPackage(pkg)
                    if (args.optBoolean("fresh")) deep.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK)
                    if (Maga.launch(deep)) return ok(JSONObject().put("package", pkg).put("uri", true))
                }
                val i = Maga.app.packageManager.getLaunchIntentForPackage(pkg) ?: return fail("not installed: $pkg")
                if (!args.optBoolean("fresh")) return if (Maga.launch(i)) ok(JSONObject().put("package", pkg)) else fail("launch failed")
                // fresh: a clean restart (e.g. Uber stuck on 'Something went wrong'): home first, then a new task that
                // clears the old one, so the app can't resume the stuck screen
                a11y?.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME)
                Handler(Looper.getMainLooper()).postDelayed({
                    if (Maga.launch(i.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK))) ok(JSONObject().put("package", pkg).put("fresh", true)) else fail("launch failed")
                }, 500)
            }
            "confirm" -> Maga.showAsk(id, args.optString("question"), args.optString("kind"), args.optString("medication"))
            "media_control" -> {
                val action = args.optString("action")
                val am = Maga.app.getSystemService(AudioManager::class.java)
                if (action == "volume_up" || action == "volume_down") {   // about 2 notches, with the system volume bar shown
                    val dir = if (action == "volume_up") AudioManager.ADJUST_RAISE else AudioManager.ADJUST_LOWER
                    repeat(2) { am.adjustStreamVolume(AudioManager.STREAM_MUSIC, dir, AudioManager.FLAG_SHOW_UI) }
                    return ok(JSONObject().put("volume", am.getStreamVolume(AudioManager.STREAM_MUSIC)).put("max", am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)))
                }
                if (action == "close") {   // stop the video and bring Maga back, so YouTube is gone from her view
                    MediaWatch.top()?.transportControls?.pause() ?: run {
                        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PAUSE)); am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PAUSE))
                    }
                    Maga.screen.value = Screen.Home
                    Maga.bringToFront()
                    a11y?.dismissPip()   // a YouTube ad/player PiP must not stay over Maga's home
                    return ok(JSONObject().put("closed", true))
                }
                val c = MediaWatch.top()
                if (c != null) c.transportControls.let { t ->
                    when (action) { "play" -> t.play(); "pause" -> t.pause(); "next" -> t.skipToNext(); "previous" -> t.skipToPrevious(); else -> return fail("unknown action $action") }
                } else {   // no session visible (no listener grant): a media key reaches whoever holds media focus
                    val code = when (action) {
                        "play" -> KeyEvent.KEYCODE_MEDIA_PLAY; "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE
                        "next" -> KeyEvent.KEYCODE_MEDIA_NEXT; "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS; else -> return fail("unknown action $action")
                    }
                    val am = Maga.app.getSystemService(AudioManager::class.java)
                    am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code)); am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
                }
                // reply with what actually happened once the player has reacted
                Handler(Looper.getMainLooper()).postDelayed({
                    val now = MediaWatch.top()
                    ok(JSONObject().put("app", now?.packageName ?: "").put("state", MediaWatch.state(now)).put("title", MediaWatch.title(now) ?: ""))
                }, 800)
            }
            "read_screen" -> a11y?.sendScreen(id) ?: fail("accessibility off")
            "ui_action" -> if (args.optString("action") == "dismiss_notifications") {
                val n = GuardianListener.instance?.snoozeAll() ?: return fail("notification access is off")
                ok(JSONObject().put("snoozed", n))
            } else a11y?.let {
                it.act(args.optString("action"), args.optInt("node_id", -1), args.optString("text"), args.optString("direction", "down"),
                    args.optString("name"), args.optJSONObject("target")) { err, via ->
                    it.afterStep()
                    if (err == null) ok(JSONObject().apply { via?.let { v -> put("via", v) } })
                    else Maga.toolResult(id, false, JSONObject().put("error", err).apply { via?.let { v -> put("via", v) } })
                }
            } ?: fail("accessibility off")
            "highlight" -> a11y?.let {
                if (!it.highlight(id, args.optInt("node_id", -1), args.optInt("x", -1), args.optInt("y", -1), args.optString("hint"))) fail("no such node")
            } ?: fail("accessibility off")
            else -> fail("unknown tool $name")
        }
    }

    // CALL_PHONE may be denied: runCatching catches the SecurityException and falls back to the dialer.
    @android.annotation.SuppressLint("MissingPermission")
    private fun call(number: String, ok: (JSONObject) -> Unit, fail: (String) -> Unit) = runCatching {
        Maga.app.getSystemService(TelecomManager::class.java).placeCall(Uri.fromParts("tel", number, null),
            Bundle().apply { putBoolean(TelecomManager.EXTRA_START_CALL_WITH_SPEAKERPHONE, true) })
    }.onSuccess { ok(JSONObject().put("number", number)) }
        .onFailure { if (Maga.launch(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")))) ok(JSONObject().put("number", number).put("dialer", true)) else fail("${it.message}") }

    private suspend fun familyNumber(name: String): String? {
        val q = name.trim().lowercase().ifBlank { return null }
        return Api.list("${Api.u}/people").firstOrNull { p ->
            val names = listOf(p.optString("name")) + (p.optJSONArray("aliases")?.let { a -> List(a.length()) { a.getString(it) } } ?: emptyList())
            names.any { it.lowercase().let { n -> n == q || n.contains(q) || q.contains(n) } }
        }?.optString("phone")?.ifBlank { null }
    }

    /** Her last known position from any enabled provider (null without location permission). */
    private fun lastLocation(): android.location.Location? = runCatching {
        if (Maga.app.checkSelfPermission(android.Manifest.permission.ACCESS_COARSE_LOCATION) != android.content.pm.PackageManager.PERMISSION_GRANTED) return null
        val lm = Maga.app.getSystemService(android.location.LocationManager::class.java)
        @Suppress("MissingPermission")
        lm.getProviders(true).mapNotNull { lm.getLastKnownLocation(it) }.maxByOrNull { it.time }
    }.getOrNull()

    /** One fresh position (balanced power, at most 2 s) when the phone has no last known one. */
    private fun currentLocation(): android.location.Location? = runCatching {
        if (Maga.app.checkSelfPermission(android.Manifest.permission.ACCESS_COARSE_LOCATION) != android.content.pm.PackageManager.PERMISSION_GRANTED) return null
        val lm = Maga.app.getSystemService(android.location.LocationManager::class.java)
        val provider = if (Build.VERSION.SDK_INT >= 31 && lm.hasProvider(android.location.LocationManager.FUSED_PROVIDER)) android.location.LocationManager.FUSED_PROVIDER
                       else android.location.LocationManager.NETWORK_PROVIDER
        val latch = java.util.concurrent.CountDownLatch(1)
        var got: android.location.Location? = null
        val cancel = android.os.CancellationSignal()
        val exec = java.util.concurrent.Executors.newSingleThreadExecutor()
        @Suppress("MissingPermission")
        if (Build.VERSION.SDK_INT >= 31) lm.getCurrentLocation(provider, android.location.LocationRequest.Builder(0)
                .setQuality(android.location.LocationRequest.QUALITY_BALANCED_POWER_ACCURACY).setDurationMillis(2000).build(), cancel, exec) { got = it; latch.countDown() }
        else lm.getCurrentLocation(provider, cancel, exec) { got = it; latch.countDown() }
        if (!latch.await(2000, java.util.concurrent.TimeUnit.MILLISECONDS)) cancel.cancel()
        exec.shutdown()
        got
    }.getOrNull()

    /**
     * On-device Geocoder, off the main thread, 5 s for everything. Tries, in order, until one matches:
     * the query near her (±0.5°); for a bare name with no comma, "<query>, <her locality>" and "<query>, <her state>"
     * from reverse-geocoding where she is; then the query anywhere. Returns the address and the query that matched.
     */
    /** The first address Geocoder offered, even if it didn't match well (sent back as `candidate`). */
    @Volatile private var candidate: String? = null

    private fun geocode(q: String, accept: Boolean = false): Pair<android.location.Address, String>? {
        candidate = null
        val deadline = System.currentTimeMillis() + 5000
        fun left() = (deadline - System.currentTimeMillis()).coerceAtLeast(0)
        val g = android.location.Geocoder(Maga.app, java.util.Locale("en", "IN"))
        fun await(timeoutMs: Long, start: (android.location.Geocoder.GeocodeListener) -> Unit): List<android.location.Address>? {
            if (timeoutMs <= 0 || Build.VERSION.SDK_INT < 33) return null
            val latch = java.util.concurrent.CountDownLatch(1)
            var res: List<android.location.Address>? = null
            start(object : android.location.Geocoder.GeocodeListener {
                override fun onGeocode(a: MutableList<android.location.Address>) { res = a; latch.countDown() }
                override fun onError(e: String?) { latch.countDown() }
            })
            latch.await(timeoutMs, java.util.concurrent.TimeUnit.MILLISECONDS)
            return res
        }
        @Suppress("DEPRECATION")
        fun byName(query: String, box: DoubleArray?): android.location.Address? = runCatching {
            if (Build.VERSION.SDK_INT >= 33) await(left()) { l -> if (box != null) g.getFromLocationName(query, 5, box[0], box[1], box[2], box[3], l) else g.getFromLocationName(query, 5, l) }
            else if (box != null) g.getFromLocationName(query, 5, box[0], box[1], box[2], box[3]) else g.getFromLocationName(query, 5)
        }.getOrNull()?.let { list ->
            if (candidate == null) candidate = list.firstOrNull()?.getAddressLine(0)
            // accept: she already said yes to this place (the candidate), so take Geocoder's answer as is
            if (accept) list.firstOrNull()
            else list.firstOrNull { goodMatch(q, it.featureName.orEmpty() + " " + (0..it.maxAddressLineIndex).joinToString(" ") { i -> it.getAddressLine(i) }) }
        }
        @Suppress("DEPRECATION")
        fun reverse(lat: Double, lng: Double): android.location.Address? = runCatching {
            if (Build.VERSION.SDK_INT >= 33) await(minOf(left(), 1500)) { l -> g.getFromLocation(lat, lng, 1, l) } else g.getFromLocation(lat, lng, 1)
        }.getOrNull()?.firstOrNull()

        val loc = lastLocation() ?: currentLocation()
        val box = loc?.let { doubleArrayOf(it.latitude - 0.5, it.longitude - 0.5, it.latitude + 0.5, it.longitude + 0.5) }
        if (box != null) byName(q, box)?.let { return it to q }
        if (!q.contains(',') && loc != null && left() > 0) {   // 'Phoenix Mall' alone: add her city, then her state
            val here = reverse(loc.latitude, loc.longitude)
            listOfNotNull(here?.locality ?: here?.subAdminArea, here?.adminArea).distinct().forEach { place ->
                val withPlace = "$q, $place"
                if (left() > 0) byName(withPlace, box)?.let { return it to withPlace }
                if (left() > 0) byName(withPlace, null)?.let { return it to withPlace }
            }
        }
        return if (left() > 0) byName(q, null)?.let { it to q } else null
    }

    private fun lookup(name: String): String? {
        if (name.isBlank()) return null
        val uri = Uri.withAppendedPath(ContactsContract.CommonDataKinds.Phone.CONTENT_FILTER_URI, Uri.encode(name))
        return runCatching {
            Maga.app.contentResolver.query(uri, arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER), null, null, null)
                ?.use { if (it.moveToFirst()) it.getString(0) else null }
        }.getOrNull()
    }

    /** Launchable apps as label -> package, for open_app by name and the family allow-list. */
    fun apps(): Map<String, String> {
        val pm = Maga.app.packageManager
        return pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .associate { it.loadLabel(pm).toString() to it.activityInfo.packageName }
            .filterValues { it != Maga.app.packageName }.toSortedMap()
    }

    private fun findApp(name: String): String? =
        if (name.isBlank()) null else apps().entries.firstOrNull { it.key.contains(name, ignoreCase = true) }?.value
}
