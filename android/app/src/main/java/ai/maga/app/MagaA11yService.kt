package ai.maga.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.RectF
import android.os.Build
import android.os.Bundle
import android.util.Base64
import android.os.SystemClock
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.WindowManager.LayoutParams as LP
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * One service, four jobs (DECISIONS #19): read the screen, act on it, point at things
 * (the Clicky layer, drawn in a TYPE_ACCESSIBILITY_OVERLAY window), and launch apps from the background.
 */
class MagaA11yService : AccessibilityService() {
    companion object { @Volatile var instance: MagaA11yService? = null }

    private lateinit var wm: WindowManager
    private lateinit var pointer: PointerView
    private var orb: OrbView? = null
    private var askView: View? = null
    private var nodes: List<AccessibilityNodeInfo> = emptyList()
    private var pointed: AccessibilityNodeInfo? = null
    private var pointedId = -1
    private var pointedRect = Rect()
    private var pointedAt = 0L
    private var pendingCall: String? = null

    override fun onServiceConnected() {
        instance = this
        Maga.init(this)
        wm = getSystemService(WindowManager::class.java)
        pointer = PointerView(this)
        wm.addView(pointer, LP(LP.MATCH_PARENT, LP.MATCH_PARENT, LP.TYPE_ACCESSIBILITY_OVERLAY,
            LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE or LP.FLAG_LAYOUT_IN_SCREEN or LP.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.START
            layoutInDisplayCutoutMode = LP.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        })
        syncOrb()
    }

    override fun onDestroy() { instance = null; super.onDestroy() }
    override fun onInterrupt() {}

    // ---- foreground: tell the server which app she's in (contracts.md `foreground`) ----
    private var lastFg = ""
    private val sendFg = Runnable {
        val pkg = rootInActiveWindow?.packageName?.toString() ?: return@Runnable
        if (pkg == lastFg || pkg == "com.android.systemui") return@Runnable
        lastFg = pkg
        val label = runCatching { packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString() }.getOrDefault(pkg)
        Maga.send(Maga.frame("foreground").put("app", pkg).put("label", label).put("ts", System.currentTimeMillis() / 1000.0))
    }

    override fun onAccessibilityEvent(e: AccessibilityEvent) {
        if (e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) { pointer.removeCallbacks(sendFg); pointer.postDelayed(sendFg, 500) }
        val target = pointed ?: return
        if (e.packageName == packageName || SystemClock.uptimeMillis() - pointedAt < 700) return
        when (e.eventType) {
            // she tapped (the right thing or not) or the screen moved on: drop the ring, the brain plans the next step
            AccessibilityEvent.TYPE_VIEW_CLICKED, AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> {
                val ev = when {
                    e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> "screen_changed"
                    e.source?.let { it == target || Rect().also(it::getBoundsInScreen) == pointedRect } == true -> "tapped"
                    else -> "tapped_other"
                }
                Maga.send(Maga.frame("ui_event").put("event", ev).put("node_id", pointedId).put("app", e.packageName?.toString() ?: ""))
                clearHighlight(ev)
            }
            // the page scrolled or re-laid out: follow the node, or let go if it's gone
            else -> if (target.refresh() && target.isVisibleToUser) {
                val r = Rect().also(target::getBoundsInScreen)
                if (r != pointedRect) { pointedRect = r; pointer.moveTo(RectF(r)) }
            } else {
                Maga.send(Maga.frame("ui_event").put("event", "target_gone").put("node_id", pointedId))
                clearHighlight("target_gone")
            }
        }
    }

    // ---- read_screen -----------------------------------------------------------------------

    fun sendScreen(id: String, attempt: Int = 0) {
        val (app, arr, win) = dump()
        // right after her tap the next activity may not have a window yet (only system windows): let it settle
        if (app.isBlank() && attempt < 4) { pointer.postDelayed({ sendScreen(id, attempt + 1) }, 300); return }
        val size = getSystemService(WindowManager::class.java).currentWindowMetrics.bounds
        val frame = Maga.frame("screen").put("id", id).put("app", app).put("w", size.width()).put("h", size.height()).put("nodes", arr)
        val labelled = (0 until arr.length()).count { arr.getJSONObject(it).let { n -> n.getBoolean("clickable") && n.getString("text").isNotBlank() } }
        if (win == null || Build.VERSION.SDK_INT < 34) return Maga.send(frame)
        // the window screenshot (excludes our overlay) tells us FLAG_SECURE (payments: she does it herself),
        // and a thin tree (WebView, Flutter, canvas) also gets the image itself
        takeScreenshotOfWindow(win, mainExecutor, object : TakeScreenshotCallback {
            override fun onSuccess(shot: ScreenshotResult) {
                if (labelled >= 5) { shot.hardwareBuffer.close(); return Maga.send(frame) }
                runCatching {
                    val hw = Bitmap.wrapHardwareBuffer(shot.hardwareBuffer, shot.colorSpace)!!
                    val b = hw.copy(Bitmap.Config.ARGB_8888, false); shot.hardwareBuffer.close()
                    val k = 1280f / max(b.width, b.height)
                    val sb = if (k < 1f) Bitmap.createScaledBitmap(b, (b.width * k).toInt(), (b.height * k).toInt(), true) else b
                    val jpg = ByteArrayOutputStream().also { sb.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
                    frame.put("jpeg_b64", Base64.encodeToString(jpg, Base64.NO_WRAP)).put("img_w", sb.width).put("img_h", sb.height)
                }
                Maga.send(frame)
            }
            override fun onFailure(code: Int) {
                if (code == ERROR_TAKE_SCREENSHOT_SECURE_WINDOW) frame.put("secure", true)
                Maga.send(frame)
            }
        })
    }

    /**
     * Merged node list (contracts.md): one entry per clickable, labelled with its children's text,
     * plus loose text/scrollables that sit outside any clickable. Our own windows are skipped.
     */
    private fun dump(): Triple<String, JSONArray, Int?> {
        val out = mutableListOf<AccessibilityNodeInfo>()
        val arr = JSONArray()
        val r = Rect()
        fun emit(n: AccessibilityNodeInfo, text: String, clickable: Boolean) {
            n.getBoundsInScreen(r)
            if (r.isEmpty) return
            arr.put(JSONObject().put("id", out.size).put("text", text.take(80)).put("desc", n.contentDescription?.toString()?.take(80) ?: "")
                .put("cls", n.className?.toString()?.substringAfterLast('.') ?: "")
                .put("bounds", JSONArray(listOf(r.left, r.top, r.right, r.bottom)))
                .put("clickable", clickable).apply {
                    if (n.isEditable) put("editable", true)
                    if (n.isScrollable) put("scroll", true)
                    if (n.isPassword) put("password", true)
                    n.viewIdResourceName?.let { put("rid", it.substringAfter('/')) }
                })
            out += n
        }
        fun walk(n: AccessibilityNodeInfo, inClickable: Boolean) {
            if (!n.isVisibleToUser) return
            val own = (n.text ?: n.contentDescription)?.toString()?.trim().orEmpty()
            val click = n.isClickable || n.isEditable
            if (click) emit(n, own.ifBlank { childText(n) }, true)
            else if (!inClickable && (own.isNotBlank() || n.isScrollable)) emit(n, own, false)
            for (i in 0 until n.childCount) n.getChild(i)?.let { walk(it, inClickable || click) }
        }
        val wins = windows.filter {
            (it.type == AccessibilityWindowInfo.TYPE_APPLICATION || it.type == AccessibilityWindowInfo.TYPE_SYSTEM) &&
                it.root?.packageName != packageName
        }
        wins.forEach { w -> w.root?.let { walk(it, false) } }
        nodes = out
        val app = wins.firstOrNull { it.type == AccessibilityWindowInfo.TYPE_APPLICATION }
        return Triple(app?.root?.packageName?.toString() ?: "", arr, app?.id)
    }

    private fun childText(n: AccessibilityNodeInfo, depth: Int = 0): String {
        if (depth > 4) return ""
        return (0 until n.childCount).mapNotNull { n.getChild(it) }.filter { it.isVisibleToUser }.joinToString(" ") { c ->
            (c.text ?: c.contentDescription)?.toString()?.trim()?.ifBlank { null } ?: childText(c, depth + 1)
        }.replace(Regex("\\s+"), " ").trim()
    }

    private fun node(id: Int): AccessibilityNodeInfo? {
        if (nodes.isEmpty()) dump()
        return nodes.getOrNull(id)?.takeIf { it.refresh() }
    }

    /** Snap screenshot pixels to the smallest clickable node containing them, else the nearest one. */
    private fun nodeAt(x: Int, y: Int): Int? {
        if (nodes.isEmpty()) dump()
        val boxes = nodes.indices.filter { nodes[it].isClickable || nodes[it].isEditable }.map { it to Rect().also(nodes[it]::getBoundsInScreen) }
        return boxes.filter { it.second.contains(x, y) }.minByOrNull { it.second.width() * it.second.height() }?.first
            ?: boxes.minByOrNull { (_, b) -> hypot(b.exactCenterX() - x, b.exactCenterY() - y) }?.first
    }

    // ---- ui_action -------------------------------------------------------------------------

    /** Returns null on success, else why it failed. */
    fun act(action: String, id: Int, text: String, direction: String): String? {
        clearHighlight()
        return when (action) {
            "back" -> if (performGlobalAction(GLOBAL_ACTION_BACK)) null else "back failed"
            "home" -> if (performGlobalAction(GLOBAL_ACTION_HOME)) null else "home failed"
            "tap" -> node(id)?.let { if (tap(it)) null else "tap failed" } ?: "no node $id"
            "type" -> {
                val n = node(id) ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return "no input"
                if (n.isPassword) return "refusing to type into a password field"
                val b = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }
                if (n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, b)) null else "type failed"
            }
            "scroll" -> {
                var n = node(id) ?: nodes.firstOrNull { it.isScrollable }
                while (n != null && !n.isScrollable) n = n.parent
                val fwd = direction != "up"
                val act = if (fwd) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                if (n?.performAction(act) == true) null else {
                    val h = resources.displayMetrics.heightPixels; val x = resources.displayMetrics.widthPixels / 2f
                    val p = Path().apply { moveTo(x, h * if (fwd) 0.7f else 0.3f); lineTo(x, h * if (fwd) 0.3f else 0.7f) }
                    if (dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(p, 0, 300)).build(), null, null)) null else "scroll failed"
                }
            }
            else -> "unknown action $action"
        }
    }

    private fun tap(n: AccessibilityNodeInfo): Boolean {
        var c: AccessibilityNodeInfo? = n
        while (c != null && !c.isClickable) c = c.parent
        if (c?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true) return true
        val r = Rect().also(n::getBoundsInScreen)
        val p = Path().apply { moveTo(r.exactCenterX(), r.exactCenterY()) }
        return dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(p, 0, 60)).build(), null, null)
    }

    // ---- YouTube: skip pre-roll ads and the player's accessibility prompt ----

    private var adsUntil = 0L
    private val adWatch = object : Runnable {
        override fun run() {
            if (SystemClock.uptimeMillis() > adsUntil) { android.util.Log.i("Maga", "ad watch off"); return }
            var tapped = false
            windows.mapNotNull { it.root }.filter { it.packageName == "com.google.android.youtube" }.forEach { root ->
                (root.findAccessibilityNodeInfosByText("Skip") + root.findAccessibilityNodeInfosByText("विज्ञापन छोड़ें"))
                    .firstOrNull { n -> n.isVisibleToUser && listOf(n.text, n.contentDescription).any { it != null && SKIP_LABEL.matches(it) } }
                    ?.let { tapped = tap(it); android.util.Log.i("Maga", "skip ad: $tapped") }
                if (root.findAccessibilityNodeInfosByText("accessibility controls").isNotEmpty())
                    root.findAccessibilityNodeInfosByText("Dismiss").firstOrNull { it.isVisibleToUser }?.let { tap(it) }
            }
            pointer.postDelayed(this, if (tapped) 1500 else 400)   // ads come in pods: keep watching
        }
    }

    /** After a YouTube search: tap the first real video result (not an ad or a Short) once results load (~12 s max). */
    private var resultsUntil = 0L
    private val firstResult = object : Runnable {
        override fun run() {
            if (SystemClock.uptimeMillis() > resultsUntil) { android.util.Log.i("Maga", "no video result found"); return }
            val pick = windows.mapNotNull { it.root }.firstOrNull { it.packageName == "com.google.android.youtube" }?.let(::videoResults)?.firstOrNull()
            if (pick == null) { pointer.postDelayed(this, 500); return }
            android.util.Log.i("Maga", "play first result: ${pick.contentDescription?.take(60)} -> ${tap(pick)}")
            skipAds()
        }
    }

    fun playFirstResult() {
        resultsUntil = SystemClock.uptimeMillis() + 12_000
        pointer.removeCallbacks(firstResult); pointer.postDelayed(firstResult, 1200)
    }

    private fun videoResults(root: AccessibilityNodeInfo): List<AccessibilityNodeInfo> {
        val out = mutableListOf<Pair<Int, AccessibilityNodeInfo>>()
        val r = Rect()
        fun walk(n: AccessibilityNodeInfo) {
            if (!n.isVisibleToUser) return
            val d = n.contentDescription?.toString().orEmpty()
            n.getBoundsInScreen(r)
            if (n.isClickable && r.height() > 150 && VIDEO_RESULT.containsMatchIn(d) && !NOT_VIDEO.containsMatchIn(d)) out += r.top to n
            for (i in 0 until n.childCount) n.getChild(i)?.let(::walk)
        }
        walk(root)
        return out.sortedBy { it.first }.map { it.second }
    }

    /** Called after play_youtube opens the video: watch ~20 s for a Skip button and tap it. */
    fun skipAds(ms: Long = 20_000) {
        hideBubble.run()
        adsUntil = SystemClock.uptimeMillis() + ms
        pointer.removeCallbacks(adWatch)
        pointer.postDelayed(adWatch, 800)
    }

    // ---- highlight (the Clicky pointer) ------------------------------------------------------

    /** Draws the pointer; the tool_result for `call` goes out when she taps (contracts.md), via clearHighlight. */
    fun highlight(call: String, id: Int, x: Int, y: Int, hint: String): Boolean {
        val i = if (id >= 0) id else if (x >= 0 && y >= 0) nodeAt(x, y) ?: return false else return false
        val n = node(i) ?: return false
        val r = Rect().also(n::getBoundsInScreen)
        val o = orb?.let { v -> IntArray(2).also(v::getLocationOnScreen).let { (ox, oy) -> ox + v.width / 2f to oy + v.height / 2f } }
        settle("replaced")
        hideBubble.run()
        pointer.pointAt(RectF(r), hint, o)
        pointed = n; pointedId = i; pointedRect = r; pointedAt = SystemClock.uptimeMillis(); pendingCall = call
        return true
    }

    /** Drop the pointer and answer the pending highlight: ok only when she tapped the ringed node. */
    fun clearHighlight(event: String = "cleared") { settle(event); pointed = null; pointedId = -1; pointer.clear() }

    private fun settle(event: String) {
        pendingCall?.let { Maga.toolResult(it, event == "tapped", JSONObject().put("tapped", event == "tapped").put("event", event)) }
        pendingCall = null
    }

    // ---- floating talk orb + confirm card (touchable, only while our app is in the background) ----

    fun onStatus(s: String) { orb?.status = s; orb?.invalidate() }

    fun syncOrb() {
        if (Maga.foreground) { orb?.let(wm::removeView); orb = null; hideBubble.run(); return }
        if (orb != null) return
        orb = OrbView(this).also {
            it.status = Maga.status.value
            var t0 = 0L; var started = false
            it.setOnTouchListener { _, ev ->
                when (ev.actionMasked) {
                    android.view.MotionEvent.ACTION_DOWN -> { t0 = ev.eventTime; started = Maga.press() }
                    android.view.MotionEvent.ACTION_UP -> Maga.release(ev.eventTime - t0, started)
                }
                true
            }
            val px = (resources.displayMetrics.density * 84).toInt()
            wm.addView(it, LP(px, px, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT).apply {
                gravity = Gravity.BOTTOM or Gravity.END; x = px / 4; y = px * 2
            })
        }
    }

    @SuppressLint("SetTextI18n", "ClickableViewAccessibility")
    fun showAsk(a: Ask) {
        hideAsk()
        hideBubble.run()
        orb?.visibility = View.GONE
        val d = resources.displayMetrics.density
        val mukta = resources.getFont(R.font.mukta_semibold)
        fun text(t: String, sp: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
            text = t; textSize = sp; setTextColor(color); typeface = if (bold) resources.getFont(R.font.mukta_bold) else mukta
            setPadding(0, 0, 0, (d * 12).toInt())
        }
        fun btn(label: String, primary: Boolean, yes: Boolean) = TextView(this).apply {
            text = label; textSize = if (primary) 28f else 24f; gravity = Gravity.CENTER; typeface = resources.getFont(R.font.mukta_bold)
            setTextColor(0xFF1F2547.toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = d * 20
                if (primary) setColor(0xFFE39B2D.toInt()) else { setColor(0xFFFFFFFF.toInt()); setStroke((d * 2).toInt(), 0xFFE6DFD3.toInt()) }
            }
            setOnClickListener { Maga.answer(a, yes) }
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, (d * if (primary) 96 else 72).toInt())
                .apply { topMargin = (d * 12).toInt() }
        }
        askView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val (head, yes, no) = a.labels(Maga.lang.value)
            background = android.graphics.drawable.GradientDrawable().apply {
                setColor(0xFFFFFFFF.toInt()); cornerRadii = FloatArray(8) { i -> if (i < 4) d * 28 else 0f }
            }
            setPadding((d * 28).toInt(), (d * 28).toInt(), (d * 28).toInt(), (d * 28).toInt())
            if (a.reminder) {
                addView(text(head ?: "", 24f, 0xFF9E610D.toInt()))
                addView(text(a.item.ifBlank { a.question }, 36f, 0xFF1F2547.toInt(), bold = true))
                if (a.item.isNotBlank()) addView(text(a.question, 24f, 0xFF1F2547.toInt()))
            } else addView(text(a.question, 30f, 0xFF1F2547.toInt()))
            addView(btn(yes, true, true))
            addView(btn(no, false, false))
        }
        wm.addView(askView, LP(LP.MATCH_PARENT, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.BOTTOM })
    }

    /** "✓ लिख लिया" over whatever app she's in, gone after 1.5 s. */
    fun ack(text: String) {
        val d = resources.displayMetrics.density
        val v = TextView(this).apply {
            this.text = text; textSize = 28f; setTextColor(0xFF4E7B5B.toInt()); typeface = resources.getFont(R.font.mukta_bold)
            gravity = Gravity.CENTER; setPadding((d * 28).toInt(), (d * 18).toInt(), (d * 28).toInt(), (d * 18).toInt())
            background = android.graphics.drawable.GradientDrawable().apply { setColor(0xFFFFFFFF.toInt()); cornerRadius = d * 22; setStroke((d * 3).toInt(), 0xFF4E7B5B.toInt()) }
        }
        wm.addView(v, LP(LP.WRAP_CONTENT, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL; y = (d * 220).toInt() })
        v.postDelayed({ runCatching { wm.removeView(v) } }, 1500)
    }

    fun hideAsk() { askView?.let(wm::removeView); askView = null; orb?.visibility = View.VISIBLE }

    // ---- captions over other apps: what Maga is saying, in a bubble above the orb ----

    private var bubble: TextView? = null
    private val hideBubble = Runnable { bubble?.let(wm::removeView); bubble = null }

    fun caption(text: String, unsolicited: Boolean) {
        bubble?.removeCallbacks(hideBubble)
        // the pointer's own hint bubble carries the step while a ring is up; over YouTube only guardian warnings show
        val overVideo = rootInActiveWindow?.packageName == "com.google.android.youtube" && !unsolicited
        if (Maga.foreground || text.isBlank() || pointed != null || overVideo) return hideBubble.run()
        val d = resources.displayMetrics.density
        val b = bubble ?: TextView(this).apply {
            textSize = 24f; setTextColor(0xFF1F2547.toInt()); maxLines = 4; typeface = resources.getFont(R.font.mukta_medium)
            setPadding((d * 18).toInt(), (d * 14).toInt(), (d * 18).toInt(), (d * 14).toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                setColor(0xFFFFFFFF.toInt()); cornerRadius = d * 22; setStroke((d * 3).toInt(), 0xFFE39B2D.toInt())
            }
            wm.addView(this, LP((resources.displayMetrics.widthPixels * 0.86f).toInt(), LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY,
                LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT).apply {
                gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL; y = (d * 84 * 2 + d * 96).toInt()
            })
            bubble = this
        }
        b.text = text
        b.postDelayed(hideBubble, 9000)
    }
}

