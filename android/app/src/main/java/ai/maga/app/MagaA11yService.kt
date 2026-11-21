package ai.maga.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.RectF
import android.os.Bundle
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
    private var pointedId = -1
    private var pointedAt = 0L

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

    override fun onAccessibilityEvent(e: AccessibilityEvent) {
        if (pointedId < 0 || e.packageName == packageName) return
        if (SystemClock.uptimeMillis() - pointedAt < 700) return
        if (e.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED || e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            // she did the step (or the screen moved on): drop the pointer and tell the brain
            Maga.send(Maga.frame("ui_event").put("event", if (e.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED) "tapped" else "screen_changed")
                .put("node_id", pointedId).put("app", e.packageName?.toString() ?: ""))
            clearHighlight()
        }
    }

    // ---- read_screen -----------------------------------------------------------------------

    fun sendScreen(id: String) {
        val (app, arr) = dump()
        Maga.send(Maga.frame("screen").put("id", id).put("app", app).put("nodes", arr))
    }

    private fun dump(): Pair<String, JSONArray> {
        val out = mutableListOf<AccessibilityNodeInfo>()
        val arr = JSONArray()
        val r = Rect()
        fun walk(n: AccessibilityNodeInfo) {
            if (!n.isVisibleToUser) return
            val text = n.text?.toString()?.take(80)
            val desc = n.contentDescription?.toString()?.take(80)
            if (n.isClickable || n.isEditable || n.isScrollable || !text.isNullOrBlank() || !desc.isNullOrBlank()) {
                n.getBoundsInScreen(r)
                arr.put(JSONObject().put("id", out.size).put("text", text ?: "").put("desc", desc ?: "")
                    .put("cls", n.className?.toString()?.substringAfterLast('.') ?: "")
                    .put("bounds", JSONArray(listOf(r.left, r.top, r.right, r.bottom)))
                    .put("clickable", n.isClickable).apply {
                        if (n.isEditable) put("edit", true)
                        if (n.isScrollable) put("scroll", true)
                        n.viewIdResourceName?.let { put("rid", it.substringAfter('/')) }
                    })
                out += n
            }
            for (i in 0 until n.childCount) n.getChild(i)?.let(::walk)
        }
        val wins = windows.filter { it.type == AccessibilityWindowInfo.TYPE_APPLICATION || it.type == AccessibilityWindowInfo.TYPE_SYSTEM }
        wins.mapNotNull { it.root }.forEach(::walk)
        nodes = out
        return (rootInActiveWindow?.packageName?.toString() ?: "") to arr
    }

    private fun node(id: Int): AccessibilityNodeInfo? {
        if (nodes.isEmpty()) dump()
        return nodes.getOrNull(id)?.takeIf { it.refresh() }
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

    // ---- highlight (the Clicky pointer) ------------------------------------------------------

    fun highlight(id: Int, hint: String): Boolean {
        val n = node(id) ?: return false
        val r = Rect().also(n::getBoundsInScreen)
        pointer.pointAt(RectF(r), hint)
        pointedId = id; pointedAt = SystemClock.uptimeMillis()
        return true
    }

    fun clearHighlight() { pointedId = -1; pointer.clear() }

    // ---- floating talk orb + confirm card (touchable, only while our app is in the background) ----

    fun onStatus(s: String) { orb?.status = s; orb?.invalidate() }

    fun syncOrb() {
        if (Maga.foreground) { orb?.let(wm::removeView); orb = null; return }
        if (orb != null) return
        orb = OrbView(this).also {
            it.status = Maga.status.value
            it.setOnClickListener { Maga.tap() }
            val px = (resources.displayMetrics.density * 84).toInt()
            wm.addView(it, LP(px, px, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT).apply {
                gravity = Gravity.BOTTOM or Gravity.END; x = px / 4; y = px * 2
            })
        }
    }

    @SuppressLint("SetTextI18n")
    fun showAsk(a: Ask) {
        hideAsk()
        val d = resources.displayMetrics.density
        fun btn(label: String, color: Int, yes: Boolean) = Button(this).apply {
            text = label; textSize = 30f; setTextColor(Color.WHITE); setBackgroundColor(color)
            setOnClickListener { Maga.answer(a, yes) }
            layoutParams = LinearLayout.LayoutParams(0, (d * 84).toInt(), 1f).apply { setMargins((d * 8).toInt(), 0, (d * 8).toInt(), 0) }
        }
        askView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xF2FFF8EE.toInt())
            setPadding((d * 20).toInt(), (d * 24).toInt(), (d * 20).toInt(), (d * 24).toInt())
            addView(TextView(context).apply { text = a.question; textSize = 28f; setTextColor(0xFF1B1B1B.toInt()); setPadding(0, 0, 0, (d * 20).toInt()) })
            addView(LinearLayout(context).apply {
                addView(btn("हाँ  Yes", 0xFF2E7D32.toInt(), true))
                addView(btn("नहीं  No", 0xFFC62828.toInt(), false))
            })
        }
        wm.addView(askView, LP(LP.MATCH_PARENT, LP.WRAP_CONTENT, LP.TYPE_ACCESSIBILITY_OVERLAY, LP.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.BOTTOM })
    }

    fun hideAsk() { askView?.let(wm::removeView); askView = null }
}

