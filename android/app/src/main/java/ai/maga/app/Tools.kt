package ai.maga.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.ContactsContract
import android.telecom.TelecomManager
import android.util.Log
import org.json.JSONObject

/** Device tools from the contracts.md table. Each replies with exactly one frame for its id. */
object Tools {
    private const val YT = "com.google.android.youtube"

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
                val number = args.optString("number").ifBlank { lookup(args.optString("name")) }
                    ?: return fail("no number for ${args.optString("name")}")
                runCatching {
                    Maga.app.getSystemService(TelecomManager::class.java).placeCall(Uri.fromParts("tel", number, null),
                        Bundle().apply { putBoolean(TelecomManager.EXTRA_START_CALL_WITH_SPEAKERPHONE, true) })
                }.onSuccess { ok(JSONObject().put("number", number)) }
                    .onFailure { if (Maga.launch(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")))) ok(JSONObject().put("dialer", true)) else fail("${it.message}") }
            }
            "play_youtube" -> {
                val q = args.optString("query")
                val vid = args.optString("video_id").ifBlank { bhajans.entries.firstOrNull { q.lowercase().contains(it.key) }?.value }
                    ?: bhajans.values.first().takeIf { q.isBlank() }
                val i = if (vid != null) Intent(Intent.ACTION_VIEW, Uri.parse("vnd.youtube:$vid"))
                        else Intent(Intent.ACTION_SEARCH).putExtra("query", q)
                if (Maga.launch(i.setPackage(YT))) ok(JSONObject().put("video_id", vid ?: "").put("search", vid == null)) else fail("youtube missing")
            }
            "open_photos" -> {
                Maga.screen.value = Screen.Photos(args.optString("person").ifBlank { args.optString("album") }.ifBlank { null })
                Maga.bringToFront(); ok(JSONObject())
            }
            "open_camera_and_capture" -> {
                Maga.screen.value = Screen.Camera(id, args.optString("purpose")) // the camera screen replies with `image`
                Maga.bringToFront()
            }
            "open_app" -> {
                val pkg = args.optString("package").ifBlank { findApp(args.optString("name")) } ?: return fail("app not found")
                val i = Maga.app.packageManager.getLaunchIntentForPackage(pkg) ?: return fail("not installed: $pkg")
                if (Maga.launch(i)) ok(JSONObject().put("package", pkg)) else fail("launch failed")
            }
            "confirm" -> Maga.showAsk(id, args.optString("question"))
            "read_screen" -> a11y?.sendScreen(id) ?: fail("accessibility off")
            "ui_action" -> a11y?.let {
                val r = it.act(args.optString("action"), args.optInt("node_id", -1), args.optString("text"), args.optString("direction", "down"))
                if (r == null) ok(JSONObject()) else fail(r)
            } ?: fail("accessibility off")
            "highlight" -> a11y?.let {
                if (it.highlight(args.optInt("node_id", -1), args.optInt("x", -1), args.optInt("y", -1), args.optString("hint"))) ok(JSONObject()) else fail("no such node")
            } ?: fail("accessibility off")
            else -> fail("unknown tool $name")
        }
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
