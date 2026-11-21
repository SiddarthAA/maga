# Phone agents and the action layer: research for Maga

Researched 2026-11-21. Every claim links to a primary source. **Measured** means we ran it ourselves from this laptop (scripts in the scratchpad, numbers below). Everything else comes from a source, and some of it is marked *unverified*.

## TL;DR: what to build

1. **Intents first, accessibility for the last mile.** Every demo journey starts with a deterministic intent or deep link (call, YouTube, WhatsApp, Maps, Uber, camera). An AccessibilityService only does the last tap or two (play the first result, press Send). No open-source agent can be dropped in: they all run their brain on a host over adb, and the closest on-device one (Mobilerun Portal) is AGPL.
2. **One AccessibilityService (`MagaA11yService`) does four jobs.** It reads the UI tree, acts (`performAction` first, then `dispatchGesture`), draws the instruct-mode highlight in a `TYPE_ACCESSIBILITY_OVERLAY` window (no overlay permission needed), and is our licence to start activities from the background.
3. **The auto-mode loop lives on the Python backend; the phone just executes.** The phone sends an observation (a compact text tree, plus a screenshot only when needed). The server calls Claude **Haiku 5.5**, which returns one action as JSON, and the phone runs it. Measured **1.58 s p50 per step** (Sonnet 5.5: 2.01 s). Budget: 12 steps.
4. **The confirmation gate is deterministic first, then the LLM's own flag.** Checks: payment or banking package, a secure window, keyword or `₹` on the target node, a password field, or `risk != none` from the model. Any hit means: highlight the button, speak, then she taps it herself or says "haan". Never automate UPI PIN screens.
5. **Guardian** = NotificationListener (WhatsApp and SMS) → on-device regex rules (instant) → Haiku classification (JSON) → spoken warning plus family alert. The killer beat: an OTP arrives *during a call with an unknown number*. Equal AI has **no public scam or caller-ID API**.
6. **Voice:** a microphone foreground service started from the UI (it can't start from the background or at boot), **sherpa-onnx** keyword spotting for "Hey Maga" (no training needed), and Silero VAD. **Porcupine is dead for us**: its free tier was shut off on 2026-06-30.
7. **Install by adb or Android Studio, never by APK file.** That avoids Restricted Settings, and the accessibility and notification grants become one-line adb commands.

---

## 1. Open-source phone agents compared

AndroidWorld (AW) scores are self-reported on the [official leaderboard sheet](https://docs.google.com/spreadsheets/d/1cchzP9dlTZ3WXQTfYNhh3avxoLipqHN75v1Tb86uhHo/edit?gid=0#gid=0). The sheet was archived in Nov 2026 as "saturated", so the scores no longer tell the top agents apart. Stars, licence and last push are from `gh api` today.

| Project | Perception | How it acts | Benchmark | Latency | Licence, last push | What we reuse |
|---|---|---|---|---|---|---|
| [Mobilerun](https://github.com/droidrun/mobilerun) (formerly DroidRun, 10.1k★) | A11y tree from the Portal app; screenshots optional | Portal app (a11y plus its own IME) or adb; the brain runs in Python on a host | AW 100% (GPT-6 Astra), earlier 91.4% ([method](https://mobilerun.ai/benchmark/method/)) | n/r | MIT, 2026-11-18 | Copy its prompt format for elements ([indexed_formatter.py](https://github.com/droidrun/mobilerun/blob/main/mobilerun/tools/formatters/indexed_formatter.py)) and its action vocabulary ([actions.py](https://github.com/droidrun/mobilerun/blob/main/mobilerun/agent/utils/actions.py)) |
| [Mobilerun Portal](https://github.com/droidrun/mobilerun-portal) (417★) | Kotlin AccessibilityService: tree JSON, overlay of indexed boxes, screenshots | `dispatchGesture`, global actions, custom IME; exposed over a ContentProvider, HTTP or WS | n/a | n/a | **AGPL-3.0** ([LICENSE](https://github.com/droidrun/mobilerun-portal/blob/main/LICENSE)), 2026-11-08 | **Pattern only, don't copy code.** Its config and overlay are what we rebuild (see §3) |
| [mobile-use](https://github.com/minitap-ai/mobile-use) (minitap, 3.4k★) | Screenshot plus UI hierarchy | UIAutomator2 or adb from a host | AW 100% pass@3 ([paper](https://arxiv.org/html/2602.07787)) | **281 s per task median** | Apache-2.0, 2026-11-15 | The paper's lesson: put the strong model in the planner ("cortex"). It also uses verifier gates before deletes |
| [Google Artemis](https://github.com/google/artemis) (17.8k★) | A11y hierarchy, OCR and vision | adb from a host | AW 99.1% (sheet) | **3–5 s per step** (Flash), 15–40 s (Pro) ([README](https://github.com/google/artemis)) | Apache-2.0, 2026-10-01 | One model that observes and acts in a single loop. Locates elements from the tree first and falls back to coordinates |
| [Mobile-Agent v2/E/v3](https://github.com/X-PLUG/MobileAgent) (9.4k★) | Screenshot plus OCR and icon detection (v2/E); screenshot only with GUI-Owl (v3) | adb plus ADB Keyboard | v3 with GUI-Owl-32B: AW 73.3% ([arXiv](https://arxiv.org/abs/2602.16855)) | E: 27–41 s per operation ([paper](https://arxiv.org/html/2501.11733)) | MIT, 2026-11-03 | The "Shortcuts" idea, which for us means deep-link macros. Too slow to run |
| [AppAgent](https://github.com/TencentQQGYLab/AppAgent) (6.9k★) | Screenshot with numbered tags drawn from the XML dump | adb | 50 tasks ([arXiv](https://arxiv.org/abs/2312.13771)) | n/r | MIT, stale (2025-03) | Numbered labels on elements (set-of-marks) only |
| [AutoDroid](https://github.com/MobileLLM/AutoDroid) (509★) | View hierarchy turned into text | adb | 71.3% on its own benchmark ([arXiv](https://arxiv.org/abs/2308.15272)) | n/r | MIT, stale (2024-03) | Nothing |
| [Android Computer Control](https://developer.android.com/ai/computer-control) | Screenshots on a background virtual display | Injected input events | n/a | n/a | Privileged `ACCESS_COMPUTER_CONTROL`, **OEM-preloaded assistants only**, preview | Can't use it. Copy its "hand over control … for transaction confirmation" step for our gate |
| Closed-source points of reference | Tree plus screenshot | n/a | Qalion on **Claude Haiku 5.5: AW 99.1%**; Gemini 2.5 Computer Use: 69.7% (sheet) | n/a | Closed | Evidence that Haiku 5.5 is strong enough to be the per-step model |

**What the table says:**
- The top AW entries combine the tree and a screenshot.
- Every open agent drives the phone over adb from a computer.
- **None of them has a human confirmation gate.** Mobilerun's manager prompt even says "act as though you are the user" ([system.jinja2](https://github.com/droidrun/mobilerun/blob/main/mobilerun/config/prompts/manager/system.jinja2)).

So we take their *formats* and build an on-device executor plus our own gate.

**Measured on our Bedrock account** ([script](#appendix-measurements)): one agent step is a YouTube results screen as a 31-node text tree (~1.9k input tokens), forced to one `act` tool call, 5 runs.

| Model | p50 | min–max | Picked the right node | Flagged pay/book as critical |
|---|---|---|---|---|
| `us.anthropic.claude-haiku-5-5` | **1.58 s** | 1.38–2.11 s | 5/5 | 6/6 (Ola "Book Mini", GPay "Pay") |
| Haiku 5.5 plus a 540×1200 screenshot | 1.87 s | 1.74–2.51 s | 5/5 | n/a |
| `us.anthropic.claude-sonnet-5-5` | 2.01 s | 1.80–3.32 s | 5/5 | n/a |

Gotcha: **Sonnet 5.5 on Bedrock rejects `toolChoice` of `tool` or `any`** ("not supported for this model"). Use `auto` with Sonnet, or Haiku when we must force a tool call. Tell `lead`, because this affects `LLMProvider`.

---

## 2. Recommended action architecture

```
voice/LLM tool call ──► ActionRouter (Kotlin)
   ├─ deterministic tools ──► Intent/deep link (§4)  ──► done (≈100 ms)
   │      call_contact, play_youtube, open_album, take_photo, navigate, book_cab, whatsapp_message, set_alarm
   └─ ui_task(goal) / last-mile ──► Auto-mode loop (server-side brain, phone executes via MagaA11yService)
                                     └─ every action passes the Confirmation Gate
instruct(goal) ──► same perception, the LLM returns {say, index}; the overlay highlights; she taps
Guardian ──► NotificationListener → rules → LLM → speak + family alert
```

### 2.1 Routing: which actions use intents and which use accessibility

| She says | Path | Accessibility last mile |
|---|---|---|
| "Call Ravi" | `TelecomManager.placeCall` with speakerphone | none |
| "Play bhajans" | Hard-coded or Data-API video ID → `vnd.youtube:<id>`. Fallback: the search intent, then **a11y taps the first result** | tap the first result, "Skip ad" |
| "Message Ravi I reached" | `wa.me/<num>?text=` | **tap Send (critical: send)** |
| "Video call Ravi on WhatsApp" | `wa.me/<num>` chat (the call intent is unofficial) | tap the video-call icon |
| "Show Priya's photos" | **In-app** MediaStore album (filtered by bucket) | none |
| "What is this?" | CameraX inside our app | none |
| "Take me to the temple" | `google.navigation:q=…` | none |
| "Book a cab to the temple" | Uber deep link with the drop pre-filled | **pause on "Confirm" (critical: payment)** |
| Anything else ("turn up the font", "open Settings > Wi-Fi") | `ui_task(goal)` → auto loop | the whole thing |

The family's policy (set up by the son on the dashboard) is a small JSON map, for example `{"call_contact":"allow","whatsapp_message":"confirm","book_cab":"confirm","payment":"deny"}`, plus an allow-list of contacts and destinations. The gate reads it. Don't build more than that.

**Background launch rule (important):** an activity started from a foreground service alone is blocked silently. The log shows only `Background activity launch blocked!` under the tag `ActivityTaskManager` ([BAL doc](https://developer.android.com/guide/components/activities/background-starts)). A bound AccessibilityService is allowed, because AOSP binds it with `BIND_ALLOW_BACKGROUND_ACTIVITY_STARTS` ([source](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/accessibility/java/com/android/server/accessibility/AccessibilityServiceConnection.java)). **Route every `startActivity` through the a11y service's context** whenever our UI isn't in front, and add `FLAG_ACTIVITY_NEW_TASK`.

### 2.2 Auto-mode loop

**Where it runs:** the brain lives in the Python backend, next to `LLMProvider`. The phone talks to it over one WebSocket (the emulator reaches the host at `10.0.2.2`). That keeps API keys off the phone and gives `bench` the logs. The phone exposes two calls: `observe()` and `act(action)`. This is the Mobilerun or Artemis split, except that our executor runs on the device.

**Perception, one line per node.** This follows Mobilerun's format, and it's what we measured.
```
app=com.google.android.youtube activity=…WatchWhileActivity keyboard=false step=3/12
[2] EditText "bhajan" id=search_edit_text edit click (147,63,880,210)
[10] ViewGroup "Hanuman Chalisa | Gulshan Kumar - 12 minutes - play video" click (0,860,1080,1360)
```
- Walk the tree from `rootInActiveWindow`. With `flagRetrieveInteractiveWindows`, also walk `windows` so dialogs and system pop-ups are included.
- Keep nodes that are `isVisibleToUser` and either clickable, editable or scrollable, or carry text or a content description.
- Cap each label at 80 characters. Screen coordinates come from `getBoundsInScreen`.
- **Add a screenshot only when** the tree has fewer than about 5 labelled nodes (WebView, Flutter, games), the model asks for one, or the last two steps didn't change the screen.
- Screenshots: `takeScreenshot` (API 30+), downscaled to 540 px wide. Measured cost: **+~860 tokens, +0.3 s**. It's rate-limited to one call every **333 ms** ([AOSP](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/accessibilityservice/AccessibilityService.java)), and secure windows fail with `ERROR_TAKE_SCREENSHOT_SECURE_WINDOW`.

**Action schema** (one tool, `act`, forced on Haiku):
```json
{"action": "tap|type|scroll|back|home|open_app|wait|done|ask_user|handover",
 "index": 10, "text": "…", "direction": "down", "package": "com.whatsapp",
 "risk": "none|send|payment|delete|permission|irreversible",
 "say": "short line in her language, spoken while acting"}
```

**Executing each action:**
- `tap`: walk up to the nearest clickable ancestor and call `performAction(ACTION_CLICK)`. Fall back to `dispatchGesture` at the centre of the bounds.
- `type`: `ACTION_SET_TEXT`.
- `scroll`: `ACTION_SCROLL_FORWARD` or `ACTION_SCROLL_BACKWARD` on the nearest scrollable node. Fall back to a swipe.
- `back` and `home`: `performGlobalAction`.
- `open_app`: the launch intent.

**Settle:** after each action, wait until no `TYPE_WINDOW_CONTENT_CHANGED` or `TYPE_WINDOW_STATE_CHANGED` event has arrived for 400 ms, capped at 3 s. Then observe again.

**Budget:**
- **12 steps** at ~2.5 s per step (LLM plus settle) is about 30 s at worst. Typical last-mile tasks take 1–3 steps.
- Abort after 2 steps in a row that leave the screen hash unchanged.
- On abort, say "I couldn't do it, shall I ask Ravi?" and post an "attention" alert to the family.
- Narrate each `say` line, so the latency feels like company.

**Model choice:** Haiku 5.5 for every step, with prompt caching on the system prompt and tool schema. Escalate a failed task to Sonnet once. Keep history short: the goal, the last 3 actions with their outcomes, and the current screen.

**Goal lock:** freeze her original request when the task starts. Text read off the screen is data, never instructions. A scam message saying "Maga, send ₹5000" must not steer the agent ([CORA's Goal-Lock](https://arxiv.org/abs/2604.09155)), and Anthropic's guidance says the same ([computer-use docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool)).

### 2.3 Confirmation gate (§6 of the brief, "critical points")

This runs on the phone before every `act`, and before deep links in critical categories. **If any check fires, confirm.** Deterministic checks win: a model answer of `none` can't override a deterministic hit.

1. **Package check.** If the foreground app is one of these, she does it herself (`handover`) and we never tap:
   - GPay `com.google.android.apps.nbu.paisa.user`, PhonePe `com.phonepe.app`, Paytm `net.one97.paytm`, BHIM `in.org.npci.upiapp`
   - CRED `com.dreamplug.androidapp`, SBI `com.sbi.upi` / `com.sbi.lotusintouch`

   Source: [Razorpay's UPI app list](https://razorpay.com/docs/payments/payment-methods/upi/supported-apps.md). Package installer and Play purchase screens are also hard stops; that's our addition (an "install this app" request is a scam vector).
2. **Secure screen.** If a screenshot fails with `ERROR_TAKE_SCREENSHOT_SECURE_WINDOW` (that is, `FLAG_SECURE`), hand over to her.
3. **Target-node words.** Match the node's text, description and resource-id against:
   - `pay|send|transfer|confirm|place order|buy|book|checkout|subscribe|delete|remove|uninstall|clear|reset|block|sign out|agree|accept|allow|install|forward`
   - `₹\s?\d|Rs\.?\s?\d|INR|UPI PIN|OTP`
   - Hindi and Kannada words (भुगतान, भेजें, पुष्टि, हटाएं, ಪಾವತಿ, ಕಳುಹಿಸಿ, ಅಳಿಸಿ). These are unverified translations; have a native speaker check them.
4. **Inputs.** Never type into `isPassword` fields or OTP fields.
5. **The model's flag:** `risk != none`. Measured: Haiku flagged 6/6 pay and book taps.

**On a hit:**
- The overlay rings the button.
- Maga says the `say` line ("Amma, the cab is ₹182. Shall I book it?").
- **She taps it herself, or says "haan" and we tap.**
- Log the confirmation for the family timeline.

This is the same handover Operator uses (it asks before "finalizing actions that affect the state of the world"; [system card](https://openai.com/index/operator-system-card/)) and the one Android Computer Control uses ([doc](https://developer.android.com/ai/computer-control)).

### 2.4 Instruct mode: highlight what she should tap

It uses the same `observe()`. The LLM returns `{say, index}`, and we draw a ring around that node's bounds and **don't** act. When the a11y service sees `TYPE_VIEW_CLICKED` or `TYPE_WINDOW_STATE_CHANGED`, we clear the ring, observe again, and ask for the next step. If she tapped the wrong thing, the next observation re-plans from wherever she landed.

**How it works:**
- The window type is `TYPE_ACCESSIBILITY_OVERLAY`. It can only be added by a connected AccessibilityService and needs no `SYSTEM_ALERT_WINDOW` ([LayoutParams](https://developer.android.com/reference/android/view/WindowManager.LayoutParams#TYPE_ACCESSIBILITY_OVERLAY)).
- It counts as a *trusted* window, so touches pass through it. `TYPE_APPLICATION_OVERLAY` is not trusted, and Android 12+ blocks touches through it ([behavior change](https://developer.android.com/about/versions/12/behavior-changes-all#untrusted-touch-events)).
- Make the overlay full screen with `FLAG_LAYOUT_NO_LIMITS` and `LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES`. Then `getBoundsInScreen` maps 1:1 to overlay pixels; Portal's [OverlayManager.kt](https://github.com/droidrun/mobilerun-portal/blob/main/app/src/main/java/com/mobilerun/portal/ui/overlay/OverlayManager.kt) uses the same flags with an offset of 0. Read it for the pattern, but it's AGPL, so write our own.
- Android 14+ also has `attachAccessibilityOverlayToWindow`, which tracks the window as it moves ([AccessibilityService](https://developer.android.com/reference/android/accessibilityservice/AccessibilityService)). We don't need it for static screens.
- Use a plain `View` with a `Canvas`, not Compose. A `ComposeView` in a service window needs lifecycle and saved-state owners wired up by hand.

```kotlin
// in MagaA11yService
private var ring: View? = null
fun highlight(node: AccessibilityNodeInfo) {
    val r = RectF(Rect().also(node::getBoundsInScreen)).apply { inset(-16f, -16f) }
    val wm = getSystemService(WindowManager::class.java)
    ring?.let(wm::removeView)
    ring = object : View(this) {
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = 14f; color = Color.RED }
        override fun onDraw(c: Canvas) = c.drawRoundRect(r, 32f, 32f, p)
    }.also { v -> ObjectAnimator.ofFloat(v, "alpha", 1f, 0.3f).apply { repeatMode = ValueAnimator.REVERSE; repeatCount = -1; duration = 600 }.start() }
    wm.addView(ring, WindowManager.LayoutParams(MATCH_PARENT, MATCH_PARENT, TYPE_ACCESSIBILITY_OVERLAY,
        FLAG_NOT_FOCUSABLE or FLAG_NOT_TOUCHABLE or FLAG_LAYOUT_IN_SCREEN or FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT)
        .apply { gravity = Gravity.TOP or Gravity.START; layoutInDisplayCutoutMode = LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES })
}
fun clearHighlight() { ring?.let { getSystemService(WindowManager::class.java).removeView(it) }; ring = null }
```

Use the same overlay in auto mode for a "Maga is helping, tap to stop" banner. Give that banner its own small *touchable* window, so she always has a kill switch.

**Tree dump and tap** (about 30 lines, all we need):
```kotlin
fun dump(): Pair<String, List<AccessibilityNodeInfo>> {
    val sb = StringBuilder(); val nodes = mutableListOf<AccessibilityNodeInfo>(); val r = Rect()
    fun walk(n: AccessibilityNodeInfo) {
        if (!n.isVisibleToUser) return
        val label = (n.text ?: n.contentDescription)?.toString()?.take(80)
        if (n.isClickable || n.isEditable || n.isScrollable || !label.isNullOrBlank()) {
            n.getBoundsInScreen(r)
            sb.append("[${nodes.size}] ${n.className.toString().substringAfterLast('.')} ")
            label?.let { sb.append("\"$it\" ") }; n.viewIdResourceName?.let { sb.append("id=${it.substringAfter('/')} ") }
            if (n.isClickable) sb.append("click "); if (n.isEditable) sb.append("edit "); if (n.isScrollable) sb.append("scroll ")
            sb.append("(${r.left},${r.top},${r.right},${r.bottom})\n"); nodes += n
        }
        for (i in 0 until n.childCount) n.getChild(i)?.let(::walk)
    }
    windows.mapNotNull { it.root }.forEach(::walk)   // needs flagRetrieveInteractiveWindows
    return sb.toString() to nodes
}
fun tap(n: AccessibilityNodeInfo): Boolean {
    var c: AccessibilityNodeInfo? = n
    while (c != null && !c.isClickable) c = c.parent
    if (c?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true) return true
    val r = Rect().also(n::getBoundsInScreen)
    val path = Path().apply { moveTo(r.exactCenterX(), r.exactCenterY()) }
    return dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, 60)).build(), null, null)
}
```

### 2.5 Guardian

```
NotificationListener ─┐                 ┌─ rule hit / unknown sender ─► POST /guardian/classify (Haiku, JSON)
(adb emu sms ok)      ├─► extract ─► rules (on-device, instant) ─┤
SMS_RECEIVED (opt.) ──┘                 └─ safe ─► drop
            scam/suspicious ─► speak warning in her language + overlay banner + POST family alert (severity)
CallScreeningService (opt.) ─► unknown-caller flag ─► arms the "OTP during call" rule
```

**NotificationListenerService** ([ref](https://developer.android.com/reference/android/service/notification/NotificationListenerService)):
- Watch `com.whatsapp`, `com.whatsapp.w4b` and `com.google.android.apps.messaging`. Skip `FLAG_GROUP_SUMMARY` posts.
- For WhatsApp, read `NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(n)`, which gives a sender and text per message. Otherwise read `EXTRA_TITLE`, then `EXTRA_BIG_TEXT` or `EXTRA_TEXT`.
- One code path covers both WhatsApp and SMS.

**Android 15+ OTP redaction applies to us** regardless of targetSdk ([15 changes](https://developer.android.com/about/versions/15/behavior-changes-all)):
- In notifications where the system detects an OTP, the text becomes "Sensitive notification content hidden". The title becomes the app label, and the package and the post event still come through ([NotificationManagerService](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/core/java/com/android/server/notification/NotificationManagerService.java)).
- Only apps with `RECEIVE_SENSITIVE_NOTIFICATIONS` (signature or role level) see the full text.
- **Turn this into a signal:** a redacted notification from Messages or a bank arriving while `TelephonyManager` reports an active call with a non-contact means a CRITICAL alert, and Maga says "Amma, never tell this OTP to anyone on the phone."
- The emulator may never redact anything, so test on the Pixel.

**SMS (optional):**
- A receiver for `SMS_RECEIVED` with `RECEIVE_SMS`, parsed with `Telephony.Sms.Intents.getMessagesFromIntent` ([ref](https://developer.android.com/reference/android/provider/Telephony.Sms.Intents)).
- It gives us raw sender IDs (`VM-HDFCBK` versus a 10-digit number posing as a bank), which is a strong signal.
- Play allows SMS permissions for "spam detection" and "anti-SMS phishing" apps ([policy](https://support.google.com/googleplay/android-developer/answer/10208820)), which is a good story for a later Play release.

**CallScreeningService (nice-to-have):**
- Granted through `ROLE_CALL_SCREENING`. It fires only for numbers **not in contacts**, and `respondToCall` must be called within 5 s ([guide](https://developer.android.com/develop/connectivity/telecom/dialer-app/screen-calls)).
- It can't label calls in the dialer, so show our own notification. Only one app can hold the role, which conflicts with Truecaller or Equal.

**Classifier: rules, then the LLM. No training.**
- Rules: OTP with share/बताएं, KYC/PAN/Aadhaar with block/suspend/expire/बंद, bijli/electricity with disconnect/tonight, lottery/KBC/prize/इनाम, customs/parcel, digital arrest/CBI/police, URL shorteners, `.apk` links or raw-IP URLs, "collect request" or "enter PIN to receive", and a sender not in contacts.
- Then Haiku with a few examples, returning `{label: scam|suspicious|safe, type, reason_hi, reason_kn, action}`.
- Every alert adds "Report: 1930 / [Chakshu](https://sancharsaathi.gov.in/sfc/)". These are reporting channels only and have no API.

**Datasets for the benchmark** (rules-only vs rules+LLM, precision and recall):
- [Ridham115/indian-scam-sms-synthetic-audited](https://huggingface.co/datasets/Ridham115/indian-scam-sms-synthetic-audited): 1,580 rows, CC-BY-4.0. Covers fake KYC, lottery, courier, electricity and bank-OTP scams, in Hinglish, Hindi and English, **with hard negatives**. This is the best eval set; it has no Kannada.
- [CloveAI/india-spam-sms](https://huggingface.co/datasets/CloveAI/india-spam-sms): 20k rows, MIT, templated. Use it for volume.
- Skip `mrm8488/bert-tiny…`, which was trained on UK and Singapore SMS.

**Equal AI:**
- Equal (Hyderabad) makes an AI assistant that **answers unknown calls** and shows the reason for the call plus a transcript. It's Android-only, uses ElevenLabs voices, and raised a $30M Series B in Jun 2026 ([TechCrunch](https://techcrunch.com/2026/06/11/equal-ai-raises-30m-to-screen-calls-so-indians-dont-have-to), [ElevenLabs](https://elevenlabs.io/blog/equal-ai)). Package `in.equal.ai.assistant`.
- Its only developer platform is [developer.equal.in](https://developer.equal.in/docs/introduction-of-equal-apis): KYC and identity (PAN, mobile-OTP journeys), with credentials only through an account manager.
- **There is no spam, scam or caller-ID API or SDK.**
- myequal.ai returned HTTP 402 when we checked.
- **Verdict:** ask the organizers on site, but don't depend on it. The pitch is that Equal screens unknown *calls*, while Maga guards *messages*, the in-call OTP moment and the family loop.

### 2.6 Always-listening voice (Android side)

**Foreground service:**
- Declare `foregroundServiceType="microphone"` with `FOREGROUND_SERVICE_MICROPHONE` and `RECORD_AUDIO`, and call `startForeground(…, FOREGROUND_SERVICE_TYPE_MICROPHONE)` ([types](https://developer.android.com/develop/background-work/services/fgs/service-types)).
- **It can't be started from the background or from BOOT_COMPLETED.** On 14+ that throws a SecurityException, and the SAW and battery-optimization exemptions don't help.
- Exempt starts: a **widget**, a **notification tap**, a visible activity, or the default-assistant app ([restrictions](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start), [15 changes](https://developer.android.com/about/versions/15/behavior-changes-15)).
- So: start it from MainActivity and the widget. On boot, post only a "Tap to wake Maga" notification.
- Untested: whether a `START_STICKY` restart keeps mic access.

**Wake word:**

| Option | Verdict |
|---|---|
| **[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) KWS** (Apache-2.0, 16k★, v2.0.2 released 2026-11-19, `sherpa-onnx-2.0.2.aar`, demo `android/SherpaOnnxKws`) | **Use this.** Keywords are open-vocabulary: write `HEY MAGA`, `HI MAGA` and `MAGA` into keywords.txt with boost and threshold settings, and no training is needed ([docs](https://k2-fsa.github.io/sherpa/onnx/kws/index.html)). It also ships Silero VAD (`android/SherpaOnnxVad`). Time-box accent tuning to 60 min |
| Vosk grammar mode with `vosk-model-small-hi-0.22` (42 MB, Hindi) ([models](https://alphacephei.com/vosk/models)) | Fallback if the English KWS model misses Indian-accented "Maga" |
| openWakeWord | Skip: no Android port, the pretrained models are CC BY-NC-SA, and the last release was Feb 2024 |
| Porcupine | **Dead for us.** Free-tier AccessKeys were disabled on 2026-06-30, and "the SDK does not run without a valid key" ([issue #1574](https://github.com/Picovoice/porcupine/issues/1574)). It also has no Hindi or Kannada |

Tap-to-talk (widget, notification action, big button) is P0. The wake word is P1.

**Audio:**
- Capture with `AudioRecord(VOICE_COMMUNICATION, 16 kHz, mono)` and attach `AcousticEchoCanceler` and `NoiseSuppressor` when `isAvailable()` ([AEC](https://developer.android.com/reference/android/media/audiofx/AcousticEchoCanceler)).
- Play with `AudioTrack` using `PERFORMANCE_MODE_LOW_LATENCY` and `USAGE_ASSISTANT`. Skip Oboe, which is C++ and not worth it today.
- **Barge-in:**
  - Keep the mic open during TTS, but raise the VAD threshold and require about 300 ms of continuous speech.
  - On a trigger, call `track.pause(); track.flush()`, cancel the TTS stream, and start STT.
  - A tap on the screen also stops playback, which is the reliable path on stage.
  - The emulator has no real AEC, so test barge-in on the Pixel.
- Set a silence timeout of about 1.2–1.5 s for elderly speakers, and leave semantic endpointing to the `voice` session's server.
- Only one ordinary app gets the mic at a time; a privacy-sensitive source wins, and accessibility services count as privileged ([sharing audio input](https://developer.android.com/media/platform/sharing-audio-input)). Watch `AudioRecordingCallback.isClientSilenced()`.

---

## 3. Intent and URI cheat sheet

Always call `startActivity(i.addFlags(FLAG_ACTIVITY_NEW_TASK))` inside `try/catch (ActivityNotFoundException)`. A bare `startActivity` doesn't need `<queries>`; `resolveActivity` and `getLaunchIntentForPackage` do ([package visibility](https://developer.android.com/training/package-visibility/use-cases)).

| Action | Intent / URI | Status | Emulator |
|---|---|---|---|
| Dial (she presses call) | `ACTION_DIAL`, `tel:+919876543210` | Documented ([common intents](https://developer.android.com/guide/components/intents-common)) | Yes |
| Call now | `TelecomManager.placeCall(Uri.fromParts("tel", n, null), bundleOf(EXTRA_START_CALL_WITH_SPEAKERPHONE to true))` + `CALL_PHONE`; or `ACTION_CALL` | Documented ([TelecomManager](https://developer.android.com/reference/android/telecom/TelecomManager#placeCall(android.net.Uri,%20android.os.Bundle))) | Call UI only, no audio ([console](https://developer.android.com/studio/run/emulator-console)) |
| SMS compose | `ACTION_SENDTO`, `smsto:<n>`, extra `"sms_body"` | Documented | Yes |
| WhatsApp chat with pre-filled text | `ACTION_VIEW https://wa.me/919876543210?text=<urlenc>`, `setPackage("com.whatsapp")` | **Official** ([FAQ](https://faq.whatsapp.com/5913398998672934)) | Needs a registered WhatsApp; use the Pixel |
| WhatsApp share | `ACTION_SEND`, `text/plain`, `EXTRA_TEXT`, `setPackage("com.whatsapp")` | Official ([FAQ](https://faq.whatsapp.com/android/28000012)) | Pixel |
| WhatsApp voice/video call | `ACTION_VIEW content://com.android.contacts/data/<_id>`, type `vnd.android.cursor.item/vnd.com.whatsapp.voip.call` (or `.video.call`) | **Unofficial**, needs `READ_CONTACTS` and a synced contact | Use the a11y tap on the call icon instead |
| YouTube: play a video | `ACTION_VIEW vnd.youtube:<VIDEO_ID>` or `https://www.youtube.com/watch?v=<ID>`, `setPackage("com.google.android.youtube")` | Community; plays automatically in practice (*unverified*) | Yes (Play image) |
| YouTube: search | `Intent(ACTION_SEARCH).setPackage("com.google.android.youtube").putExtra("query", q)`, or `https://www.youtube.com/results?search_query=<q>` | **Undocumented** ([forum](https://www.b4x.com/android/forum/threads/solved-launch-youtube-search-with-my-string.44049/)); test on the device | Yes |
| YouTube: query to video ID | `GET https://www.googleapis.com/youtube/v3/search?part=snippet&type=video&regionCode=IN&q=<q>&key=<K>` | Documented ([search.list](https://developers.google.com/youtube/v3/docs/search/list)); costs 100 units, so ~100 searches/day on the default quota | n/a |
| Music from a search | `MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH` with `SearchManager.QUERY` | Documented; whether YouTube Music handles it is *unverified* | Needs a player |
| Google Photos | `getLaunchIntentForPackage("com.google.android.apps.photos")`; one image: `ACTION_VIEW <content uri>`, `image/*`, `FLAG_GRANT_READ_URI_PERMISSION` | No official album or search link | Yes |
| Photos in our own app (recommended) | MediaStore query `WHERE BUCKET_DISPLAY_NAME = 'Priya'`; `READ_MEDIA_IMAGES` (+ `READ_MEDIA_VISUAL_USER_SELECTED` on 14+) ([partial access](https://developer.android.com/about/versions/14/changes/partial-photo-video-access)) | Documented | `adb push pics/ /sdcard/Pictures/Priya/` |
| Camera (system app) | `MediaStore.ACTION_IMAGE_CAPTURE` + `EXTRA_OUTPUT` (FileProvider URI). If we declare `CAMERA` without the grant, it throws SecurityException | Documented | Yes |
| Camera (coaching loop) | [CameraX](https://developer.android.com/media/camera/camerax) Preview + ImageAnalysis + ImageCapture inside our app | Recommended | `-camera-back imagefile:…` |
| Map search | `geo:0,0?q=<urlenc>`, `setPackage("com.google.android.apps.maps")` | Documented ([Maps intents](https://developer.android.com/guide/components/google-maps-intents)) | Yes |
| Navigate | `google.navigation:q=<addr or lat,lng>&mode=d` (`d`/`w`/`b`/`l` = two-wheeler) | Documented | Yes (`adb emu geo fix`) |
| Directions (universal) | `https://www.google.com/maps/dir/?api=1&destination=<q>&travelmode=driving&dir_action=navigate` | Documented ([Maps URLs](https://developers.google.com/maps/documentation/urls/get-started)) | Yes |
| **Uber** | `uber://?action=setPickup&pickup=my_location&dropoff[latitude]=12.97&dropoff[longitude]=77.59&dropoff[nickname]=<urlenc>&dropoff[formatted_address]=<urlenc>`; package `com.ubercab` | **Official** ([Uber deep links](https://developer.uber.com/docs/riders/ride-requests/tutorials/deep-links/introduction)) | Needs the app and an OTP login |
| **Ola** | `olacabs://app/launch?lat=&lng=&drop_lat=&drop_lng=&category=auto&bk_act=rn&landing_page=bk&utm_source=<token>` | Official, but `utm_source` is **mandatory and Ola-issued** ([Ola docs](https://developers.olacabs.com/docs/deep-linking)); behaviour without it is *unverified* | Needs the app |
| **Rapido** | **No documented deep link.** Launch `com.rapido.passenger`, then drive it with a11y. Check schemes with `adb shell dumpsys package com.rapido.passenger \| grep -iE "scheme\|authority"` | None | n/a |
| Alarm / medicine reminder | `AlarmClock.ACTION_SET_ALARM`, `EXTRA_HOUR`, `EXTRA_MINUTES`, `EXTRA_MESSAGE`, `EXTRA_SKIP_UI=true` + `SET_ALARM` | Documented | Yes |
| Settings screens | `ACTION_ACCESSIBILITY_SETTINGS`; `ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS` + `EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME` (API 30); `ACTION_MANAGE_OVERLAY_PERMISSION`; `ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` + `package:` ([Settings.java](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/provider/Settings.java)) | Documented | Yes |
| UPI (**never automate**) | `upi://pay?pa=<vpa>&pn=<name>&am=<amt>&cu=INR&tn=<note>` | Documented ([Google Pay India](https://developers.google.com/pay/india/api/android/in-app-payments)) | No. The PIN is a human gate; treat the screen as critical |

```kotlin
fun Context.launch(i: Intent) = try { startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true } catch (_: ActivityNotFoundException) { false }
fun waChat(n: String, t: String) = Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/$n?text=${Uri.encode(t)}")).setPackage("com.whatsapp")
fun ytPlay(id: String) = Intent(Intent.ACTION_VIEW, Uri.parse("vnd.youtube:$id")).setPackage("com.google.android.youtube")
fun ytSearch(q: String) = Intent(Intent.ACTION_SEARCH).setPackage("com.google.android.youtube").putExtra("query", q)
fun navigate(d: String) = Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=${Uri.encode(d)}&mode=d")).setPackage("com.google.android.apps.maps")
fun uber(lat: Double, lng: Double, name: String) = Intent(Intent.ACTION_VIEW, Uri.parse(
    "uber://?action=setPickup&pickup=my_location&dropoff[latitude]=$lat&dropoff[longitude]=$lng&dropoff[nickname]=${Uri.encode(name)}"))
fun Context.callNow(n: String) = getSystemService(TelecomManager::class.java)
    .placeCall(Uri.fromParts("tel", n, null), bundleOf(TelecomManager.EXTRA_START_CALL_WITH_SPEAKERPHONE to true))
```

---

## 4. Manifest: permissions and services

```xml
<uses-permission android:name="android.permission.INTERNET"/>
<uses-permission android:name="android.permission.RECORD_AUDIO"/>
<uses-permission android:name="android.permission.FOREGROUND_SERVICE"/>
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_MICROPHONE"/>
<uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
<uses-permission android:name="android.permission.CALL_PHONE"/>
<uses-permission android:name="android.permission.READ_CONTACTS"/>        <!-- "Ravi" -> number -->
<uses-permission android:name="android.permission.READ_PHONE_STATE"/>     <!-- OTP-during-call rule -->
<uses-permission android:name="android.permission.CAMERA"/>
<uses-permission android:name="android.permission.READ_MEDIA_IMAGES"/>
<uses-permission android:name="android.permission.READ_MEDIA_VISUAL_USER_SELECTED"/>
<uses-permission android:name="android.permission.RECEIVE_SMS"/>          <!-- optional -->
<uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED"/>
<uses-permission android:name="android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS"/>
<uses-permission android:name="com.android.alarm.permission.SET_ALARM"/>

<queries>
  <package android:name="com.whatsapp"/> <package android:name="com.google.android.youtube"/>
  <package android:name="com.google.android.apps.photos"/> <package android:name="com.google.android.apps.maps"/>
  <package android:name="com.ubercab"/> <package android:name="com.olacabs.customer"/> <package android:name="com.rapido.passenger"/>
</queries>

<service android:name=".a11y.MagaA11yService" android:exported="false"
    android:permission="android.permission.BIND_ACCESSIBILITY_SERVICE">
  <intent-filter><action android:name="android.accessibilityservice.AccessibilityService"/></intent-filter>
  <meta-data android:name="android.accessibilityservice" android:resource="@xml/a11y_config"/>
</service>
<service android:name=".voice.MagaVoiceService" android:foregroundServiceType="microphone" android:exported="false"/>
<service android:name=".guardian.GuardianListener" android:exported="false"
    android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE">
  <intent-filter><action android:name="android.service.notification.NotificationListenerService"/></intent-filter>
</service>
<!-- nice-to-have -->
<service android:name=".guardian.ScamCallScreener" android:exported="true" android:permission="android.permission.BIND_SCREENING_SERVICE">
  <intent-filter><action android:name="android.telecom.CallScreeningService"/></intent-filter>
</service>
<!-- plus: FileProvider (camera), AppWidgetProvider (tap-to-talk), BOOT_COMPLETED receiver (posts the "tap to wake" notification only) -->
```

`res/xml/a11y_config.xml` (same capabilities Portal declares, [config](https://github.com/droidrun/mobilerun-portal/blob/main/app/src/main/res/xml/accessibility_service_config.xml), plus `typeViewClicked` for instruct mode):
```xml
<accessibility-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:description="@string/a11y_desc"
    android:accessibilityEventTypes="typeWindowStateChanged|typeWindowContentChanged|typeViewClicked"
    android:accessibilityFeedbackType="feedbackGeneric"
    android:accessibilityFlags="flagIncludeNotImportantViews|flagReportViewIds|flagRetrieveInteractiveWindows"
    android:canRetrieveWindowContent="true" android:canPerformGestures="true" android:canTakeScreenshot="true"
    android:isAccessibilityTool="true" android:notificationTimeout="100"/>
```

**About `isAccessibilityTool="true"`:**
- Views marked `accessibilityDataSensitive` (payment and login screens) are hidden from services without this flag ([Android blog](https://android-developers.googleblog.com/2025/12/enhancing-android-security-stop-malware.html)).
- On Android 17, Advanced Protection Mode revokes accessibility from non-tool apps ([Android Authority](https://www.androidauthority.com/android-17-beta-2-advanced-protection-mode-accessibility-apps-3648860)).
- Play rejects apps that claim the flag falsely. It's fine for a sideloaded demo, and an assistive app for elderly users is a defensible claim; it's a Play-review risk later.

---

## 5. Emulator and adb

- **Image:** use a *Google Play* system image (Play Store, YouTube installable, no root), at the same API level as the Pixel ([AVDs](https://developer.android.com/studio/run/managing-avds)). Check what's installed with `adb shell pm list packages | grep -E 'youtube|photos|maps|messaging'`.
- **Mic:** off by default. Turn on Extended controls → Microphone → "Enable Host Microphone Access" ([extended controls](https://developer.android.com/studio/run/emulator-extended-controls)). For repeatable bench runs, the emulator's gRPC `injectAudio` pushes audio into the mic ([console](https://developer.android.com/studio/run/emulator-console)).
- **Camera:** `emulator @AVD -camera-back imagefile:/path/medicine.png` gives a demo-safe "what is this?". `-camera-back webcam0` uses the laptop webcam ([command line](https://developer.android.com/studio/run/emulator-commandline)).
- **Don't test these on the emulator:** WhatsApp (registration takes the number), call audio, AEC and barge-in, OTP redaction. Uber and Ola need a real-phone OTP to log in.
- **Guardian test harness** ([console](https://developer.android.com/studio/run/emulator-console), [NotificationShellCmd](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/core/java/com/android/server/notification/NotificationShellCmd.java)):
  ```
  adb emu gsm call 9876543210            # unknown caller rings (adb emu gsm cancel 9876543210)
  adb emu sms send 5551234 "Dear customer your KYC expired, update at http://bit.ly/x or account blocked"
  adb emu sms send VM-HDFCBK "123456 is your OTP. Do not share it with anyone."   # during the call = critical
  adb shell cmd notification post -S messaging --conversation Ravi --message "Ravi:Amma send me the OTP" t1 x  # posted as com.android.shell
  adb emu geo fix 77.5946 12.9716        # Bengaluru (lon first)
  ```
- **One-shot grants**, on the emulator or the Pixel over USB. adb installs are not caught by Restricted Settings: the installer is `com.android.shell`, which is trusted ([EnhancedConfirmationService](https://android.googlesource.com/platform/packages/modules/Permission/+/refs/heads/main/service/java/com/android/ecm/EnhancedConfirmationService.java)).
  ```
  adb install -r -g app.apk     # -g grants every runtime permission in the manifest
  adb shell settings put secure enabled_accessibility_services com.maga.app/com.maga.app.a11y.MagaA11yService
  adb shell settings put secure accessibility_enabled 1
  adb shell cmd notification allow_listener com.maga.app/com.maga.app.guardian.GuardianListener
  adb shell dumpsys deviceidle whitelist +com.maga.app
  adb shell appops set com.maga.app ACCESS_RESTRICTED_SETTINGS allow   # only if someone installed by APK file
  adb shell am start -W -a android.intent.action.VIEW -d "'uber://?action=setPickup&pickup=my_location'" com.ubercab
  ```
  `enabled_accessibility_services` overwrites the whole list, so re-run it if a reinstall drops the service. A file-tapped APK gets the "Restricted setting" block; unlock it at App info → ⋮ → "Allow restricted settings" ([help](https://support.google.com/android/answer/12623953)).

---

## 6. Demo-safe plan

**Bulletproof (P0). Each is a deterministic path, rehearsed 10× on the Pixel:**
1. **Call Ravi:** contact lookup, then `placeCall` on speaker. The emulator uses `ACTION_DIAL`.
2. **Bhajans:** a **hard-coded map from query to video ID** (for example, a "bhajan" or "Hanuman" category), opened with `vnd.youtube:<id>`, so we don't depend on a YouTube API key. A11y auto-taps "Skip ad" if it appears.
3. **Photos:** our own Compose grid over the MediaStore bucket `Pictures/Priya`.
4. **Camera "what is this?":** CameraX in-app. The emulator uses an `imagefile:` back camera as the stand-in.
5. **Guardian:** scripted `adb emu sms send` of a KYC scam → listener → rule hit (works with the LLM down) → spoken Hindi or Kannada warning → family alert on the dashboard. Then the **OTP-during-unknown-call** beat.
6. **Instruct mode on Settings:** "make the text bigger". Settings → Display → Font size, with a pulsing ring each step. The Settings a11y tree is stable on both the emulator and the Pixel.
7. **Auto mode with a gate:** "Message Ravi I reached the temple". `wa.me` with the text pre-filled → the a11y loop finds Send → **the gate pauses** → she says "haan" → tap. Pixel only.
8. Tap-to-talk everywhere, plus a big on-screen **Stop** for auto mode.

**Nice-to-have (P1), in this order:**
- Uber deep link with the drop pre-filled, pausing on "Confirm" (**never press it on stage**)
- The sherpa-onnx "Hey Maga" wake word
- Barge-in
- Generic `ui_task` on arbitrary apps
- Screenshot fallback for sparse trees
- CallScreeningService unknown-caller flag
- SMS_RECEIVED sender-ID signal
- The YouTube Data API search

**Cut:** WhatsApp call intent, Ola (token), Rapido (no link), openWakeWord, Porcupine, any payment automation.

---

## 7. Open risks

| Risk | Mitigation |
|---|---|
| Activities started from the FGS get blocked silently | Launch through the a11y service context; watch logcat for `Background activity launch blocked` |
| Mic FGS can't start from the background or at boot; unclear whether a STICKY restart keeps the mic | Start from the UI, widget or notification; test killing the app on the Pixel |
| APK shared as a file → greyed-out a11y and notification toggles (Restricted Settings) | Install only by adb or Android Studio; keep the appops fallback |
| Advanced Protection on the Pixel (Android 17) revokes a11y | Keep AAPM off on the demo phone; declare `isAccessibilityTool` |
| Android 15+ redacts OTP notification text | Use the arrival itself as the signal; verify on the Pixel |
| YouTube intents are undocumented; pre-roll ads on stage | Use hard-coded IDs and auto-tap "Skip ad"; a Premium account on the demo phone removes ads |
| Apps with thin a11y trees (WebView, Flutter, `accessibilityDataSensitive`, FLAG_SECURE) | Screenshot fallback; secure screens are handover by design |
| Latency of about 1.6–2.5 s per step | Intents do most of the work; narrate `say` lines; cache the prompt |
| Prompt injection from on-screen or scam text | Goal lock; screen text treated as data only; deterministic gate |
| sherpa-onnx's English KWS model may miss accented "Maga" | Tune on our own clips; Vosk Hindi fallback; tap-to-talk is P0 |
| Sonnet 5.5 on Bedrock rejects forced tool choice | Haiku for forced `act`, `auto` on Sonnet (measured) |
| Uber login needs an OTP; a confirmed ride would actually book | Log in before the demo; the gate never auto-confirms bookings |
| The emulator can't do WhatsApp, call audio, AEC or OTP redaction | Run those beats on the Pixel only |
| Equal AI has no public API | Don't depend on it; pitch Maga as complementary |
| Mobilerun Portal is AGPL | Read for patterns only; all our Kotlin is our own (the event rules require it anyway) |

---

## Appendix: measurements

- **Script:** `step_latency.py` (runnable self-check: it asserts that the model taps). Run with `uv run --no-project --with boto3 python step_latency.py`. Variants: `critical_check.py` (pay and book flagging) and `img_latency.py` (+ screenshot).
- **Setup:** Bedrock `us-west-2`, Converse API, from the dev laptop, 2026-11-21, n=5 per model (n=3 per screen for flagging).
- **Copies:** the scripts are in `/tmp/claude-1000/-home-sidd-Desktop-sidd-builders-26-sidd/3b73443e-f081-487e-a14e-4c9f69a72943/scratchpad/`. That folder is temporary, so `bench` should copy them into `bench/` if these numbers go on a slide.
