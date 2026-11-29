# Frontend (Android app) notes

Measured on the `maga` emulator (API 35, 1080×2400, Play image) on 2026-11-21 unless marked otherwise. Code is in `android/`.

## What the app does

| Piece | Where | Notes |
|---|---|---|
| Elder screen | `MainActivity.kt` | One 300 dp button whose animation follows `state` frames (saffron idle, green listening with mic-level ripples, amber thinking arc, blue speaking waves, purple acting dots). Captions: her words (grey) and Maga's reply (34 sp bold). Mode chip and connection dot. Long-press the title "मगा" → PIN `1234` → family side |
| Voice I/O | `Maga.kt` | OkHttp WebSocket per contracts.md. Mic: `AudioRecord(VOICE_COMMUNICATION, 16 kHz mono)` with AEC/NS when available, 640-byte (20 ms) binary frames, sent only while she's in a conversation and the state is `listening`. TTS: streaming `AudioTrack` (`USAGE_ASSISTANT`, low latency). Hold-to-talk sends `end_of_speech` on release; a quick tap leaves the mic open for server endpointing (20 s quiet ends the conversation); tapping while Maga speaks sends `barge_in` and flushes the track |
| State while speaking | `Maga.kt` | The server sends `listening`/`acting` right after `audio_end`, but the phone is still playing (frames arrive faster than real time). The app shows `speaking` until the track drains, then applies the latest server state. Otherwise the mic would hear Maga |
| Device tools | `Tools.kt` | `call_contact` (phone contacts, then the backend's people list by name/alias, then `placeCall` on speaker), `play_youtube` (`vnd.youtube:<id>` for bhajan/Hanuman, else YouTube search intent; `args.video_id` wins), `open_photos` (backend `/photos`, MediaStore fallback), `open_camera_and_capture` (CameraX, 5 s countdown, replies `image`), `open_app` (package or label), `confirm`, `read_screen`, `ui_action`, `highlight` |
| Clicky layer | `MagaA11yService.kt` | One AccessibilityService: merged screen list, actions, the pointer overlay (`TYPE_ACCESSIBILITY_OVERLAY`), a floating talk orb and a confirm card when our activity isn't in front, and BAL-exempt `startActivity` |
| Guardian | `Services.kt` | `SmsReceiver` (full body + raw sender ID) and `GuardianListener` (everything else) → `notification` frames |
| Family side | `Family.kt` | Alerts (polled every 4 s, "Seen" acks), mode toggle, people, routines/medicines, allowed apps (launcher apps), spend limit, voice consent (grant/revoke), server host, accessibility status |

## Pointer (instruct mode)

- Merged list: one entry per clickable/editable node, labelled with its descendants' text (depth ≤ 4); loose text and scrollables outside clickables stay; our own windows are skipped. Settings home: 32 flat nodes → **17 merged**, every row labelled ("Notifications Notification history, conversations").
- `screen` carries `w`, `h`, `editable`/`password`/`scroll` flags; `secure:true` when `takeScreenshotOfWindow` fails with `ERROR_TAKE_SCREENSHOT_SECURE_WINDOW`; `jpeg_b64` (+`img_w`,`img_h`, long edge ≤ 1280) only when fewer than 5 labelled clickables.
- `highlight{node_id | x,y, hint}`: x/y snaps to the smallest clickable containing the point, else the nearest centre. Arrow flies from the orb on a quadratic arc (control point raised `min(dist·0.2, 80 dp)`), smoothstep easing, `clamp(dist/800 dp·s⁻¹, 0.6 s, 1.4 s)`, turns along its tangent, scale pulse `1+0.3·sin(πt)`, lands outside the ring and bobs. Ring + ripple + spotlight dim; hint bubble pops (ease-out-back) and types out at 35 ms/letter.
- The ring stays until she taps. `TYPE_VIEW_CLICKED` on the target → `tool_result{ok:true, data:{tapped:true}}`; other tap / window change / node gone → `ok:false` with `event`; scrolls move the ring (`refresh()`). Also sends `ui_event` frames (backend settles on them too).

## Emulator gotchas (found today)

- **YouTube 19.17 on the system image refuses to play** ("Update available… old version") and bounces to Chrome. The intent is right; update YouTube from Play (needs sign-in) or use the Pixel.
- **No camera** on the headless emulator (`CameraX: No available camera`). The camera screen falls back to the newest photo in MediaStore so the medicine beat still runs: `adb push medicine.jpg /sdcard/Pictures/ && adb shell content call --method scan_volume --uri content://media --arg external_primary`.
- **Android 15 redacts SMS notification text** for listeners ("Sensitive notification content hidden", seen on the first scam SMS). The `SMS_RECEIVED` receiver gets the full text and the sender ID (`VM-HDFCBK` vs `9812345678`), so Messages notifications are skipped when `RECEIVE_SMS` is granted.
- **Mic is silent** (host mic off, headless). Debug hook feeds a 16 kHz PCM file as mic input: push to `/sdcard/Android/data/ai.maga.app/files/` and `adb shell am start -n ai.maga.app/.MainActivity --es pcm ravi.pcm`. Real pipeline result: "रवि को फ़ोन लगाओ" → final caption, "रवि को फ़ोन लगा रहा हूँ, अम्मा।", `call_contact{name:Ravi}` resolved via backend people → in-call screen.
- `KEYCODE_ENDCALL` outside a call turns the screen off; `adb shell svc power stayon true` keeps it awake for testing.

## adb cheat sheet

```
cd android && ./gradlew :app:assembleDebug && ./gradlew --stop
adb install -r -g app/build/outputs/apk/debug/app-debug.apk
adb shell settings put secure enabled_accessibility_services ai.maga.app/ai.maga.app.MagaA11yService
adb shell cmd notification allow_listener ai.maga.app/ai.maga.app.GuardianListener
adb shell am start -n ai.maga.app/.MainActivity --es host 10.0.2.2:8700          # Pixel: --es host <laptop-ip>:8700
adb shell am start -n ai.maga.app/.MainActivity --es tool '{"name":"open_photos","args":{"person":"Priya"}}'
adb emu sms send 9812345678 "Your SBI KYC expired, account blocked today. Update: http://bit.ly/x"
uv run --with websockets python android/mock/drive.py        # fake server on :8702 to drive tools by hand
```