/** Status colours shared by the in-app button and the floating orb. */
fun statusColor(s: String): Int = when (s) {
    "listening" -> 0xFF2E7D32.toInt()
    "thinking" -> 0xFFF9A825.toInt()
    "speaking" -> 0xFF1565C0.toInt()
    "acting" -> 0xFF6A1B9A.toInt()
    else -> 0xFFE8590C.toInt()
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
        drawMic(c, r, r, r * 0.5f, p)
        if (status != "idle") postInvalidateOnAnimation()
    }
}

/** A simple microphone glyph centred at (cx, cy), `s` tall. */
fun drawMic(c: Canvas, cx: Float, cy: Float, s: Float, p: Paint) {
    p.color = Color.WHITE
    p.style = Paint.Style.FILL
    c.drawRoundRect(cx - s * 0.18f, cy - s * 0.5f, cx + s * 0.18f, cy + s * 0.12f, s * 0.18f, s * 0.18f, p)
    p.style = Paint.Style.STROKE; p.strokeWidth = s * 0.08f; p.strokeCap = Paint.Cap.ROUND
    c.drawArc(cx - s * 0.32f, cy - s * 0.3f, cx + s * 0.32f, cy + s * 0.3f, 0f, 180f, false, p)
    c.drawLine(cx, cy + s * 0.3f, cx, cy + s * 0.48f, p)
    c.drawLine(cx - s * 0.18f, cy + s * 0.48f, cx + s * 0.18f, cy + s * 0.48f, p)
}

/**
 * The pointer: an arrow that flies on a curved path from wherever it last was to the target,
 * then bobs toward it, with a pulsing ring, a ripple, a soft spotlight and the hint in a speech bubble.
 * Everything is a function of time since the last pointAt(), so there are no animator objects to manage.
 */
private class PointerView(ctx: Context) : View(ctx) {
    private val d = ctx.resources.displayMetrics.density
    private var target: RectF? = null
    private var hint = ""
    private var t0 = 0L
    private var fromX = -1f; private var fromY = -1f   // where the flight starts
    private var curX = -1f; private var curY = -1f     // last drawn arrow tip
    private var flightMs = 600f
    private var layout: StaticLayout? = null

