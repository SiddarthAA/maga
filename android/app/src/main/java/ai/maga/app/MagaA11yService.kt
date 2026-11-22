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
        safeAdd(pointer, LP(LP.MATCH_PARENT, LP.MATCH_PARENT, LP.TYPE_ACCESSIBILITY_OVERLAY,
            LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE or LP.FLAG_LAYOUT_IN_SCREEN or LP.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.START
            layoutInDisplayCutoutMode = LP.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        })
        syncOrb()
    }

    override fun onDestroy() { instance = null; super.onDestroy() }
    override fun onUnbind(intent: android.content.Intent?): Boolean { if (instance === this) instance = null; return super.onUnbind(intent) }

    /** Overlay windows need a live service connection; if it's gone (rebind after a settings change) skip, never crash. */
    private fun safeAdd(v: View, lp: LP) = runCatching { wm.addView(v, lp) }.onFailure { android.util.Log.w("Maga", "overlay not added: ${it.message}") }.isSuccess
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
        if ((e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED || e.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED) && watching()) {
            pointer.removeCallbacks(pushScreen); pointer.postDelayed(pushScreen, 300)
        }
        if (Maga.guiding && pointed == null) { pointer.removeCallbacks(guideStep); pointer.postDelayed(guideStep, 450) }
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
            .put("windows", lastWindows)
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
    /** The last dump's windows: [{type, title, pip, nodes}] (contracts.md, DECISIONS 56). */
    private var lastWindows = JSONArray()

    /**
     * Every interactive window (app, dialogs, system, keyboard, PiP), one node list each; ids are unique across
     * windows so ui_action can name any of them. The flat list (all nodes) stays for older readers.
     */
    private fun dump(): Triple<String, JSONArray, Int?> {
        val out = mutableListOf<AccessibilityNodeInfo>()
        val arr = JSONArray()
        val wins = JSONArray()
        val r = Rect()
        var cur = JSONArray()
        fun emit(n: AccessibilityNodeInfo, text: String, clickable: Boolean) {
            n.getBoundsInScreen(r)
            if (r.isEmpty) return
            val o = JSONObject().put("id", out.size).put("text", text.take(80)).put("desc", n.contentDescription?.toString()?.take(80) ?: "")
                .put("cls", n.className?.toString()?.substringAfterLast('.') ?: "")
                .put("bounds", JSONArray(listOf(r.left, r.top, r.right, r.bottom)))
                .put("clickable", clickable).apply {
                    if (n.isEditable) put("editable", true)
                    if (n.isScrollable) put("scroll", true)
                    if (n.isPassword) put("password", true)
                    n.viewIdResourceName?.let { put("rid", it.substringAfter('/')) }
                }
            arr.put(o); cur.put(o)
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
        val all = windows.filter { it.type != AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY && it.root?.packageName != packageName }
        all.forEach { w ->
            val root = w.root ?: return@forEach
            cur = JSONArray()
            walk(root, false)
            wins.put(JSONObject().put("type", winType(w.type)).put("title", w.title?.toString() ?: "")
                .put("pip", w.isInPictureInPictureMode).put("app", root.packageName?.toString() ?: "").put("nodes", cur))
        }
        nodes = out
        lastWindows = wins
        val app = all.firstOrNull { it.type == AccessibilityWindowInfo.TYPE_APPLICATION && !it.isInPictureInPictureMode }
        return Triple(app?.root?.packageName?.toString() ?: "", arr, app?.id)
    }

    private fun winType(t: Int) = when (t) {
        AccessibilityWindowInfo.TYPE_APPLICATION -> "application"
        AccessibilityWindowInfo.TYPE_SYSTEM -> "system"
        AccessibilityWindowInfo.TYPE_INPUT_METHOD -> "input_method"
        AccessibilityWindowInfo.TYPE_SPLIT_SCREEN_DIVIDER -> "split_screen_divider"
        AccessibilityWindowInfo.TYPE_MAGNIFICATION_OVERLAY -> "magnification"
        else -> "other"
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
    /** Is Uber showing its product list (the drop was applied)? 'Choose a ride', or a ₹ fare next to a ride name. */
    fun uberProducts(): Boolean {
        val root = windows.mapNotNull { it.root }.firstOrNull { it.packageName == "com.ubercab" } ?: return false
        var found = false
        fun walk(n: AccessibilityNodeInfo, depth: Int) {
            if (found || depth > 40 || !n.isVisibleToUser) return
            val t = "${n.text ?: ""} ${n.contentDescription ?: ""}"
            if (UBER_PRODUCTS.containsMatchIn(t)) { found = true; return }
            for (i in 0 until n.childCount) n.getChild(i)?.let { walk(it, depth + 1) }
        }
        walk(root, 0)
        return found
    }

    /**
     * After media close: get any picture-in-picture window off Maga's home. The dismiss action first; if it's still
     * there, fling it onto the bottom dismiss target; then its own close control. Never 'home' (that would hide Maga).
     */
    fun dismissPip() {
        fun pip() = windows.firstOrNull { it.type == AccessibilityWindowInfo.TYPE_APPLICATION && it.isInPictureInPictureMode }
        pointer.postDelayed({
            val w = pip() ?: return@postDelayed
            w.root?.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_DISMISS.id)
            pointer.postDelayed({
                val still = pip() ?: return@postDelayed
                val r = Rect().also { still.getBoundsInScreen(it) }
                val h = resources.displayMetrics.heightPixels.toFloat(); val wd = resources.displayMetrics.widthPixels.toFloat()
                dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(
                    Path().apply { moveTo(r.exactCenterX(), r.exactCenterY()); lineTo(wd / 2, h - 40f) }, 0, 350)).build(), null, null)
                pointer.postDelayed({ if (pip() != null) closePip(allowHome = false) }, 900)
            }, 500)
        }, 600)
    }

    /**
     * Close a picture-in-picture window (Maps' minimap after navigation, a video): its own close control, else the
     * dismiss action, else fling it onto the bottom dismiss target, else send it home.
     */
    private fun closePip(allowHome: Boolean = true): String? {
        val w = windows.firstOrNull { it.isInPictureInPictureMode } ?: return "no picture-in-picture window"
        val root = w.root
        val r = Rect().also { w.getBoundsInScreen(it) }
        fun find(n: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            n ?: return null
            val label = "${n.text ?: ""} ${n.contentDescription ?: ""}".lowercase()
            if (n.isClickable && (label.contains("close") || label.contains("dismiss") || label.contains("बंद"))) return n
            for (k in 0 until n.childCount) find(n.getChild(k))?.let { return it }
            return null
        }
        find(root)?.let { if (it.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return null }
        if (root?.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_DISMISS.id) == true) return null
        val h = resources.displayMetrics.heightPixels.toFloat(); val wd = resources.displayMetrics.widthPixels.toFloat()
        val path = Path().apply { moveTo(r.exactCenterX(), r.exactCenterY()); lineTo(wd / 2, h - 40f) }
        if (dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, 350)).build(), null, null)) return null
        return if (allowHome && performGlobalAction(GLOBAL_ACTION_HOME)) null else "could not close picture-in-picture"
    }

    /** What a node is called, the same way read_screen labelled it. */
    private fun labelOf(n: AccessibilityNodeInfo): String =
        (n.text ?: n.contentDescription)?.toString()?.trim().orEmpty().ifBlank { childText(n) }.take(80)

    private class Hit(val node: AccessibilityNodeInfo?, val x: Float, val y: Float, val via: String)

    /**
     * contracts.md 'Stale ids': apps like Uber re-render, so brain's id may be gone or point elsewhere. Use the live node
     * with that id only if its label still matches target.label; else the node with that label nearest target.bounds;
     * else the bounds centre, but only if no node with a different label sits there. Never a node with another label.
     */
    private fun resolve(id: Int, target: JSONObject?): Pair<Hit?, String?> {
        val label = target?.optString("label").orEmpty()
        val tb = target?.optJSONArray("bounds")?.takeIf { it.length() == 4 }?.let { Rect(it.getInt(0), it.getInt(1), it.getInt(2), it.getInt(3)) }
        nodes.getOrNull(id)?.takeIf { it.refresh() && it.isVisibleToUser }?.let { n ->
            if (label.isBlank() || sameLabel(labelOf(n), label)) return Hit(n, 0f, 0f, "id") to null
        }
        if (target == null) return null to "no node $id"
        dump()   // a fresh look at every window
        val r = Rect()
        fun dist(n: AccessibilityNodeInfo): Double {
            n.getBoundsInScreen(r)
            return if (tb == null) 0.0 else hypot((r.exactCenterX() - tb.exactCenterX()).toDouble(), (r.exactCenterY() - tb.exactCenterY()).toDouble())
        }
        if (label.isNotBlank()) nodes.filter { (it.isClickable || it.isEditable) && sameLabel(labelOf(it), label) }.minByOrNull(::dist)
            ?.let { return Hit(it, 0f, 0f, "label") to null }
        if (tb == null || tb.isEmpty) return null to "'$label' is not on screen"
        val x = tb.exactCenterX(); val y = tb.exactCenterY()
        val there = nodes.filter { (it.isClickable || it.isEditable) && Rect().also(it::getBoundsInScreen).contains(x.toInt(), y.toInt()) }
            .minByOrNull { Rect().also(it::getBoundsInScreen).let { b -> b.width() * b.height() } }
        if (there != null && label.isNotBlank() && !sameLabel(labelOf(there), label))
            return null to "'${labelOf(there).take(40)}' is there now, not '$label'"
        return Hit(there, x, y, "bounds") to null
    }

    /** A row in a RecyclerView/ListView, or a node whose clickable flag is on a parent: tap with a real gesture first. */
    private fun gestureFirst(n: AccessibilityNodeInfo): Boolean {
        if (!n.isClickable) return true
        var p = n.parent; var d = 0
        while (p != null && d < 5) {
            val cls = p.className?.toString().orEmpty()
            if (cls.contains("RecyclerView") || cls.contains("ListView")) return true
            p = p.parent; d++
        }
        return false
    }

    /** What the top app window says right now (visible text and descriptions): unchanged means a tap did nothing. */
    private fun digest(): Int {
        val root = windows.firstOrNull { it.type == AccessibilityWindowInfo.TYPE_APPLICATION && !it.isInPictureInPictureMode && it.root?.packageName != packageName }?.root
            ?: rootInActiveWindow ?: return 0
        val sb = StringBuilder(); var count = 0
        fun walk(n: AccessibilityNodeInfo, depth: Int) {
            if (depth > 30 || count > 600 || !n.isVisibleToUser) return
            count++
            n.text?.let { sb.append(it).append('|') }; n.contentDescription?.let { sb.append(it).append('|') }
            for (i in 0 until n.childCount) n.getChild(i)?.let { walk(it, depth + 1) }
        }
        walk(root, 0)
        return sb.append(root.packageName).toString().hashCode()
    }

    private fun gestureTap(x: Float, y: Float) = dispatchGesture(GestureDescription.Builder()
        .addStroke(GestureDescription.StrokeDescription(Path().apply { moveTo(x, y) }, 0, 60)).build(), null, null)

    private fun setText(n: AccessibilityNodeInfo, text: String): String? {
        if (n.isPassword) return "refusing to type into a password field"
        val b = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }
        return if (n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, b)) null else "type failed"
    }

    /** ui_action; `done(error, via)` is called once ('via' = how the target was found: id | label | bounds). */
    fun act(action: String, id: Int, text: String, direction: String, name: String, target: JSONObject?, done: (String?, String?) -> Unit) {
        clearHighlight()
        when (action) {
            "tap" -> {
                val (hit, err) = resolve(id, target)
                if (hit == null) return done(err, null)
                if (hit.via == "bounds") return done(if (gestureTap(hit.x, hit.y)) null else "tap failed", "bounds")
                val n = hit.node!!
                val r = Rect().also(n::getBoundsInScreen)
                val g = { if (gestureTap(r.exactCenterX(), r.exactCenterY())) null else "tap failed" }
                // list rows (Uber suggestions) and nodes whose click sits on a parent accept ACTION_CLICK and ignore it
                if (gestureFirst(n)) return done(g(), "${hit.via}+gesture")
                val before = digest()
                var c: AccessibilityNodeInfo? = n
                while (c != null && !c.isClickable) c = c.parent
                if (c?.performAction(AccessibilityNodeInfo.ACTION_CLICK) != true) return done(g(), "${hit.via}+gesture")
                // did anything happen? if the window still reads the same after 700 ms, tap the spot for real
                pointer.postDelayed({
                    if (digest() != before) done(null, hit.via) else done(g(), "${hit.via}+gesture")
                }, 700)
            }
            "type" -> {
                val (hit, err) = if (id >= 0 || target != null) resolve(id, target) else (null to null)
                val n = hit?.node
                if (n != null && n.isEditable) return done(setText(n, text), hit.via)
                if (hit == null && err != null && target != null) return done(err, null)
                // not an input yet (Uber's 'Where to?' is a view until tapped): tap it, wait, then type into what has focus
                if (hit != null) { if (n != null) tap(n) else gestureTap(hit.x, hit.y) }
                pointer.postDelayed({
                    val f = windows.mapNotNull { it.root?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) }.firstOrNull { it.isEditable }
                        ?: rootInActiveWindow?.let { root -> dump(); nodes.firstOrNull { it.isEditable && it.window?.id == root.windowId } ?: nodes.firstOrNull { it.isEditable } }
                    done(f?.let { setText(it, text) } ?: "no input field", hit?.via ?: "focus")
                }, if (hit != null) 600 else 0)
            }
            "global" -> {
                val g = when (name) {
                    "back" -> GLOBAL_ACTION_BACK; "home" -> GLOBAL_ACTION_HOME
                    "recents" -> GLOBAL_ACTION_RECENTS; "notifications" -> GLOBAL_ACTION_NOTIFICATIONS; else -> null
                }
                done(when { g == null -> "unknown global $name"; performGlobalAction(g) -> null; else -> "$name failed" }, null)
            }
            "close_pip" -> done(closePip(), null)
            "back" -> done(if (performGlobalAction(GLOBAL_ACTION_BACK)) null else "back failed", null)
            "home" -> done(if (performGlobalAction(GLOBAL_ACTION_HOME)) null else "home failed", null)
            "scroll" -> {
                var n = node(id) ?: nodes.firstOrNull { it.isScrollable }
                while (n != null && !n.isScrollable) n = n.parent
                val fwd = direction != "up"
                val act = if (fwd) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                done(if (n?.performAction(act) == true) null else {
                    val h = resources.displayMetrics.heightPixels; val x = resources.displayMetrics.widthPixels / 2f
                    val p = Path().apply { moveTo(x, h * if (fwd) 0.7f else 0.3f); lineTo(x, h * if (fwd) 0.3f else 0.7f) }
                    if (dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(p, 0, 300)).build(), null, null)) null else "scroll failed"
                }, null)
            }
            else -> done("unknown action $action", null)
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

    // ---- screen-watching (DECISIONS 56): in auto mode or a family task, brain sees every window change ----

    private fun watching() = Maga.mode == "auto" || Maga.taskId != null

    private val pushScreen = Runnable {
        if (!watching() || Maga.foreground) return@Runnable
        sendScreen("push")
        taskScreen()
    }

    private var lastShot = 0L

    /** During a family task only: a small screenshot for the son's view ({type:'task_screen', task, jpeg}). */
    fun taskScreen() {
        val task = Maga.taskId ?: return
        if (Build.VERSION.SDK_INT < 30 || SystemClock.uptimeMillis() - lastShot < 500) return
        lastShot = SystemClock.uptimeMillis()
        takeScreenshot(android.view.Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
            override fun onSuccess(shot: ScreenshotResult) {
                runCatching {
                    val b = Bitmap.wrapHardwareBuffer(shot.hardwareBuffer, shot.colorSpace)!!.copy(Bitmap.Config.ARGB_8888, false)
                    shot.hardwareBuffer.close()
                    val k = minOf(1f, 360f / b.width)
                    val sb = Bitmap.createScaledBitmap(b, (b.width * k).toInt(), (b.height * k).toInt(), true)
                    val jpg = ByteArrayOutputStream().also { sb.compress(Bitmap.CompressFormat.JPEG, 50, it) }.toByteArray()
                    if (Maga.taskId == task) Maga.send(Maga.frame("task_screen").put("task", task).put("jpeg", Base64.encodeToString(jpg, Base64.NO_WRAP)))
                }
            }
            override fun onFailure(code: Int) {}
        })
    }

    /** After an auto step settles, the son's view gets the new screen too. */
    fun afterStep() { if (Maga.taskId != null) pointer.postDelayed({ taskScreen() }, 700) }

    // ---- onboarding: the arrow inside Settings (tap 'Maga', then the switch) ----

    private val guideStep = Runnable {
        if (!Maga.guiding || pointed != null) return@Runnable
        val root = windows.mapNotNull { it.root }.firstOrNull { it.packageName == "com.android.settings" || it.packageName == "com.google.android.permissioncontroller" } ?: return@Runnable
        fun find(n: AccessibilityNodeInfo, ok: (AccessibilityNodeInfo) -> Boolean): AccessibilityNodeInfo? {
            if (!n.isVisibleToUser) return null
            if (ok(n)) return n
            for (k in 0 until n.childCount) n.getChild(k)?.let { c -> find(c, ok)?.let { return it } }
            return null
        }
        // on the detail page: the switch; on the list: the 'Maga' row
        val sw = find(root) { it.isCheckable && it.isEnabled && !it.isChecked && (it.className?.contains("Switch") == true || it.className?.contains("CompoundButton") == true) }
        val row = find(root) { (it.text?.toString() == "Maga" || it.text?.toString() == "मगा") }?.let { var c: AccessibilityNodeInfo? = it; while (c != null && !c.isClickable) c = c.parent; c ?: it }
        val (n, hint) = when { sw != null -> sw to "यह बटन चालू कीजिए"; row != null -> row to "मगा पर दबाइए"; else -> return@Runnable }
        val r = Rect().also(n::getBoundsInScreen)
        pointer.pointAt(RectF(r), hint, orbLp?.let { it.x + it.width / 2f to it.y + it.height / 2f })
        pointed = n; pointedId = -2; pointedRect = r; pointedAt = SystemClock.uptimeMillis()
    }

    /** While onboarding, point at the right row and switch in Settings as each page appears. */
    fun guideSettings(on: Boolean) { Maga.guiding = on; if (!on && pointedId == -2) clearHighlight() }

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


    private var orbLp: LP? = null
    private var orbHiddenUntil = 0L
    private val prefs by lazy { getSharedPreferences("maga", 0) }

    @SuppressLint("ClickableViewAccessibility")
    fun syncOrb() {
        if (Maga.foreground && pointedId == -2) clearHighlight()   // the Settings guide arrow never follows her back into Maga
        if (Maga.foreground || SystemClock.uptimeMillis() < orbHiddenUntil) { orb?.let(wm::removeView); orb = null; orbLp = null; hideBubble.run(); return }
        if (orb != null) return
        val dm = resources.displayMetrics
        val size = (dm.density * 112).toInt()
        val lp = LP(size, size, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE or LP.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.START
            x = prefs.getInt("orb_x", dm.widthPixels - size).coerceIn(0, dm.widthPixels - size)   // a landscape snap (YouTube fullscreen) must not park it off-screen
            y = prefs.getInt("orb_y", (dm.heightPixels * 0.62f).toInt()).coerceIn(0, dm.heightPixels - size)
        }
        orbLp = lp
        orb = OrbView(this).also { v ->
            v.status = Maga.status.value
            val slop = android.view.ViewConfiguration.get(this).scaledTouchSlop
            var downX = 0f; var downY = 0f; var sx = 0; var sy = 0; var dragging = false; var longFired = false
            val longPress = Runnable {   // long-press: out of the way for 30 minutes
                longFired = true
                orbHiddenUntil = SystemClock.uptimeMillis() + 30 * 60_000L
                syncOrb()
                pointer.postDelayed({ syncOrb() }, 30 * 60_000L + 500)
            }
            v.setOnTouchListener { _, e ->
                when (e.actionMasked) {
                    android.view.MotionEvent.ACTION_DOWN -> {
                        downX = e.rawX; downY = e.rawY; sx = lp.x; sy = lp.y; dragging = false; longFired = false
                    }
                    android.view.MotionEvent.ACTION_MOVE -> {
                        val dx = e.rawX - downX; val dy = e.rawY - downY
                        if (!dragging && hypot(dx, dy) > slop) { dragging = true; v.removeCallbacks(longPress) }
                        if (dragging) { lp.x = sx + dx.toInt(); lp.y = sy + dy.toInt(); wm.updateViewLayout(v, lp) }
                    }
                    android.view.MotionEvent.ACTION_UP -> {
                        v.removeCallbacks(longPress)
                        when {
                            dragging -> snapOrb(v, lp)
                            !longFired -> { val started = Maga.press(); Maga.release(0, started) }   // tap: talk, or stop Maga
                        }
                    }
                    android.view.MotionEvent.ACTION_CANCEL -> v.removeCallbacks(longPress)
                }
                true
            }
        }
        if (!safeAdd(orb!!, lp)) { orb = null; orbLp = null; return }   // no live connection yet: the next sync retries
        if (Maga.status.value == "listening" && Maga.talking) caption(Maga.listeningTag(), unsolicited = true)
    }

    /** On release the orb glides to the nearest side edge and stays inside the screen; the spot is remembered. */
    override fun onConfigurationChanged(c: android.content.res.Configuration) {   // rotation: keep the orb on screen
        super.onConfigurationChanged(c)
        val v = orb ?: return; val lp = orbLp ?: return; val dm = resources.displayMetrics
        lp.x = lp.x.coerceIn(0, dm.widthPixels - lp.width); lp.y = lp.y.coerceIn(0, dm.heightPixels - lp.height)
        runCatching { wm.updateViewLayout(v, lp) }
    }

    private fun snapOrb(v: View, lp: LP) {
        val dm = resources.displayMetrics
        val toX = if (lp.x + lp.width / 2 < dm.widthPixels / 2) 0 else dm.widthPixels - lp.width
        lp.y = lp.y.coerceIn((dm.density * 48).toInt(), dm.heightPixels - lp.height - (dm.density * 48).toInt())
        val fromX = lp.x
        android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 220; interpolator = android.view.animation.DecelerateInterpolator()
            addUpdateListener { a -> if (orb === v) { lp.x = (fromX + (toX - fromX) * (a.animatedValue as Float)).toInt(); wm.updateViewLayout(v, lp) } }
            doOnEndCompat { prefs.edit().putInt("orb_x", lp.x).putInt("orb_y", lp.y).apply() }
            start()
        }
    }

    private fun android.animation.ValueAnimator.doOnEndCompat(f: () -> Unit) = addListener(object : android.animation.AnimatorListenerAdapter() {
        override fun onAnimationEnd(animation: android.animation.Animator) = f()
    })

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
            setTextColor(0xFF0F2418.toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = d * 20
                if (primary) setColor(0xFF7CC242.toInt()) else { setColor(0xFFFFFFFF.toInt()); setStroke((d * 2).toInt(), 0xFFE1EADB.toInt()) }
            }
            var down = 0L
            setOnTouchListener { _, e ->   // a real press only: held >= 80 ms (stray contact is shorter); Maga.answer also checks the 1.2 s grace
                when (e.actionMasked) {
                    android.view.MotionEvent.ACTION_DOWN -> down = e.eventTime
                    android.view.MotionEvent.ACTION_UP -> if (e.eventTime - down >= 80) Maga.answer(a, yes, "overlay")
                }
                true
            }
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
                addView(text(a.item.ifBlank { a.question }, 36f, 0xFF0F2418.toInt(), bold = true))
                if (a.item.isNotBlank()) addView(text(a.question, 24f, 0xFF0F2418.toInt()))
            } else addView(text(a.question, 30f, 0xFF0F2418.toInt()))
            addView(btn(yes, true, true))
            addView(btn(no, false, false))
        }
        safeAdd(askView!!, LP(LP.MATCH_PARENT, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.BOTTOM })
    }

    private var bannerView: TextView? = null

    /** The family-task banner across the top of whatever app is running the task; null removes it. */
    fun banner(text: String?) {
        if (text == null || Maga.foreground) { bannerView?.let { runCatching { wm.removeView(it) } }; bannerView = null; if (text == null) return }
        if (Maga.foreground) return
        val d = resources.displayMetrics.density
        val v = bannerView ?: TextView(this).apply {
            textSize = 22f; setTextColor(0xFF0F2418.toInt()); typeface = resources.getFont(R.font.mukta_semibold); maxLines = 2
            setPadding((d * 20).toInt(), (d * 14).toInt(), (d * 20).toInt(), (d * 14).toInt())
            background = android.graphics.drawable.GradientDrawable().apply { setColor(0xFFFFFFFF.toInt()); cornerRadius = d * 18; setStroke((d * 3).toInt(), 0xFF7CC242.toInt()) }
            safeAdd(this, LP(resources.displayMetrics.widthPixels - (d * 32).toInt(), LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY,
                LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT).apply { gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL; y = (d * 40).toInt() })
            bannerView = this
        }
        v.text = text
    }

    /** "✓ लिख लिया" over whatever app she's in, gone after 1.5 s. */
    fun ack(text: String) {
        val d = resources.displayMetrics.density
        val v = TextView(this).apply {
            this.text = text; textSize = 28f; setTextColor(0xFF3F8F2F.toInt()); typeface = resources.getFont(R.font.mukta_bold)
            gravity = Gravity.CENTER; setPadding((d * 28).toInt(), (d * 18).toInt(), (d * 28).toInt(), (d * 18).toInt())
            background = android.graphics.drawable.GradientDrawable().apply { setColor(0xFFFFFFFF.toInt()); cornerRadius = d * 22; setStroke((d * 3).toInt(), 0xFF3F8F2F.toInt()) }
        }
        safeAdd(v, LP(LP.WRAP_CONTENT, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL; y = (d * 220).toInt() })
        v.postDelayed({ runCatching { wm.removeView(v) } }, 1500)
    }

    fun hideAsk() { askView?.let(wm::removeView); askView = null; orb?.visibility = View.VISIBLE }

    // ---- captions over other apps: what Maga is saying, in a bubble above the orb ----

    private var bubble: TextView? = null
    private val hideBubble = Runnable { bubble?.let(wm::removeView); bubble = null }

    /**
     * Captions beside the orb: Maga's words while speaking, and while listening a "सुन रहा हूँ…" tag, then her own
     * words. Over YouTube only guardian warnings and her own talking show; while a ring is up the hint carries the step.
     */
    fun caption(text: String, unsolicited: Boolean) {
        bubble?.removeCallbacks(hideBubble)
        val overVideo = rootInActiveWindow?.packageName == "com.google.android.youtube" && !unsolicited
        if (Maga.foreground || text.isBlank() || pointed != null || overVideo || orb == null) return hideBubble.run()
        val d = resources.displayMetrics.density
        val w = resources.displayMetrics.widthPixels - (d * 32).toInt()
        val b = bubble ?: TextView(this).apply {
            textSize = 24f; setTextColor(0xFF0F2418.toInt()); maxLines = 4; typeface = resources.getFont(R.font.mukta_medium)
            setPadding((d * 18).toInt(), (d * 14).toInt(), (d * 18).toInt(), (d * 14).toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                setColor(0xFFF7FAF4.toInt()); cornerRadius = d * 22; setStroke((d * 3).toInt(), 0xFF7CC242.toInt())
            }
            safeAdd(this, LP(w, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY,
                LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT).apply { gravity = Gravity.TOP or Gravity.START; x = (d * 16).toInt() })
            bubble = this
        }
        b.text = text
        // sit right above the orb (or below it when the orb is high up)
        b.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.UNSPECIFIED)
        (b.layoutParams as? LP)?.let { lp ->
            val o = orbLp ?: return@let
            lp.y = if (o.y > resources.displayMetrics.heightPixels / 3) o.y - b.measuredHeight + (d * 8).toInt() else o.y + o.height - (d * 8).toInt()
            wm.updateViewLayout(b, lp)
        }
        b.postDelayed(hideBubble, if (Maga.status.value == "listening") 15_000 else 9000)
    }

    /** Status changes drive the orb, and while she's talking the bubble says the orb is listening. */
    fun onStatus(s: String) {
        orb?.let { (it as? OrbView)?.status = s }
        if (s == "listening" && Maga.talking) caption(Maga.listeningTag(), unsolicited = true)
        if (s == "thinking") caption(Maga.thinkingLine(), unsolicited = true)
        if (s == "acting") caption(statusLabel("acting", Maga.lang.value.startsWith("en")), unsolicited = true)
        orb?.invalidate()
    }
}

