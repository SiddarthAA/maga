# Clicky (Farza) and what Maga should copy

Researched 2026-11-21. Primary sources: the open-source repo [farzaa/clicky](https://github.com/farzaa/clicky) (read in full at commit [`e71105c`](https://github.com/farzaa/clicky/tree/e71105ce091d71dff4d89cf5d8d37ea1df460961)), the [HeyClicky changelog](https://www.heyclicky.com/changelog), Farza's [launch tweet](https://x.com/FarzaTV/status/2041314633978659092) and a [TBPN interview](https://www.tbpndigest.com/story/2026-06-10/hey-clicky-founder-farza-majeed-built-a-voice-controlled-ai-desktop-agent-in-8-weeks-now-using-claude-4-by-default/transcript). **Measured** means we ran it on our Bedrock account against the `maga` emulator (scripts in `bench/phone/`, see the [appendix](#appendix-measurements)).

Code links below are shortened to `file#Lx`. They all point at that commit, for example [CompanionManager.swift#L544](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionManager.swift#L544).

## TL;DR: decisions

1. **There are two Clickys.**
   - **Open-source Clicky** is a macOS menu-bar app released on 2026-04-07. It's MIT-licensed, and the code hasn't changed since April; later commits only touched the README.
   - **HeyClicky** is the closed product (Mac and Windows) that grew out of it. Farza [kept new work private](https://x.com/FarzaTV/status/2043402737828962489) from 2026-04-12.
   - Everything exact below (formats, numbers, animation) comes from the open-source code. For HeyClicky we only have the changelog and interviews, and its pointing and drawing mechanics are **not public**.
2. **Clicky's pointing is just a prompt.**
   - It sends one JPEG screenshot per monitor, long edge capped at 1280 px, with each image labelled with its pixel size.
   - Claude adds `[POINT:x,y:label:screenN]` at the end of its reply. The app scales those numbers linearly to screen points and flies a blue triangle there.
   - It doesn't use an accessibility tree, a grounding model, or a verification step.
3. **Its voice loop is mostly serial.**
   - Speech-to-text (STT) streams while you hold the hotkey.
   - The whole Claude reply is collected before anything happens, then the whole reply goes to ElevenLabs. The client downloads the *complete* MP3 before it plays.
   - So it doesn't speak while still generating, and you can only interrupt it with the hotkey. We can beat this.
4. **For Maga, ask the model for an element ID: `[POINT:#n]`, at the *start* of the reply.** The numbers refer to a merged accessibility list. Fall back to Clicky-style screenshot pixel coordinates, snapped to the nearest node, only when the tree is thin.
   - **Measured:** Sonnet 5.5 on the merged list hit **19/19** targets with no image, at **0.93 s p50** for the whole reply and ~400 input tokens.
   - **Measured:** with tag-first streaming, the tag closes at **0.71 s p50**, so the arrow can fly before the first spoken word.
5. **Don't ask Claude for 0–1000 normalized coordinates.**
   - **Measured:** Sonnet 5.5 ignored the instruction and answered in image pixels on all 19 targets (0/19 hits), and Haiku 5.5 did the same on 4/19. Anthropic's docs say the same thing: "[Claude does not work well when you ask for normalized coordinates](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates)".
6. **UX worth copying:**
   - the buddy never steals focus;
   - the listening, thinking and speaking state lives *on the buddy itself*;
   - an arcing flight with a scale pulse that lands *beside* the target;
   - the model decides when to point (`[POINT:none]`);
   - always say something when an error happens;
   - (HeyClicky) rings that clear themselves, a step that detects her tap, captions, and adjustable speech speed.
7. **Licence: MIT** ([LICENSE](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/LICENSE), "Copyright (c) 2026 Farza"). The hackathon rule still forbids copying their code, so we copy **patterns only**. That includes the system prompt: write our own, and don't paste theirs. HeyClicky is proprietary.

---

## 1. Architecture

### Open-source Clicky ([README](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/README.md), [AGENTS.md](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/AGENTS.md))

| Component | Runs on | Provider / tech | Notes |
|---|---|---|---|
| Menu-bar app (Swift/SwiftUI), state machine `CompanionManager` | Mac | n/a | Push-to-talk on **ctrl+option**, using a listen-only `CGEvent` tap that watches the keys without intercepting them |
| Microphone capture | Mac | `AVAudioEngine` tap, 1024-frame buffers, converted to 16 kHz PCM16 mono | Mic level drives the waveform |
| STT | Cloud | **AssemblyAI streaming v3**, model `u3-rt-pro`, websocket, `format_turns=true`, plus a `keyterms_prompt` vocabulary list | Fallbacks: OpenAI `gpt-4o-transcribe` (uploads a WAV after you release the key) and Apple Speech (on device) ([AssemblyAI…#L437](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/AssemblyAIStreamingTranscriptionProvider.swift#L437)) |
| Screen capture | Mac | ScreenCaptureKit `SCScreenshotManager` | One image per display, excluding Clicky's own windows |
| LLM | Cloud | **Claude, Sonnet 4.6 by default, Opus 4.6 as an option**; Messages API with SSE streaming; `max_tokens: 1024`; no tools | No prompt caching. History is the last 10 exchanges as **text only**, with old screenshots dropped ([ClaudeAPI.swift#L142](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/ClaudeAPI.swift#L142)) |
| TTS | Cloud | **ElevenLabs `eleven_flash_v2_5`**, the non-streaming `/v1/text-to-speech/{voice}` endpoint, played with `AVAudioPlayer` | The header comment says "streams", but the code buffers the whole file ([ElevenLabsTTSClient.swift#L165](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/ElevenLabsTTSClient.swift#L165)) |
| Proxy | Cloudflare Worker | Three routes: `/chat` passes through to Anthropic, `/tts` to ElevenLabs, `/transcribe-token` returns a 480 s AssemblyAI token | Keeps API keys off the client, but has **no authentication** ([worker/src/index.ts](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/worker/src/index.ts), [issue #44](https://github.com/farzaa/clicky/issues/44)) |
| Overlay | Mac | One transparent, borderless `NSWindow` per screen at `.screenSaver` level; `ignoresMouseEvents`; never becomes key window | Its SwiftUI view draws the triangle, waveform, spinner and speech bubble ([OverlayWindow.swift#L14](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/OverlayWindow.swift#L14)) |
| Unused code | n/a | `ElementLocationDetector.swift` (Claude computer-use tool `computer_20251124` at 1024×768, 1280×800 or 1366×768) and `OpenAIAPI.swift` | **Nothing calls either file.** The shipped path is the plain vision prompt |

### HeyClicky today (closed; only what's public)

- **Speech-to-speech front layer: OpenAI realtime.**
  - Farza: "We use GPT real time upfront to give you like the really quick answer… GPT real time actually does the routing" ([TBPN, 2026-06-10](https://www.tbpndigest.com/story/2026-06-10/hey-clicky-founder-farza-majeed-built-a-voice-controlled-ai-desktop-agent-in-8-weeks-now-using-claude-4-by-default/transcript)).
  - The changelog says the "new realtime voice surface" became the default on 2026-05-30, and "upgraded to gpt-realtime-2.1" on 2026-07-06.
- **Router.** "Quick questions get a fast model, deep or complex ones go to a frontier model. A little router decides on every question" (1.0.45, 2026-07-31). Farza says there are "like, four models" in total.
- **Screen understanding.** "Claude Fable 5 became the default… really good at understanding your screen… a tiny bit slower, but way more accurate" (1.0.31, 2026-07-01). Later: "Your Clickys now run on GPT-6 Luna, and deep answers use GPT-6 Sol" (1.0.52, 2026-09-24).
  - **Fable 5 isn't callable on our account:** Bedrock returns `ValidationException: data retention mode 'default' is not available for this model`. So it's out for us unless the account's data-retention setting changes.
- **STT.** "Google's newest speech model, which switches languages mid-sentence" (1.1.2, 2026-10-30). Dictation "streams in at around 450ms" (1.0.37, 2026-07-14).
- **Agents.** A Codex Rust binary ships inside the app (TBPN). Computer use came first via Cua (1.0.12), then a "native driver" (1.0.48).
- **Providers.** The [trust page](https://www.heyclicky.com/trust) names OpenAI, Anthropic and Google, and says screenshots are taken only when you ask and are never stored.

---

## 2. Screen understanding

- **Screenshots only.** It never reads an accessibility tree ([Isaac Flath's teardown](https://isaac-flath.kit.com/posts/point-and-talk-how-clicky-s-ai-interface-works) agrees).
- **When:** once per turn, *after* you release the hotkey and the transcript is ready. There's no continuous capture ([CompanionManager.swift#L596](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionManager.swift#L596)).
  - HeyClicky still says "we only see your screen when you press the hotkey". It does, however, passively detect "the program you're on" (TBPN).
- **Resolution** ([CompanionScreenCaptureUtility.swift#L83](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionScreenCaptureUtility.swift#L83)):
  - the long edge is set to **1280 px**, keeping the aspect ratio (a MacBook gives 1280×831);
  - JPEG at quality **0.8**;
  - Clicky's own windows are excluded through `SCContentFilter(excludingWindows:)`.
- **What goes to the model:** for each display, an image block followed by a text label. The current request adds the transcript as the user text on top of the 10 previous text-only exchanges. Labels look like:
  - `user's screen (cursor is here) (image dimensions: 1280x831 pixels)`
  - `screen 1 of 2 — cursor is on this screen (primary focus)`
  - `screen 2 of 2 — secondary screen`
- **Why 1280 works.** Sonnet 4.6 is on Claude's standard image tier: 1568 px edge and 1568 visual tokens, with tokens = ⌈w/28⌉×⌈h/28⌉ ([Vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)). 1280×831 costs 46×30 = 1380 tokens, so the server **never resizes** it, and the size Clicky declares is the size Claude actually sees.
  - Claude 4.7+ (including our 5.5 models) is on the high-resolution tier: 2576 px and 4784 tokens. A full-resolution 1080×2400 phone screenshot (3354 tokens) also fits without being resized.

---

## 3. Pointing precision

### The format (public, quoted from [CompanionManager.swift#L561-L577](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionManager.swift#L561-L577))

> when you point, append a coordinate tag at the very end of your response, AFTER your spoken text. the screenshot images are labeled with their pixel dimensions. use those dimensions as the coordinate space. the origin (0,0) is the top-left corner of the image. x increases rightward, y increases downward.
>
> format: [POINT:x,y:label] where x,y are integer pixel coordinates in the screenshot's coordinate space, and label is a short 1-3 word description of the element (like "search bar" or "save button"). if the element is on the cursor's screen you can omit the screen number. if the element is on a DIFFERENT screen, append :screenN …
>
> if pointing wouldn't help, append [POINT:none].
>
> \- user asks how to commit in xcode: "see that source control menu up top? click that and hit commit, or you can use command option c as a shortcut. [POINT:285,11:source control]"

The same prompt also tells the model when to point: "err on the side of pointing rather than not pointing", but not for general-knowledge questions or "something obvious they're already looking at".

### Mapping back ([CompanionManager.swift#L648-L679](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionManager.swift#L648-L679))

1. A regex reads **one** tag, and only at the end of the reply: `\[POINT:(?:none|(\d+)\s*,\s*(\d+)(?::([^\]:\s][^\]:]*?))?(?::screen(\d+))?)\]\s*$`. The tag is removed from the text that gets spoken.
2. Pick the display from `screenN`, defaulting to the one with the cursor.
3. **Clamp** to the screenshot size, then scale linearly to display points: `x * displayW/shotW`. Then flip y to AppKit's bottom-left origin and add the display's global origin.
   - Multi-monitor and Retina are handled because the code always works in points from `NSScreen.frame`, not from `SCDisplay.frame` (whose y origins differ on secondary displays).
4. Land at **(+8, +12) pt** from the target so the triangle sits *beside* the element instead of covering it. Keep it 20 pt inside the screen edges ([OverlayWindow.swift#L456](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/OverlayWindow.swift#L456)).

### Animation ([OverlayWindow.swift#L495-L601](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/OverlayWindow.swift#L495))

- **Path:** a quadratic Bézier from the buddy's position to the target. The control point sits at the midpoint, raised by `min(dist*0.2, 80)` pt.
- **Timing:** `clamp(dist/800, 0.6 s, 1.4 s)`, driven frame by frame at 60 fps, with smoothstep easing `3t²−2t³`.
- **Motion:** the triangle rotates to follow the curve's direction (`atan2` + 90°). Its scale pulses `1 + 0.3·sin(πt)` and the glow grows with it.
- **On arrival:**
  - a speech bubble pops in (scale 0.5→1 spring) and types out letter by letter at 30–60 ms per character;
  - the bubble text is a random phrase ("right here!", "this one!"…), not the label;
  - it holds for 3 s, fades, then flies back to the cursor.
- **Cursor movement:** moving the mouse more than 100 px cancels only the *return* flight. The forward flight can't be interrupted.
- **Following:** when not pointing, the buddy follows the cursor at +35/+25 pt with a spring (response 0.2, damping 0.6), polled every 16 ms.

### How they keep it accurate

The levers are all simple:
- they resize the image themselves, to a size the server won't change, and state that size;
- the screens are sorted so the cursor's screen comes first and is labelled "primary focus";
- coordinates are clamped;
- one point per answer.

There is no hit-testing against UI elements, no second "verify" pass and no refinement step. The unused `ElementLocationDetector` claims the computer-use tool "activates Claude's specialized pixel-counting training… significantly more accurate", but nothing calls it, and no numbers are published.

Known accuracy failures:
- A slightly negative coordinate (`-1`) fails the regex, so the arrow doesn't point and the raw tag is read aloud ([#128](https://github.com/farzaa/clicky/issues/128)).
- The pointer doesn't move to the secondary display ([#24](https://github.com/farzaa/clicky/issues/24)).
- HeyClicky **removed** its agent's floating cursor because "it could draw over the wrong place in the app you were using" (1.0.52).
- A third-party review says pointing "can identify the wrong control" ([Rundown](https://www.therundown.ai/tools/clicky)).

**Not public:** how HeyClicky decides where to put its rings, circles and drawings, and whether it uses accessibility data on Mac or Windows.

---

## 4. Latency

**Open source (from the code, not measured by anyone).** Time to first audio is the sum of these serial steps:
- the STT finalization wait after you release the key (`ForceEndpoint`, then up to a **1.4 s** grace period with a **2.8 s** fallback; [AssemblyAI…#L113](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/AssemblyAIStreamingTranscriptionProvider.swift#L113));
- screen capture;
- the **full** Claude generation (a spinner shows meanwhile, and streamed text is ignored);
- the **full** ElevenLabs synthesis and download;
- the start of playback.

No numbers have been published.

Tricks it does use:
- **TLS warm-up:** a `HEAD` request to the proxy host at launch caches the TLS session, so the first large image request skips a cold handshake ([ClaudeAPI.swift#L64](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/ClaudeAPI.swift#L64)).
- **Streaming STT while the key is held**, so the transcript is nearly done when you release.
- **One shared websocket `URLSession`.** Creating one per session caused "Socket is not connected" errors after quick retries.
- **Text-only history**, so old screenshots aren't re-sent.
- **The flight starts before TTS returns:** the location is set, then `await speakText`.

Pressing the hotkey cancels the in-flight task and stops audio. There's **no voice barge-in**, which users complained about ([#36](https://github.com/farzaa/clicky/issues/36)).

**HeyClicky (vendor claims from the changelog, no methodology):**
- "6x faster… Replies are now near instant" (1.0.26, 2026-06-19).
- "faster because the session and network are warmed up" (1.0.46).
- Dictation "around 450ms" (1.0.37).
- "It starts answering a couple of seconds after you let go" (1.1.1, 2026-10-23).
- Its main trick is architectural: an OpenAI realtime speech-to-speech model answers first, and the slower vision and agent models are called behind it.

**Ours (measured, single run per cell, laptop to us-west-2):** a full pointing reply from Sonnet 5.5 on the merged accessibility list takes **0.93 s p50**. With tag-first streaming the arrow could launch at **0.71 s p50**. Haiku 5.5 was *slower* here (1.57 s to the tag). Details are in the [appendix](#appendix-measurements).

---

## 5. The voice loop

- **Capture:** hold ctrl+option. `AVAudioEngine` input is converted to 16 kHz PCM16 and streamed over a websocket to AssemblyAI as you speak. The waveform level is computed from the same buffers.
- **End of speech:** the hotkey release, not voice detection. On release the app sends `ForceEndpoint` and waits for a formatted `end_of_turn`. If it doesn't arrive, it uses the best transcript after the grace period or fallback timer. A quick press and release cancels the pending start, so the overlay never gets stuck.
- **Vocabulary biasing:** `keyterms_prompt` with fixed product names ("Claude", "Xcode", "Next.js"…), plus a hook for terms from the current context ([BuddyDictationManager.swift#L652](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/BuddyDictationManager.swift#L652)).
- **Reply style (from the prompt):**
  - "write for the ear, not the eye. short sentences. no lists, bullet points, markdown";
  - one or two sentences by default;
  - spell out small numbers and no "e.g.";
  - never "simply" or "just";
  - don't end on yes/no questions; "plant a seed" instead.
- **TTS:** sent as one request with stability 0.5 and similarity 0.75. It plays once the whole file has downloaded. If anything fails, macOS's built-in `NSSpeechSynthesizer` says "I'm all out of credits. Please DM Farza…", so it's **never silent** ([#L761](https://github.com/farzaa/clicky/blob/e71105ce091d71dff4d89cf5d8d37ea1df460961/leanring-buddy/CompanionManager.swift#L761)).
- **HeyClicky additions:**
  - always-on mode ("pressing Control three times (requires headphones)");
  - voice barge-in in always-on mode (1.0.22);
  - "Move your mouse, talk or press Escape and you're back in control" (1.1.1);
  - speech speed 0.5x–1.5x (1.0.45);
  - captions (1.1.1);
  - "no longer guesses which language you'll speak" (1.1.3).

---

## 6. What makes it feel good, and its limits

**Copy these:**
1. **Presence without intrusion.** The buddy is always next to where you're looking, it's click-through, and it never takes focus. In "transient mode" it fades in for one interaction and fades out 1 s after the audio and pointing finish.
2. **State on the buddy itself:** waveform → spinner → triangle. All three stay in the view and cross-fade, so the buddy never pops in or out.
3. **The flight:** an arc, rotating to face the way it's moving, a scale pulse, a landing *beside* the target, and a speech bubble that pops in. It reads as a character pointing, not as a cursor jumping.
4. **The model chooses when to point.** It points generously at things on screen, but not for general questions.
5. **Talk-shaped replies:** short and dense, no formatting, reading the screen back ("see that source control menu up top?").
6. **It always answers, even when broken** (the local TTS fallback).
7. **HeyClicky:**
   - "target rings, annotations, and narration" (1.0.21);
   - "It even detects when you click where it told you to, and moves you to the next step" (1.0.26);
   - highlights clear after 2 s, and drawings stay while it's speaking (1.0.31);
   - captions and adjustable speed.

**Limitations:**
- it points at one spot per answer;
- it can only point at what's visible in that screenshot;
- the point is stale if the screen changes after capture;
- the screenshot is taken only after the hotkey is released, so "this one, *here*" in the middle of a sentence isn't captured ([#77](https://github.com/farzaa/clicky/issues/77));
- no streaming TTS, so you wait through a spinner;
- no voice interruption ([#36](https://github.com/farzaa/clicky/issues/36));
- language drift: "replies in Spanish, Italian, or English, and only rarely in Russian" ([#7](https://github.com/farzaa/clicky/issues/7));
- SSE `error` events and truncated streams are accepted as successful replies ([#132](https://github.com/farzaa/clicky/issues/132), [#138](https://github.com/farzaa/clicky/issues/138));
- the proxy is open to anyone, and an Anthropic key was once committed to the repo ([d86c32f](https://github.com/farzaa/clicky/commit/d86c32fe2e6f6b6a5a45e2312f607eb876ea9602)).

---

## 7. Translation to Maga on Android

### Coordinate format: recommendation

**Primary: `[POINT:#n]`, an element ID from a merged accessibility list, placed first in the reply.**
**Fallback: `[POINT:x,y]` in screenshot pixels, used only when the tree is thin, then snapped to a node on the device.**

Why:
- **Exact geometry.** An ID resolves to `getBoundsInScreen`, so the ring fits the element exactly. Pixel answers landed a median 25–27 px from the target's centre (Sonnet and Opus). That's fine for a tap, but a ring needs the element's full extent.
- **Survives change.** The device holds the `AccessibilityNodeInfo` for each ID, so after a scroll or layout change it can `refresh()` and move the ring. A pixel point goes stale, and that's the failure that made HeyClicky remove its agent cursor.
- **Cheaper and faster.** About 400 input tokens against 1,100–1,400 with an image, and 0.93 s against 1.54 s (Sonnet).
- **It's the same ID the rest of the app uses.** Auto mode's `ui_action` taps it, and `TYPE_VIEW_CLICKED` can match it to detect her tap. It already matches `contracts.md` (`highlight{node_id, hint}`).
- **Merge before numbering.** A flat list puts empty clickable row containers next to their labels. That cost up to 4/19 misses (Haiku with an image), and 5 of the 7 flat-list misses were the wrong row. Give one entry per clickable, labelled with its children's text. That's the line format `phone-agents.md` §2 already recommends.
- **Never 0–1000 with Claude** (see TL;DR #5). If we fall back to pixels, follow Clicky: resize the image ourselves (long edge 1280, giving 576×1280 for a 1080×2400 phone), state its size in a label, and multiply by `deviceW/imageW` on the server.
- **Tag first, not last.**
  - The arrow can launch at the tag's `]`, about 0.7 s, while TTS is still starting.
  - A tag at the end got cut off once when Haiku ran past `max_tokens` (1/19).
  - Clicky's regex only matches a tag at the end, so its arrow can never move before the full reply.

Suggested contract tweaks (post them to `#lead`; I haven't edited `contracts.md`):
- Add `x`/`y` (device px) as an optional alternative to `node_id` in `highlight`.
- Let `screen` carry an optional `jpeg_b64` when the tree is thin.

### Pattern-by-pattern

| Clicky pattern | Maga on Android |
|---|---|
| Menu-bar buddy that follows the cursor | **There's no cursor on a phone.** Show a docked Maga bubble (avatar plus state ring) in a `TYPE_ACCESSIBILITY_OVERLAY` window, which needs no overlay permission and lets touches pass through (`phone-agents.md` §2.4). Arrows launch from the bubble. **Keep Maga's own activity out of the foreground in instruct mode.** If it comes forward, `rootInActiveWindow` becomes our UI. This is Clicky's "never steal focus" rule |
| Hold ctrl+option | Wake word ("Hey Maga", sherpa-onnx) or **tap the bubble to talk**. Holding is hard for elders. Endpoint on the server with a 1.2–1.5 s silence tolerance. Tapping the bubble also stops speech (barge-in), and that always works |
| Capture on key release, excluding its own windows | **Tree first:** serialize when the turn starts (the screen she means), using `getWindows()`, skipping our own package, and merging clickables. **Screenshot only when** fewer than about 5 labelled clickables, or for WebView, Flutter or canvas. Use `takeScreenshotOfWindow` (**API 34**), which the AOSP docs describe as the way to capture a window "without the screenshot being covered by the overlay" ([AOSP](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/accessibilityservice/AccessibilityService.java), [API 34 diff](https://developer.android.com/sdk/api_diff/34/changes/android.accessibilityservice.AccessibilityService)). Add the window's `getBoundsInScreen` origin to the coordinates. On API 30–33, hide the overlay for that frame and use `takeScreenshot`. Rate limit is 333 ms. `FLAG_SECURE` windows (banking, UPI) fail, so use the tree only, and that's handover anyway |
| 1280 px long edge, JPEG 0.8, size label | The same rule: 576×1280 JPEG q80 (about 970 visual tokens, measured) plus a label "image is 576x1280 pixels". Copy the `HardwareBuffer` bitmap to ARGB_8888 before scaling |
| Multi-monitor `screenN`, points vs pixels | One display. `getBoundsInScreen`, `takeScreenshot` and a full-screen overlay (`FLAG_LAYOUT_NO_LIMITS`, cutout `SHORT_EDGES`) all use the same physical pixels, so our only scale factor is our own downscale. In split screen, send only the focused window and label it, like Clicky's "primary focus" |
| Clamp, one point per answer | Clamp, and accept negative numbers in the regex (#128). Allow **one target per step**. More than one confuses an elder anyway. Multi-step tasks become instruct mode's step loop |
| Bézier flight, rotation, scale pulse, lands beside the target | Same idea, done natively: `Path.quadTo` plus `PathMeasure.getPosTan` for position and direction, a `ValueAnimator` with smoothstep easing, Clicky's distance-based duration converted to dp. Then a **pulsing ring around the node's bounds** (inset −16 dp) with the arrowhead touching the ring's edge. Make it bigger and higher contrast than Clicky's 16 pt blue triangle (an arrow of at least 48 dp with a dark outline) |
| Hold 3 s, then fly back | **Hold until she taps.** A `TYPE_VIEW_CLICKED` on that node moves to the next step (HeyClicky's click detection). A wrong tap triggers a fresh observation and a new plan. `TYPE_VIEW_SCROLLED` or `TYPE_WINDOW_CONTENT_CHANGED` triggers `refresh()` and moves the ring, or clears it if the node is gone. Time out after about 10 s with a spoken nudge |
| Serial pipeline: full reply, then full TTS | **Stream everything**, which is already in `contracts.md`: the STT partials, then the LLM stream. On the leading `[POINT:…]`, send the `highlight` tool frame immediately. Then chunk the rest by sentence into Sarvam TTS (16 kHz PCM frames). Play a cached Hindi acknowledgement the moment speech ends. That's our version of HeyClicky's realtime model answering first |
| Prompt style rules | Keep the *ideas*, in our own words: write for the ear, one step at a time, refer to what's visible ("the green button at the bottom"), spell out numbers, no markdown. Pin the reply language to `turn.lang` every turn (#7). End with the next instruction, not "plant a seed" |
| `keyterms_prompt` | Feed contact names, app names and medicine names from the context engine as STT hints, *if Sarvam supports them* (unverified). Otherwise let the LLM fix names against the contact list |
| Local TTS fallback when the cloud fails | Android `TextToSpeech` with a Hindi voice: "network dheema hai, ek minute". Never silent |
| HeyClicky captions and 0.5x–1.5x speed | Large captions from `say` frames. A slower default speaking pace for elders, if the TTS exposes one |
| Unauthenticated proxy | Our WS stays local first. Put a shared token on it before any deploy |

### Maga instruct turn (target)

```
tap/wake ─► read_screen (merged tree, ~10 ms on device) ─► stream PCM ─► endpoint
   └─► server: STT final ─► (guard ∥ context) ─► Sonnet 5.5 stream
          ├─ "[POINT:#4]" at ~0.7 s ─► tool{highlight,node_id:4} ─► arrow flies + ring
          └─ sentence 1 ─► Sarvam TTS stream ─► audio_start …   (ack clip covers the gap)
   device: TYPE_VIEW_CLICKED on #4 ─► clear ─► read_screen ─► next step
```

Prompt sketch (ours, not Clicky's):
> You are Maga, helping {name} use her phone. You see the current screen as numbered elements (sometimes also a screenshot of W×H pixels). Start with exactly one tag: `[POINT:#n]` for the one thing she should tap next, `[POINT:x,y]` in screenshot pixels only if no element fits, or `[POINT:none]`. Then one or two short spoken sentences in {lang} that say what to tap by its words, colour and position. One step only.

---

## Appendix: measurements

- **Setup:**
  - two real screens from the `maga` emulator (API 35, 1080×2400): the Pixel launcher and the Settings home;
  - ground truth from `uiautomator dump`: a hit means the returned point (or the chosen element's centre) falls inside the target's nearest clickable ancestor;
  - 19 targets, with questions phrased the way an elder would ask them ("my wifi is not working, where do i go?");
  - one run per cell, non-streaming Bedrock Converse, `maxTokens` 200;
  - the image was 576×1280 JPEG q80 (Clicky's rule).
- **Scripts:** `bench/phone/point_test.py` and `bench/phone/point_stream.py`. Inputs and raw results are in `bench/phone/pointing/`. Run with `cd bench/phone && uv run --no-project --with boto3 --with pillow python point_test.py`.

| What we sent → what we asked for | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | Input tokens |
|---|---|---|---|---|
| Screenshot → `[POINT:x,y]` image px (Clicky) | 19/19, 3 px, 2.34 s | 19/19, 27 px, 1.61 s | 19/19, 25 px, 2.84 s | 1,098 |
| Screenshot → 0–1000 normalized | 15/19, 26 px, 2.34 s | **0/19** (answered in image px), 1.53 s | 19/19, 26 px, 3.43 s | 1,101 |
| Flat a11y list → `[POINT:#n]` | 18/19, 1.66 s | 18/19, 0.93 s | 19/19, 2.24 s | 373 |
| Flat list + screenshot | 15/19, 2.20 s | 18/19, 1.60 s | 19/19, 2.74 s | 1,348 |
| **Merged list** → `[POINT:#n]` | 18/19\*, 1.68 s | **19/19, 0.93 s** | 19/19, 2.17 s | 397 |
| Merged list + screenshot | 19/19, 2.10 s | 19/19, 1.54 s | 19/19, 3.18 s | 1,372 |

- Pixel error is the median distance from the target's centre in device px. For the ID rows it's 0 by construction, because we draw on the node's own bounds.
- Times are p50 for the whole one-sentence reply.
- \*The one miss was `max_tokens` cutting the reply off before an end-of-reply tag.
- Flat-list misses: 5 of 7 were the model picking the empty clickable row container listed next to a label (the wrong row). The other 2 were empty replies; their cause wasn't recorded.

**Tag-first streaming** (`point_stream.py`, merged list, 19 targets, the same-node check is stricter):

| Model | First token p50 | Tag closed p50 | Full reply p50 | Same-node hits |
|---|---|---|---|---|
| Sonnet 5.5 | 0.70 s | **0.71 s** | 0.91 s | 18/19 |
| Haiku 5.5 | 1.55 s | 1.57 s | 1.62 s | 18/19 |

**Caveats:**
- Small n, English only, no Hindi.
- Big targets: the smallest were the mic and Lens icons at 126×165 px, and both were hit in every run.
- No WebView or Flutter screens.
- These numbers are good enough to pick a format. They are not a precision claim for the slides. Repeat the test on the Pixel, on Hindi-language screens and on dense apps before quoting it.