    private val accent = 0xFFFFB300.toInt()   // amber: visible on light and dark apps
    private val ink = 0xFF1B1B1B.toInt()
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeJoin = Paint.Join.ROUND }
    private val text = TextPaint(Paint.ANTI_ALIAS_FLAG).apply { textSize = 24 * d; color = ink; isFakeBoldText = true }
    private val dim = Path()

    fun pointAt(r: RectF, h: String) {
        if (curX < 0) { fromX = width / 2f; fromY = height * 0.92f } else { fromX = curX; fromY = curY }
        target = RectF(r).apply { inset(-10 * d, -10 * d) }
        hint = h
        val w = (width * 0.82f).toInt()
        layout = if (h.isBlank()) null else StaticLayout.Builder.obtain(h, 0, h.length, text, w).setAlignment(Layout.Alignment.ALIGN_CENTER).build()
        val (ax, ay) = anchor()
        flightMs = (380 + hypot(ax - fromX, ay - fromY) / d * 0.6f).coerceIn(450f, 950f)
        t0 = SystemClock.uptimeMillis()
        invalidate()
    }

    fun clear() { target = null; invalidate() }

    /** The arrow tip sits just outside the ring, on the side with more room. */
    private fun below(): Boolean = target!!.centerY() < height * 0.5f
    private fun anchor(): Pair<Float, Float> {
        val r = target!!
        return r.centerX() to if (below()) r.bottom + 6 * d else r.top - 6 * d
    }

    override fun onDraw(c: Canvas) {
        val r = target ?: return
        val now = SystemClock.uptimeMillis() - t0
        val f = (now / flightMs).coerceIn(0f, 1f)
        val e = if (f < 0.5f) 4 * f * f * f else 1 - (-2 * f + 2).let { it * it * it } / 2   // easeInOutCubic
        val arrived = ((now - flightMs) / 250f).coerceIn(0f, 1f)                            // 0..1 after landing
        val (ax, ay) = anchor()
        val dn = if (below()) 1f else -1f   // arrow points up (-1) when it sits below the target... see below
        val sec = now / 1000f

        // spotlight: dim everything except the target
        val ring = (now - flightMs * 0.6f).coerceAtLeast(0f) / 300f
        val ra = ring.coerceIn(0f, 1f)
        dim.reset(); dim.fillType = Path.FillType.EVEN_ODD
        dim.addRect(0f, 0f, width.toFloat(), height.toFloat(), Path.Direction.CW)
        dim.addRoundRect(r, 24 * d, 24 * d, Path.Direction.CW)
        fill.color = Color.BLACK; fill.alpha = (110 * ra).toInt()
        c.drawPath(dim, fill)

        // ring, pulsing, with a ripple that keeps going out
        if (ra > 0f) {
            val pulse = (sin(sec * 2 * PI.toFloat() * 1.1f) + 1) / 2 * 5 * d
            val rr = RectF(r).apply { inset(-pulse, -pulse) }
            stroke.strokeWidth = 12 * d; stroke.color = ink; stroke.alpha = (140 * ra).toInt()
            c.drawRoundRect(rr, 24 * d, 24 * d, stroke)
            stroke.strokeWidth = 6 * d; stroke.color = accent; stroke.alpha = (255 * ra).toInt()
            c.drawRoundRect(rr, 24 * d, 24 * d, stroke)
            val rp = (sec % 1.3f) / 1.3f
            val rip = RectF(r).apply { inset(-rp * 28 * d, -rp * 28 * d) }
            stroke.strokeWidth = 4 * d; stroke.alpha = (200 * (1 - rp) * ra).toInt()
            c.drawRoundRect(rip, 30 * d, 30 * d, stroke)
        }

        // arrow: flies on a quadratic curve (control point bowed sideways), then bobs toward the target
        val mx = (fromX + ax) / 2; val my = (fromY + ay) / 2
        val dist = hypot(ax - fromX, ay - fromY)
        val cx = mx + (if (ax > fromX) -1 else 1) * dist * 0.25f; val cy = my - dist * 0.1f
        var x = (1 - e) * (1 - e) * fromX + 2 * (1 - e) * e * cx + e * e * ax
        var y = (1 - e) * (1 - e) * fromY + 2 * (1 - e) * e * cy + e * e * ay
        val bob = arrived * (sin(sec * 2 * PI.toFloat() * 1.4f) + 1) / 2 * 12 * d
        // direction the arrow points: toward the target centre while flying, straight at it once landed
        val ang = atan2(r.centerY() - y, r.centerX() - x) * (1 - arrived) + atan2(-dn, 0f) * arrived
        x += cos(ang) * -bob; y += sin(ang) * -bob
        curX = x; curY = y
        val scale = 1f + 0.3f * sin(PI.toFloat() * f)
        drawArrow(c, x, y, ang, 46 * d * scale)

        // hint bubble, past the arrow's tail
        layout?.let { l ->
            val pad = 16 * d
            val bw = l.width.toFloat().coerceAtMost(maxLine(l)) + 2 * pad; val bh = l.height + 2 * pad
            val tail = 64 * d
            val by = if (below()) ay + tail + bob else ay - tail - bh - bob
            val bx = (r.centerX() - bw / 2).coerceIn(12 * d, width - bw - 12 * d)
            val a = (if (arrived > 0f) arrived else (f - 0.7f).coerceAtLeast(0f) / 0.3f).coerceIn(0f, 1f)
            fill.color = Color.WHITE; fill.alpha = (250 * a).toInt()
            stroke.strokeWidth = 4 * d; stroke.color = accent; stroke.alpha = (255 * a).toInt()
            val box = RectF(bx, by.coerceIn(12 * d, height - bh - 12 * d), bx + bw, 0f).apply { bottom = top + bh }
            c.drawRoundRect(box, 20 * d, 20 * d, fill); c.drawRoundRect(box, 20 * d, 20 * d, stroke)
            c.save(); c.translate(box.centerX() - l.width / 2f, box.top + pad)
            text.alpha = (255 * a).toInt(); l.draw(c); c.restore()
        }
        postInvalidateOnAnimation()
    }

    private fun maxLine(l: StaticLayout): Float { var m = 0f; for (i in 0 until l.lineCount) m = max(m, l.getLineWidth(i)); return min(m, l.width.toFloat()) }

    /** A fat arrow whose tip is at (x, y), pointing along `ang`. */
    private fun drawArrow(c: Canvas, x: Float, y: Float, ang: Float, s: Float) {
        c.save(); c.translate(x, y); c.rotate(Math.toDegrees(ang.toDouble()).toFloat())
        val p = Path().apply {
            moveTo(0f, 0f); lineTo(-s * 0.62f, -s * 0.5f); lineTo(-s * 0.62f, -s * 0.2f); lineTo(-s * 1.35f, -s * 0.2f)
            lineTo(-s * 1.35f, s * 0.2f); lineTo(-s * 0.62f, s * 0.2f); lineTo(-s * 0.62f, s * 0.5f); close()
        }
        fill.color = accent; fill.alpha = 255; c.drawPath(p, fill)
        stroke.strokeWidth = 3.5f * d; stroke.color = ink; stroke.alpha = 230; c.drawPath(p, stroke)
        c.restore()
    }
}