/** Labels match after normalising case and spaces; a label cut at 80 chars matches its full text. */
fun sameLabel(a: String, b: String): Boolean {
    fun norm(x: String) = x.lowercase().replace(Regex("\\s+"), " ").trim()
    val x = norm(a); val y = norm(b)
    if (x.isEmpty() || y.isEmpty()) return x == y
    return x == y || (x.length >= 12 && y.startsWith(x)) || (y.length >= 12 && x.startsWith(y))
}

/** Uber's product list: the drop is set and rides are offered. */
val UBER_PRODUCTS = Regex("choose a ride|(₹\\s?\\d).*(auto|go|moto|premier|xl|sedan|bike|cab|uberx|intercity)|(auto|go|moto|premier|xl|sedan|bike|cab|uberx|intercity).*₹\\s?\\d", RegexOption.IGNORE_CASE)

/**
 * Is a Geocoder result the place she asked for? It must contain most of the name's words (the part before the first
 * comma), and the place word (mall, temple, hospital…) whenever the name has one: 'Phoenix Mall' is not 'Meenakshi
 * Sky Lounge, Phoenix…'.
 */
fun goodMatch(query: String, address: String): Boolean {
    val kinds = setOf("mall", "temple", "mandir", "hospital", "station", "airport", "market", "park", "school", "college",
        "church", "mosque", "masjid", "gurudwara", "bank", "clinic", "hotel", "university", "stadium", "museum", "lake")
    val stop = setOf("the", "of", "and", "near", "sri", "shri", "new", "old", "road", "rd")
    val words = query.substringBefore(',').lowercase().split(Regex("[^\\p{L}\\p{N}]+")).filter { it.length >= 3 && it !in stop }
    if (words.isEmpty()) return true
    val a = address.lowercase()
    if (words.any { it in kinds && it !in a }) return false
    return words.count { it in a } >= maxOf(1, Math.ceil(words.size * 0.6).toInt())
}

