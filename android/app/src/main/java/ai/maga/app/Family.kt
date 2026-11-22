package ai.maga.app

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** REST client for the backend's /v1/tenants/maga/... routes. */
object Api {
    private val http = OkHttpClient()
    private val JSON = "application/json".toMediaType()
    val base get() = "http://${Maga.host}"
    private val t get() = "/v1/tenants/${Maga.TENANT}"
    val u get() = "$t/users/${Maga.USER}"

    suspend fun call(method: String, path: String, body: JSONObject? = null): String = withContext(Dispatchers.IO) {
        val req = Request.Builder().url(base + path).method(method, body?.toString()?.toRequestBody(JSON)).build()
        http.newCall(req).execute().use { r -> if (!r.isSuccessful) error("HTTP ${r.code}"); r.body!!.string() }
    }
    suspend fun list(path: String): List<JSONObject> = JSONArray(call("GET", path)).let { a -> List(a.length()) { a.getJSONObject(it) } }
    suspend fun bytes(path: String): ByteArray = withContext(Dispatchers.IO) {
        http.newCall(Request.Builder().url(base + path).build()).execute().use { it.body!!.bytes() }
    }
    val tenant get() = t
}

private fun hhmm(epochS: Double) = SimpleDateFormat("HH:mm", Locale.US).format(Date((epochS * 1000).toLong()))

private const val PIN = "1234" // ponytail: fixed demo PIN; per-family PIN in settings when it ships

@Composable
fun PinDialog(onDismiss: () -> Unit, onOk: () -> Unit) {
    var v by remember { mutableStateOf("") }
    var wrong by remember { mutableStateOf(false) }
    val shake = remember { androidx.compose.animation.core.Animatable(0f) }
    LaunchedEffect(wrong) {   // a short side-to-side shake, so a wrong PIN is felt, not just read
        if (wrong) for (x in listOf(18f, -18f, 12f, -12f, 6f, 0f)) shake.animateTo(x, androidx.compose.animation.core.tween(45))
    }
    AlertDialog(onDismissRequest = onDismiss,
        title = { Text("Family only") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(v, { new ->
                    v = new.filter(Char::isDigit).take(PIN.length); wrong = false
                    if (v.length == PIN.length) { if (v == PIN) onOk() else { wrong = true; v = "" } }
                }, label = { Text("PIN") }, singleLine = true, isError = wrong,
                    modifier = Modifier.offset { androidx.compose.ui.unit.IntOffset(shake.value.toInt(), 0) },
                    visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
                // kind and plain; no lockout, just try again
                if (wrong) Text("That PIN isn't right. Please try again.", color = Sindoor, fontSize = 16.sp)
            }
        },
        confirmButton = { TextButton(onDismiss) { Text("Cancel") } })
}

@Composable
private fun Section(title: String, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(16.dp)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(title, fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Ink)
        content()
    }
}

@Composable
private fun Field(v: String, label: String, modifier: Modifier = Modifier, number: Boolean = false, set: (String) -> Unit) =
    OutlinedTextField(v, set, modifier, label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = if (number) KeyboardType.Number else KeyboardType.Text))