/** YouTube's skip-ad button, in English or Hindi (not "Skip intro" or a video title that starts with Skip). */
val SKIP_LABEL = Regex("^\\s*(skip( ads?)?|विज्ञापन छोड़ें)\\s*$", RegexOption.IGNORE_CASE)

/** A YouTube search result that is a real video (its description carries a duration or "play video"). */
val VIDEO_RESULT = Regex("play video|वीडियो चलाएं|\\d+\\s*(minutes?|seconds?|hours?|मिनट|सेकंड|घंटे)", RegexOption.IGNORE_CASE)
/** Ads and Shorts, which aren't what she asked for. */
val NOT_VIDEO = Regex("shorts|sponsored|\\bad\\b|विज्ञापन|प्रायोजित", RegexOption.IGNORE_CASE)

/** Status colours shared by the in-app button and the floating orb. */
fun statusColor(s: String): Int = when (s) {
    "thinking", "acting" -> 0xFF1F2547.toInt()   // indigo: working on it
    "speaking" -> 0xFF4E7B5B.toInt()             // tulsi
    else -> 0xFFE39B2D.toInt()                   // marigold: idle and listening
}

private class OrbView(ctx: Context) : View(ctx) {
    var status = "idle"
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)
    override fun onDraw(c: Canvas) {
        val r = width / 2f
        val t = SystemClock.uptimeMillis() / 1000f
        val pulse = if (status == "idle") 0f else (sin(t * 2 * PI.toFloat() * 0.8f) + 1) / 2
        p.style = Paint.Style.FILL; p.color = statusColor(status); p.alpha = 70
        c.drawCircle(r, r, r * (0.86f + 0.14f * pulse), p)
        p.alpha = 255; c.drawCircle(r, r, r * 0.72f, p)
        p.color = Color.WHITE; p.style = Paint.Style.STROKE; p.strokeWidth = r * 0.08f
        c.drawCircle(r, r, r * 0.72f, p)
        drawMic(c, r, r, r * 0.5f, p, if (status == "thinking" || status == "acting" || status == "speaking") Color.WHITE else 0xFF1F2547.toInt())
        if (status != "idle") postInvalidateOnAnimation()
    }
}