/** YouTube's skip-ad button, in English or Hindi (not "Skip intro" or a video title that starts with Skip). */
val SKIP_LABEL = Regex("^\\s*(skip( ads?)?|विज्ञापन छोड़ें)\\s*$", RegexOption.IGNORE_CASE)

/** A YouTube search result that is a real video (its description carries a duration or "play video"). */
val VIDEO_RESULT = Regex("play video|वीडियो चलाएं|\\d+\\s*(minutes?|seconds?|hours?|मिनट|सेकंड|घंटे)", RegexOption.IGNORE_CASE)
/** Ads and Shorts, which aren't what she asked for. */
val NOT_VIDEO = Regex("shorts|sponsored|\\bad\\b|विज्ञापन|प्रायोजित", RegexOption.IGNORE_CASE)

/** Status colours shared by the in-app button and the floating orb. */
fun statusColor(s: String): Int = when (s) {
    "thinking", "acting" -> 0xFF0F2418.toInt()   // indigo: working on it
    "speaking" -> 0xFF3F8F2F.toInt()             // tulsi
    else -> 0xFF7CC242.toInt()                   // marigold: idle and listening
}

/**
 * The living orb (DECISIONS 55). Marigold, and its state is unmistakable: idle is small with a soft glow, listening
 * grows with a live mic-level ring, thinking turns a slow indigo arc, speaking pulses with Maga's actual output level.
 * The size eases toward each state's target every frame, so changes feel alive rather than jumpy.
 */