@Composable
fun FamilyScreen() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var err by remember { mutableStateOf("") }
    var tick by remember { mutableIntStateOf(0) }          // bump to reload
    var who by remember { mutableStateOf(Maga.USER) }      // the parent being looked at (household: Amma, Appa)
    var elders by remember { mutableStateOf(listOf(JSONObject().put("id", Maga.USER))) }
    var guardian by remember { mutableStateOf("ravi") }      // whose voice the consent is about
    var people by remember { mutableStateOf(listOf<JSONObject>()) }
    var routines by remember { mutableStateOf(listOf<JSONObject>()) }
    var profile by remember { mutableStateOf(mapOf<String, List<JSONObject>>()) }   // section -> rows' data
    var doses by remember { mutableStateOf<List<JSONObject>?>(null) }
    var settings by remember { mutableStateOf(JSONObject()) }
    var consent by remember { mutableStateOf(listOf<JSONObject>()) }
    var alerts by remember { mutableStateOf(listOf<JSONObject>()) }
    val apps = remember { Tools.apps() }
    val u = "${Api.tenant}/users/$who"

    fun go(block: suspend () -> Unit) = scope.launch { runCatching { block() }.onSuccess { err = "" }.onFailure { err = "Server: ${it.message}" } }
    fun patchSettings(o: JSONObject) = go { settings = JSONObject(Api.call("PATCH", "$u/settings", o)) }
    fun name(e: JSONObject) = e.optString("name").ifBlank { e.optString("id").replaceFirstChar { it.uppercase() } }

    LaunchedEffect(Unit) {
        go {
            val users = Api.list("${Api.tenant}/users")
            elders = users.filter { it.optString("role") == "elder" }.ifEmpty { elders }
            users.firstOrNull { it.optString("role") == "guardian" }?.let { guardian = it.optString("id") }
            tick++
        }
    }
    LaunchedEffect(tick, who) {
        go {
            profile = listOf("medications", "conditions", "doctors", "preferences", "relations").associateWith { sec ->
                runCatching { Api.list("$u/profile/$sec").map { it.optJSONObject("data") ?: JSONObject() } }.getOrDefault(emptyList())
            }
            people = Api.list("$u/people")
            routines = Api.list("$u/routines")
            settings = JSONObject(Api.call("GET", "$u/settings"))
            consent = Api.list("${Api.tenant}/consent?who=$guardian")
        }
        val midnight = java.util.Calendar.getInstance().apply { set(11, 0); set(12, 0); set(13, 0) }.timeInMillis / 1000
        doses = runCatching { Api.list("$u/doses?since=$midnight") }.getOrNull()   // null = route not there yet
    }
    LaunchedEffect(who) { while (true) { go { alerts = Api.list("${Api.tenant}/alerts?since=0&user=$who").reversed() }; delay(4000) } }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Family", fontSize = 32.sp, fontWeight = FontWeight.Black, color = Ink, modifier = Modifier.weight(1f))
            BigButton("Done", Color(0xFF5D5348)) { Maga.screen.value = Screen.Home }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            elders.forEach { e -> FilterChip(who == e.optString("id"), { who = e.optString("id") }, { Text(name(e), fontSize = 18.sp) }) }
        }
        if (err.isNotBlank()) Text(err, color = Color(0xFFC62828))

        Section("Medicines today") {
            val meds = profile["medications"].orEmpty()
            if (meds.isEmpty()) Text("No medicines set up.", color = Muted)
            meds.forEach { m ->
                val name = m.optString("name")
                val times = m.optJSONArray("times")?.let { a -> List(a.length()) { a.getString(it) } }.orEmpty()
                val log = doses.orEmpty().filter { d -> d.optString("medication").let { it.isNotBlank() && (it.contains(name, true) || name.contains(it, true)) } }
                Column {
                    Text("$name ${m.optString("dose")} · ${times.joinToString(", ")} · ${m.optString("food")}".trim(), color = Ink, fontWeight = FontWeight.Bold)
                    Text(listOf(m.optString("purpose"), m.optString("prescribed_by").takeIf { it.isNotBlank() }?.let { "by $it" } ?: "")
                        .filter { it.isNotBlank() }.joinToString(", "), color = Muted, fontSize = 14.sp)
                    log.forEach { d ->
                        val taken = d.optString("status") == "taken"
                        Text((if (taken) "Taken at " else "Missed, due ") + hhmm(d.optDouble("ts")),
                            color = if (taken) Color(0xFF2E7D32) else Color(0xFFC62828), fontWeight = FontWeight.SemiBold)
                    }
                    if (doses != null && log.isEmpty()) Text("Nothing logged yet today.", color = Muted, fontSize = 14.sp)
                }
            }
            if (doses == null) Text("Dose log not available yet.", color = Muted, fontSize = 14.sp)
        }

        Section("Health and habits") {
            fun line(d: JSONObject) = d.optString("text").ifBlank {
                listOf("name", "specialty", "phone", "clinic", "since", "notes").map { d.optString(it) }.filter { it.isNotBlank() }.joinToString(" · ")
            }
            listOf("conditions" to "Conditions", "doctors" to "Doctors", "preferences" to "Likes and habits").forEach { (k, title) ->
                Text(title, color = Muted, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                val rows = profile[k].orEmpty()
                if (rows.isEmpty()) Text("None noted.", color = Muted, fontSize = 14.sp)
                rows.forEach { Text(line(it), color = Ink) }
            }
            profile["relations"].orEmpty().takeIf { it.isNotEmpty() }?.let { rel ->
                Text("Family", color = Muted, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                rel.forEach { Text("${it.optString("src")} ${it.optString("rel")} ${it.optString("dst")}", color = Ink) }
            }
        }

        Section("Ask the Health expert") {
            var q by remember { mutableStateOf("") }
            var answer by remember(who) { mutableStateOf<JSONObject?>(null) }
            var busy by remember { mutableStateOf(false) }
            Text("About ${name(elders.firstOrNull { it.optString("id") == who } ?: JSONObject().put("id", who))}'s medicines. It informs, never prescribes.", color = Muted, fontSize = 14.sp)
            val med = profile["medications"]?.firstOrNull()?.optString("name")?.ifBlank { null } ?: "this medicine"
            Field(q, "e.g. Can $med be taken with tea?", Modifier.fillMaxWidth()) { q = it }
            TextButton({ if (q.isNotBlank() && !busy) { busy = true; scope.launch {
                answer = runCatching { JSONObject(Api.call("POST", "/v1/experts/health/ask",
                    JSONObject().put("question", q).put("tenant", Maga.TENANT).put("user", who).put("asker", guardian))) }
                    .getOrElse { JSONObject().put("answer", "The health expert isn't available yet (${it.message}).") }
                busy = false } } }) { Text(if (busy) "Asking…" else "Ask") }
            answer?.let { a ->
                a.optString("risk").takeIf { it.isNotBlank() }?.let { risk ->
                    val c = when (risk) { "emergency" -> Color(0xFFC62828); "caution" -> Color(0xFFEF6C00); else -> Color(0xFF2E7D32) }
                    Text(risk.replaceFirstChar { it.uppercase() }, color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Bold,
                        modifier = Modifier.background(c, RoundedCornerShape(50)).padding(horizontal = 12.dp, vertical = 4.dp))
                }
                Text(a.optString("answer"), color = Ink)
                val cites = a.optJSONArray("citations") ?: a.optJSONArray("sources")
                if (cites != null) for (i in 0 until cites.length()) {
                    val c = cites.opt(i)
                    val url = (c as? JSONObject)?.optString("url") ?: c.toString()
                    val title = (c as? JSONObject)?.optString("title")?.ifBlank { null } ?: url
                    val n = (c as? JSONObject)?.optInt("n", i + 1) ?: (i + 1)
                    TextButton({ runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url))) } }) { Text("[$n] $title", fontSize = 14.sp) }
                }
            }
        }

        Section("Alerts") {
            var all by remember { mutableStateOf(false) }
            if (alerts.isEmpty()) Text("No alerts yet.", color = Muted)
            alerts.take(if (all) 50 else 5).forEach { a ->
                val sev = a.optString("severity")
                val c = when (sev) { "critical" -> Color(0xFFC62828); "attention" -> Color(0xFFEF6C00); else -> Color(0xFF1565C0) }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${sev.uppercase()} · ${hhmm(a.optDouble("ts"))}", color = c, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        Text(a.optString("text"), color = Ink)
                    }
                    if (a.optInt("acked") == 0) TextButton({ go { Api.call("PATCH", "${Api.tenant}/alerts/${a.optInt("id")}", JSONObject().put("acked", true)); alerts = Api.list("${Api.tenant}/alerts?since=0&user=$who").reversed() } }) { Text("Seen") }
                }
            }
            if (alerts.size > 5) TextButton({ all = !all }) { Text(if (all) "Show fewer" else "Show all ${alerts.size}") }
        }

        Section("Mode") {
            val mode = settings.optString("mode", Maga.mode)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("instruct" to "Instruct: she taps, Maga points", "auto" to "Auto: Maga does it").forEach { (m, l) ->
                    FilterChip(mode == m, { if (who == Maga.USER) Maga.mode = m; patchSettings(JSONObject().put("mode", m)) }, { Text(l) })
                }
            }
        }

        Section("People") {
            people.forEach { p ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${p.optString("name")} · ${p.optString("relation")} · ${p.optString("phone")}", Modifier.weight(1f), color = Ink)
                    TextButton({ go { Api.call("DELETE", "$u/people/${p.optInt("id")}"); tick++ } }) { Text("Remove") }
                }
            }
            var name by remember { mutableStateOf("") }; var rel by remember { mutableStateOf("") }; var phone by remember { mutableStateOf("") }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Field(name, "Name", Modifier.weight(1f)) { name = it }
                Field(rel, "Relation", Modifier.weight(1f)) { rel = it }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Field(phone, "Phone", Modifier.weight(1f), number = true) { phone = it }
                TextButton({ if (name.isNotBlank()) go {
                    Api.call("POST", "$u/people", JSONObject().put("name", name).put("relation", rel).put("phone", phone))
                    name = ""; rel = ""; phone = ""; tick++ } }) { Text("Add") }
            }
        }

        Section("Routines") {
            routines.forEach { r ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${r.optString("title")} · ${r.optString("kind")} · ${r.optString("schedule")}", Modifier.weight(1f), color = Ink)
                    TextButton({ go { Api.call("DELETE", "$u/routines/${r.optInt("id")}"); tick++ } }) { Text("Remove") }
                }
            }
            var title by remember { mutableStateOf("") }; var sched by remember { mutableStateOf("") }; var kind by remember { mutableStateOf("habit") }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Field(title, "What", Modifier.weight(1f)) { title = it }
                Field(sched, "When", Modifier.weight(1f)) { sched = it }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                listOf("habit" to "Habit", "event" to "Event", "medicine" to "Medicine").forEach { (k, l) -> FilterChip(kind == k, { kind = k }, { Text(l) }) }
                TextButton({ if (title.isNotBlank()) go {
                    Api.call("POST", "$u/routines", JSONObject().put("title", title).put("schedule", sched).put("kind", kind))
                    title = ""; sched = ""; tick++ } }) { Text("Add") }
            }
        }

        Section("Apps Maga may use in auto mode") {
            val allowed = settings.optJSONArray("allowed_apps")?.let { a -> List(a.length()) { a.getString(it) } }?.toSet()
            apps.forEach { (label, pkg) ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(allowed?.contains(pkg) ?: true, { on ->
                        val now = (allowed ?: apps.values.toSet()).let { if (on) it + pkg else it - pkg }
                        patchSettings(JSONObject().put("allowed_apps", JSONArray(now.toList())))
                    })
                    Text(label, color = Ink)
                }
            }
        }

        Section("Spending limit") {
            var limit by remember(settings) { mutableStateOf(settings.opt("spend_limit")?.toString() ?: "") }
            Text("Maga never pays by itself. She always confirms, and anything over this limit also alerts you.", color = Muted, fontSize = 14.sp)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Field(limit, "₹ per day", Modifier.weight(1f), number = true) { limit = it.filter(Char::isDigit) }
                TextButton({ patchSettings(JSONObject().put("spend_limit", limit.toIntOrNull() ?: 0)) }) { Text("Save") }
            }
        }

        Section("Voice consent (${guardian.replaceFirstChar { it.uppercase() }})") {
            val active = consent.lastOrNull { it.optString("what") == "voice" && it.isNull("revoked_at") }
            Text(if (active != null) "${guardian.replaceFirstChar { it.uppercase() }} agreed that Maga may speak in a voice made from his recordings. Maga always says it is Maga."
                 else "No voice consent. Maga uses its standard voice.", color = Ink)
            if (active == null) TextButton({ go { Api.call("POST", "${Api.tenant}/consent", JSONObject().put("who", guardian).put("what", "voice")); tick++ } }) { Text("I consent") }
            else TextButton({ go { Api.call("PATCH", "${Api.tenant}/consent/${active.optInt("id")}", JSONObject().put("revoked", true)); tick++ } }) { Text("Revoke consent") }
        }

        Section("Phone setup") {
            var host by remember { mutableStateOf(Maga.host) }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Field(host, "Server host:port", Modifier.weight(1f)) { host = it.trim() }
                TextButton({ Maga.host = host; tick++ }) { Text("Save") }
            }
            Text("Screen helper (accessibility): ${if (a11yOn(ctx)) "on" else "off"}", color = Ink)
            TextButton({ ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }) { Text("Open accessibility settings") }
            TextButton({ ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }) { Text("Open notification access") }
        }
    }
}