/** A simple microphone glyph centred at (cx, cy), `s` tall. */
fun drawMic(c: Canvas, cx: Float, cy: Float, s: Float, p: Paint, color: Int = Color.WHITE) {
    p.color = color
    p.style = Paint.Style.FILL
    c.drawRoundRect(cx - s * 0.18f, cy - s * 0.5f, cx + s * 0.18f, cy + s * 0.12f, s * 0.18f, s * 0.18f, p)
    p.style = Paint.Style.STROKE; p.strokeWidth = s * 0.08f; p.strokeCap = Paint.Cap.ROUND
    c.drawArc(cx - s * 0.32f, cy - s * 0.3f, cx + s * 0.32f, cy + s * 0.3f, 0f, 180f, false, p)
    c.drawLine(cx, cy + s * 0.3f, cx, cy + s * 0.48f, p)
    c.drawLine(cx - s * 0.18f, cy + s * 0.48f, cx + s * 0.18f, cy + s * 0.48f, p)
}

/**
 * The pointer (Clicky pattern, our code): an arrow flies from the orb on a raised quadratic arc with smoothstep
 * easing, turning to follow its path and pulsing in scale, lands just outside the target and bobs at it.
 * A ring with a ripple and a soft spotlight stays on the target until she taps it; the hint pops in a
 * speech bubble and types itself out. Everything is a function of time, so no animator objects to manage.
 */