private class OrbView(ctx: Context) : View(ctx) {
    var status = "idle"
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)
    private var k = 0.54f          // core radius / half-size: ~64 dp across in a 112 dp window (rings need the room)
    private var lvl = 0f; private var out = 0f
    private var shown = "idle"; private var changedAt = 0L; private var fromColor = 0xFF7CC242.toInt()
    private val argb = android.animation.ArgbEvaluator()
    private val still = !android.animation.ValueAnimator.areAnimatorsEnabled()   // system reduce-motion: hold still

    private fun coreColor(s: String) = when (s) { "listening" -> 0xFF8FD14F.toInt(); "offline" -> 0xFFB4BDB0.toInt(); else -> 0xFF7CC242.toInt() }

    override fun onDraw(c: Canvas) {
        val half = width / 2f
        val now = SystemClock.uptimeMillis()
        val t = if (still) 0.25f else now / 1000f
        val st = if (!Maga.connected.value) "offline" else status
        if (st != shown) { fromColor = argb.evaluate(((now - changedAt) / 250f).coerceIn(0f, 1f), fromColor, coreColor(shown)) as Int; shown = st; changedAt = now }
        val col = argb.evaluate(((now - changedAt) / 250f).coerceIn(0f, 1f), fromColor, coreColor(st)) as Int
        lvl += (Maga.level.value - lvl) * 0.35f
        out += (Maga.outLevel.value - out) * 0.35f
        val target = when (st) { "listening" -> 0.6f; "speaking" -> 0.55f + out * 0.1f; "offline" -> 0.5f; else -> 0.54f }
        k += (target - k) * 0.2f
        val r = half * k
        p.style = Paint.Style.FILL; p.shader = null
        when (st) {
            "listening" -> for (i in 0..2) {   // rings pulsing outward, wider when she's louder
                val q = ((t * 0.8f) + i / 3f) % 1f
                p.style = Paint.Style.STROKE; p.strokeWidth = half * 0.05f; p.color = 0xFF8FD14F.toInt(); p.alpha = ((1 - q) * 200).toInt()
                c.drawCircle(half, half, (r * (1.05f + q * (0.35f + lvl * 0.4f))).coerceAtMost(half - p.strokeWidth), p)
            }
            "thinking" -> {   // a gentle turning shimmer
                p.color = 0xFF7CC242.toInt(); p.alpha = 60; c.drawCircle(half, half, r * 1.35f, p)
                p.style = Paint.Style.STROKE; p.strokeWidth = half * 0.08f; p.strokeCap = Paint.Cap.ROUND
                c.save(); c.rotate((t * 150f) % 360f, half, half)
                p.shader = android.graphics.SweepGradient(half, half, intArrayOf(0x007CC242, 0xFF7CC242.toInt(), Color.WHITE, 0x007CC242), floatArrayOf(0f, 0.25f, 0.32f, 0.5f))
                c.drawCircle(half, half, r * 1.25f, p); p.shader = null; c.restore()
            }
            "speaking" -> { p.color = 0xFF7CC242.toInt(); p.alpha = (60 + out * 140).toInt(); c.drawCircle(half, half, r * (1.15f + out * 0.45f), p) }
            "acting" -> {   // a steady ring with a small progress arc moving round it
                p.style = Paint.Style.STROKE; p.strokeWidth = half * 0.06f; p.color = 0xFF7CC242.toInt(); p.alpha = 160
                c.drawCircle(half, half, r * 1.25f, p)
                p.color = 0xFF0F2418.toInt(); p.alpha = 220; p.strokeCap = Paint.Cap.ROUND
                val a = (t * 120f) % 360f
                c.drawArc(half - r * 1.25f, half - r * 1.25f, half + r * 1.25f, half + r * 1.25f, a, 50f, false, p)
            }
            "offline" -> {}
            else -> {   // idle: a slow 4 s breathing glow, low intensity
                val b = (sin(t * 2 * PI.toFloat() / 4f) + 1) / 2
                p.color = 0xFF7CC242.toInt(); p.alpha = (40 + 40 * b).toInt(); c.drawCircle(half, half, r * (1.14f + 0.1f * b), p)
            }
        }
        p.style = Paint.Style.FILL; p.color = col; p.alpha = 255; c.drawCircle(half, half, r, p)
        p.color = Color.WHITE; p.style = Paint.Style.STROKE; p.strokeWidth = half * 0.04f; c.drawCircle(half, half, r, p)
        if (st == "speaking") {   // three bars that move with Maga's voice
            p.style = Paint.Style.FILL; p.color = 0xFF0F2418.toInt()
            for (i in -1..1) {
                val h = r * (0.25f + out * (0.55f + 0.25f * sin(t * 9f + i * 1.7f).coerceAtLeast(0f)))
                val x = half + i * r * 0.32f
                c.drawRoundRect(x - r * 0.09f, half - h, x + r * 0.09f, half + h, r * 0.09f, r * 0.09f, p)
            }
        } else drawMic(c, half, half, r * 0.75f, p, if (st == "thinking" || st == "acting" || st == "offline") 0x730F2418 else 0xFF0F2418.toInt())
        // with reduce-motion on, redraw only while a colour change is easing in
        if (!still || now - changedAt < 300) postInvalidateOnAnimation()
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

    private val accent = 0xFF7CC242.toInt()   // apple green, with a dark outline so it reads on light and dark apps
    private val ink = 0xFF0F2418.toInt()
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
