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

private const val PIN = "1234" // ponytail: fixed demo PIN; per-family PIN in settings when it ships

@Composable
fun PinDialog(onDismiss: () -> Unit, onOk: () -> Unit) {
    var v by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onDismiss,
        title = { Text("Family only") },
        text = {
            OutlinedTextField(v, { v = it; if (it == PIN) onOk() }, label = { Text("PIN") }, singleLine = true,
                visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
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
    var people by remember { mutableStateOf(listOf<JSONObject>()) }
    var routines by remember { mutableStateOf(listOf<JSONObject>()) }
    var settings by remember { mutableStateOf(JSONObject()) }
    var consent by remember { mutableStateOf(listOf<JSONObject>()) }
    var alerts by remember { mutableStateOf(listOf<JSONObject>()) }
    val apps = remember { Tools.apps() }

    fun go(block: suspend () -> Unit) = scope.launch { runCatching { block() }.onSuccess { err = "" }.onFailure { err = "Server: ${it.message}" } }
    fun patchSettings(o: JSONObject) = go { settings = JSONObject(Api.call("PATCH", "${Api.u}/settings", o)) }

    LaunchedEffect(tick) {
        go {
            people = Api.list("${Api.u}/people")
            routines = Api.list("${Api.u}/routines")
            settings = JSONObject(Api.call("GET", "${Api.u}/settings"))
            consent = Api.list("${Api.tenant}/consent?who=ravi")
        }
    }
    LaunchedEffect(Unit) { while (true) { go { alerts = Api.list("${Api.tenant}/alerts?since=0&user=${Maga.USER}").reversed() }; delay(4000) } }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Family", fontSize = 32.sp, fontWeight = FontWeight.Black, color = Ink, modifier = Modifier.weight(1f))
            BigButton("Done", Color(0xFF5D5348)) { Maga.screen.value = Screen.Home }
        }
        if (err.isNotBlank()) Text(err, color = Color(0xFFC62828))

        Section("Alerts") {
            if (alerts.isEmpty()) Text("No alerts yet.", color = Muted)
            alerts.take(20).forEach { a ->
                val sev = a.optString("severity")
                val c = when (sev) { "critical" -> Color(0xFFC62828); "attention" -> Color(0xFFEF6C00); else -> Color(0xFF1565C0) }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${sev.uppercase()} · ${SimpleDateFormat("HH:mm", Locale.US).format(Date((a.optDouble("ts") * 1000).toLong()))}", color = c, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        Text(a.optString("text"), color = Ink)
                    }
                    if (a.optInt("acked") == 0) TextButton({ go { Api.call("PATCH", "${Api.tenant}/alerts/${a.optInt("id")}", JSONObject().put("acked", true)); alerts = Api.list("${Api.tenant}/alerts?since=0&user=${Maga.USER}").reversed() } }) { Text("Seen") }
                }
            }
        }

        Section("Mode") {
            val mode = settings.optString("mode", Maga.mode)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("instruct" to "Instruct: she taps, Maga points", "auto" to "Auto: Maga does it").forEach { (m, l) ->
                    FilterChip(mode == m, { Maga.mode = m; patchSettings(JSONObject().put("mode", m)) }, { Text(l) })
                }
            }
        }

        Section("People") {
            people.forEach { p ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${p.optString("name")} · ${p.optString("relation")} · ${p.optString("phone")}", Modifier.weight(1f), color = Ink)
                    TextButton({ go { Api.call("DELETE", "${Api.u}/people/${p.optInt("id")}"); tick++ } }) { Text("Remove") }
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
                    Api.call("POST", "${Api.u}/people", JSONObject().put("name", name).put("relation", rel).put("phone", phone))
                    name = ""; rel = ""; phone = ""; tick++ } }) { Text("Add") }
            }
        }

        Section("Routines and medicines") {
            routines.forEach { r ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${r.optString("title")} · ${r.optString("kind")} · ${r.optString("schedule")}", Modifier.weight(1f), color = Ink)
                    TextButton({ go { Api.call("DELETE", "${Api.u}/routines/${r.optInt("id")}"); tick++ } }) { Text("Remove") }
                }
            }
            var title by remember { mutableStateOf("") }; var sched by remember { mutableStateOf("") }; var med by remember { mutableStateOf(true) }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Field(title, "What", Modifier.weight(1f)) { title = it }
                Field(sched, "When", Modifier.weight(1f)) { sched = it }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                FilterChip(med, { med = true }, { Text("Medicine") }); FilterChip(!med, { med = false }, { Text("Habit") })
                TextButton({ if (title.isNotBlank()) go {
                    Api.call("POST", "${Api.u}/routines", JSONObject().put("title", title).put("schedule", sched).put("kind", if (med) "medicine" else "habit"))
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

        Section("Voice consent (Ravi)") {
            val active = consent.lastOrNull { it.optString("what") == "voice" && it.isNull("revoked_at") }
            Text(if (active != null) "Ravi agreed that Maga may speak in a voice made from his recordings. Maga always says it is Maga."
                 else "No voice consent. Maga uses its standard voice.", color = Ink)
            if (active == null) TextButton({ go { Api.call("POST", "${Api.tenant}/consent", JSONObject().put("who", "ravi").put("what", "voice")); tick++ } }) { Text("I consent") }
            else TextButton({ go { Api.call("PATCH", "${Api.tenant}/consent/${active.optInt("id")}", JSONObject().put("revoked", true)); tick++ } }) { Text("Revoke consent") }
        }

        Section("Phone setup") {
            var host by remember { mutableStateOf(Maga.host) }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Field(host, "Server host:port", Modifier.weight(1f)) { host = it.trim() }
                TextButton({ Maga.host = host; tick++ }) { Text("Save") }
            }
            Text("Screen helper (accessibility): ${if (MagaA11yService.instance != null) "on" else "off"}", color = Ink)
            TextButton({ ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }) { Text("Open accessibility settings") }
            TextButton({ ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }) { Text("Open notification access") }
        }
    }
}