private class PointerView(ctx: Context) : View(ctx) {
    private val d = ctx.resources.displayMetrics.density
    private var target: RectF? = null
    private var hint = ""
    private var t0 = 0L
    private var fromX = 0f; private var fromY = 0f     // where the flight starts
    private var curX = 0f; private var curY = 0f       // last drawn arrow tip
    private var flightMs = 600f
    private var full: StaticLayout? = null               // full hint, sizes the bubble
    private var typed: StaticLayout? = null; private var typedN = -1

    private val accent = 0xFFE39B2D.toInt()   // marigold, with an indigo outline so it reads on light and dark apps
    private val ink = 0xFF1F2547.toInt()
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeJoin = Paint.Join.ROUND }
    private val text = TextPaint(Paint.ANTI_ALIAS_FLAG).apply { textSize = 26 * d; color = ink; typeface = ctx.resources.getFont(R.font.mukta_bold) }
    private val dim = Path()
    private val arrow = Path()

    private fun clamp(r: RectF) = RectF(r).apply { inset(-12 * d, -12 * d); intersect(6 * d, 6 * d, width - 6 * d, height - 6 * d) }
    private fun lay(t: String) = StaticLayout.Builder.obtain(t, 0, t.length, text, (width * 0.8f).toInt()).setAlignment(Layout.Alignment.ALIGN_CENTER).build()

    fun pointAt(r: RectF, h: String, origin: Pair<Float, Float>?) {
        val start = if (target != null) curX to curY else origin ?: (width / 2f to height * 0.92f)
        fromX = start.first; fromY = start.second
        target = clamp(r)
        hint = h; full = if (h.isBlank()) null else lay(h); typedN = -1
        val (ax, ay) = anchor()
        flightMs = (hypot(ax - fromX, ay - fromY) / d / 800f * 1000f).coerceIn(600f, 1400f)
        t0 = SystemClock.uptimeMillis()
        invalidate()
    }

    /** The target moved (scroll, relayout): follow it without a new flight. */
    fun moveTo(r: RectF) { if (target != null) { target = clamp(r); invalidate() } }

    fun clear() { target = null; invalidate() }

    /** The arrow tip sits just outside the ring, on the side with more room. */
    private fun below(): Boolean = target!!.centerY() < height * 0.5f
    private fun anchor(): Pair<Float, Float> = target!!.let { r -> r.centerX() to if (below()) r.bottom + 6 * d else r.top - 6 * d }

    override fun onDraw(c: Canvas) {
        val r = target ?: return
        val now = SystemClock.uptimeMillis() - t0
        val f = (now / flightMs).coerceIn(0f, 1f)
        val e = f * f * (3 - 2 * f)                                   // smoothstep
        val land = ((now - flightMs) / 220f).coerceIn(0f, 1f)        // 0..1 just after landing
        val (ax, ay) = anchor()
        val sec = now / 1000f

        // spotlight + ring + ripple fade in as the arrow arrives
        val ra = ((now - flightMs * 0.6f) / 300f).coerceIn(0f, 1f)
        dim.reset(); dim.fillType = Path.FillType.EVEN_ODD
        dim.addRect(0f, 0f, width.toFloat(), height.toFloat(), Path.Direction.CW)
        dim.addRoundRect(r, 24 * d, 24 * d, Path.Direction.CW)
        fill.color = Color.BLACK; fill.alpha = (100 * ra).toInt()
        c.drawPath(dim, fill)
        if (ra > 0f) {
            val pulse = (sin(sec * 2 * PI.toFloat() * 1.1f) + 1) / 2 * 4 * d
            val rr = RectF(r).apply { inset(-pulse, -pulse) }
            stroke.strokeWidth = 12 * d; stroke.color = ink; stroke.alpha = (140 * ra).toInt()
            c.drawRoundRect(rr, 24 * d, 24 * d, stroke)
            stroke.strokeWidth = 6 * d; stroke.color = accent; stroke.alpha = (255 * ra).toInt()
            c.drawRoundRect(rr, 24 * d, 24 * d, stroke)
            val rp = (sec % 1.3f) / 1.3f
            val rip = RectF(r).apply { inset(-rp * 26 * d, -rp * 26 * d) }
            stroke.strokeWidth = 4 * d; stroke.alpha = (200 * (1 - rp) * ra).toInt()
            c.drawRoundRect(rip, 30 * d, 30 * d, stroke)
        }

        // flight: quadratic Bezier, control point = midpoint raised by min(dist * 0.2, 80dp)
        val dist = hypot(ax - fromX, ay - fromY)
        val cx = (fromX + ax) / 2; val cy = (fromY + ay) / 2 - min(dist * 0.2f, 80 * d)
        val u = 1 - e
        var x = u * u * fromX + 2 * u * e * cx + e * e * ax
        var y = u * u * fromY + 2 * u * e * cy + e * e * ay
        val tx = 2 * u * (cx - fromX) + 2 * e * (ax - cx); val ty = 2 * u * (cy - fromY) + 2 * e * (ay - cy)
        val flyAng = if (hypot(tx, ty) > 0.5f) atan2(ty, tx) else atan2(r.centerY() - y, r.centerX() - x)
        val restAng = if (below()) (-PI / 2).toFloat() else (PI / 2).toFloat()   // straight at the target
        var da = restAng - flyAng
        while (da > PI) da -= (2 * PI).toFloat(); while (da < -PI) da += (2 * PI).toFloat()
        val ang = flyAng + da * land
        val bob = land * (sin(sec * 2 * PI.toFloat() * 1.4f) + 1) / 2 * 12 * d
        x -= cos(ang) * bob; y -= sin(ang) * bob
        curX = x; curY = y
        drawArrow(c, x, y, ang, 46 * d * (1f + 0.3f * sin(PI.toFloat() * f)))

        // hint bubble past the arrow's tail: pops in (ease-out-back) and types out ~35 ms per letter
        val l = full
        if (l != null && land > 0f) {
            val pop = ((now - flightMs) / 300f).coerceIn(0f, 1f).let { k -> 1 + 2.7f * (k - 1) * (k - 1) * (k - 1) + 1.7f * (k - 1) * (k - 1) }
            val n = ((now - flightMs) / 35f).toInt().coerceIn(1, hint.length)
            if (n != typedN) { typed = lay(hint.substring(0, n)); typedN = n }
            val pad = 16 * d
            var mw = 0f; for (i in 0 until l.lineCount) mw = max(mw, l.getLineWidth(i))
            val bw = mw + 2 * pad; val bh = l.height + 2 * pad
            val tail = 66 * d
            val by = (if (below()) ay + tail + bob else ay - tail - bh - bob).coerceIn(12 * d, height - bh - 12 * d)
            val bx = (r.centerX() - bw / 2).coerceIn(12 * d, width - bw - 12 * d)
            val box = RectF(bx, by, bx + bw, by + bh)
            c.save(); c.scale(0.5f + 0.5f * pop, 0.5f + 0.5f * pop, box.centerX(), if (below()) box.top else box.bottom)
            fill.color = Color.WHITE; fill.alpha = 250
            stroke.strokeWidth = 4 * d; stroke.color = accent; stroke.alpha = 255
            c.drawRoundRect(box, 20 * d, 20 * d, fill); c.drawRoundRect(box, 20 * d, 20 * d, stroke)
            c.translate(box.centerX() - l.width / 2f, box.top + pad)
            text.alpha = 255; typed?.draw(c)
            c.restore()
        }
        postInvalidateOnAnimation()
    }

    /** A fat arrow whose tip is at (x, y), pointing along `ang`. */
    private fun drawArrow(c: Canvas, x: Float, y: Float, ang: Float, s: Float) {
        c.save(); c.translate(x, y); c.rotate(Math.toDegrees(ang.toDouble()).toFloat())
        arrow.reset()
        arrow.moveTo(0f, 0f); arrow.lineTo(-s * 0.62f, -s * 0.5f); arrow.lineTo(-s * 0.62f, -s * 0.2f); arrow.lineTo(-s * 1.35f, -s * 0.2f)
        arrow.lineTo(-s * 1.35f, s * 0.2f); arrow.lineTo(-s * 0.62f, s * 0.2f); arrow.lineTo(-s * 0.62f, s * 0.5f); arrow.close()
        fill.color = accent; fill.alpha = 255; c.drawPath(arrow, fill)
        stroke.strokeWidth = 3.5f * d; stroke.color = ink; stroke.alpha = 230; c.drawPath(arrow, stroke)
        c.restore()
    }
}
