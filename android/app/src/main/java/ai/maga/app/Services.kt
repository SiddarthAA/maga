package ai.maga.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.ComponentName
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import android.provider.Telephony
import android.content.pm.ServiceInfo
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

/** Keeps the mic alive while she's in another app (a microphone FGS must start from the UI). */
class VoiceService : Service() {
    override fun onBind(i: Intent?) = null

    override fun onStartCommand(i: Intent?, flags: Int, id: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("voice", "Maga is listening", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(this, "voice").setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Maga").setContentText("मैं यहीं हूँ, बात करने के लिए टैप करें").setContentIntent(open).setOngoing(true).build()
        // a mic service may only start while she's using the app; a system restart from the background must not crash
        val ok = runCatching { startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) }.isSuccess
        if (!ok) { stopSelf(); return START_NOT_STICKY }
        Maga.init(this)
        Maga.mic.start()
        return START_STICKY
    }

    override fun onDestroy() { Maga.mic.stop(); super.onDestroy() }
}

/** Guardian: every incoming notification goes to the server as a `notification` frame. */
class GuardianListener : NotificationListenerService() {
    private val seen = LinkedHashMap<String, Long>()

    override fun onListenerConnected() { Maga.init(this); MediaWatch.start(this) }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val n = sbn.notification
        if (sbn.packageName == packageName || sbn.isOngoing || n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return
        val e = n.extras
        val title = e.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: ""
        val text = (e.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: e.getCharSequence(Notification.EXTRA_TEXT)
            ?: e.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)?.joinToString("\n"))?.toString() ?: ""
        if (title.isBlank() && text.isBlank()) return
        if (ownAlert(sbn.packageName, title, text)) return   // our own family alert echoed back by Telegram
        // SMS: SmsReceiver already sent the full text and sender (Android 15 may also redact it here)
        if (sbn.packageName == "com.google.android.apps.messaging" &&
            checkSelfPermission(android.Manifest.permission.RECEIVE_SMS) == android.content.pm.PackageManager.PERMISSION_GRANTED) return
        // apps re-post the same notification on every update; send each message once
        val key = "${sbn.packageName}|$title|$text"
        if (seen.put(key, sbn.postTime) != null) return
        if (seen.size > 200) seen.remove(seen.keys.first())
        val label = runCatching { packageManager.getApplicationLabel(packageManager.getApplicationInfo(sbn.packageName, 0)).toString() }.getOrDefault("")
        Maga.send(Maga.frame("notification").put("app", sbn.packageName).put("app_label", label)
            .put("title", title).put("text", text).put("ts", sbn.postTime / 1000.0))
    }
}

/** Maga's family alerts arrive on the family's phone through Telegram; never treat them as incoming messages. */
fun ownAlert(pkg: String, title: String, text: String): Boolean =
    pkg.startsWith("org.telegram") && (title.trim() in setOf("Maga", "MagaNotifyBot") || text.contains("Maga alert", ignoreCase = true))

/** Guardian for SMS: full text and the raw sender ID (VM-HDFCBK vs a 10-digit number), which notifications hide on 15+. */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(i) ?: return
        if (parts.isEmpty()) return
        Maga.init(ctx)
        Maga.send(Maga.frame("notification").put("app", "sms").put("app_label", "SMS")
            .put("title", parts[0].displayOriginatingAddress ?: "").put("text", parts.joinToString("") { it.displayMessageBody ?: "" })
            .put("ts", parts[0].timestampMillis / 1000.0))
    }
}

/**
 * Media sessions on the phone (contracts.md `media`): YouTube playing/paused and its title, sent on change.
 * getActiveSessions needs the notification-listener grant, so GuardianListener starts this.
 */
object MediaWatch {
    const val YT = "com.google.android.youtube"
    private val main = Handler(Looper.getMainLooper())
    private var comp: ComponentName? = null
    private var watched = listOf<MediaController>()
    private var last = ""
    private val cb = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) = changed()
        override fun onMetadataChanged(metadata: MediaMetadata?) = changed()
        override fun onSessionDestroyed() = changed()
    }
    private val report = Runnable {
        val c = top()
        val key = "${c?.packageName}|${state(c)}|${title(c)}"
        if (key == last) return@Runnable
        last = key
        Maga.send(Maga.frame("media").put("app", c?.packageName ?: "").put("state", state(c)).apply { title(c)?.let { put("title", it) } })
    }

    fun start(ctx: Context) {
        if (comp != null) return
        val m = ctx.getSystemService(MediaSessionManager::class.java)
        val cn = ComponentName(ctx, GuardianListener::class.java)
        runCatching {
            m.addOnActiveSessionsChangedListener({ attach(it ?: emptyList()) }, cn, main)
            attach(m.getActiveSessions(cn)); comp = cn
        }.onFailure { android.util.Log.w("Maga", "media sessions unavailable", it) }
    }

    private fun attach(list: List<MediaController>) {
        watched.forEach { it.unregisterCallback(cb) }
        watched = list
        list.forEach { it.registerCallback(cb, main) }
        changed()
    }

    private fun changed() { main.removeCallbacks(report); main.postDelayed(report, 300) }

    /** The session Maga means: whatever is playing, else YouTube, else the most recent. */
    fun top(): MediaController? = watched.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING }
        ?: watched.firstOrNull { it.packageName == YT } ?: watched.firstOrNull()

    fun state(c: MediaController?): String = when (c?.playbackState?.state) {
        PlaybackState.STATE_PLAYING, PlaybackState.STATE_BUFFERING -> "playing"
        PlaybackState.STATE_PAUSED -> "paused"
        else -> "stopped"
    }

    fun title(c: MediaController?): String? = c?.metadata?.getString(MediaMetadata.METADATA_KEY_TITLE)
}
