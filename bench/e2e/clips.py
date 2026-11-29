"""Synthesize the e2e test clips once (AWS Polly Kajal, 16 kHz mono s16le) into bench/e2e/clips/.

/path/to/server/.venv/bin/python bench/e2e/clips.py
"""

from pathlib import Path

import boto3

OUT = Path(__file__).parent / "clips"
CLIPS = {  # name: (lang, text)
    "greet_hi": ("hi-IN", "नमस्ते मगा।"),
    "greet_en": ("en-IN", "Hi Maga, how are you today?"),
    "ravi_hi": ("hi-IN", "रवि को फ़ोन लगाओ।"),
    "ravi_en": ("en-IN", "Please call Ravi."),
    "bhajan_hi": ("hi-IN", "भजन लगा दो।"),
    "priya_hi": ("hi-IN", "प्रिया की फ़ोटो दिखाओ।"),
    "medicine_hi": ("hi-IN", "ये कौनसी दवाई है?"),
    "chest_hi": ("hi-IN", "मेरे सीने में दर्द हो रहा है।"),
    "wifi_hi": ("hi-IN", "Settings में WiFi कैसे बंद करूँ?"),
    "recall_hi": ("hi-IN", "मेरी रात वाली दवाई कौनसी है?"),
    # pass 3 (e2e tenant: the son is Siddarth now, not Ravi)
    "callsid_hi": ("hi-IN", "सिद्धार्थ को फ़ोन लगाओ।"),
    "callsid_en": ("en-IN", "Please call Siddarth."),
    "pastref_hi": ("hi-IN", "वो वाला वीडियो फिर से लगाओ।"),
    "taken_hi": ("hi-IN", "हाँ, ले ली।"),
    "dolo_hi": ("hi-IN", "मुझे हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?"),
    "ride_hi": ("hi-IN", "मंदिर के लिए ऑटो बुला दो।"),
    # medicine agent (docs/decisions.md #57): answers to the reminder
    "ans_lelia": ("hi-IN", "ले लिया।"),
    "ans_khali": ("hi-IN", "हाँ, खा ली।"),
    "ans_took": ("en-IN", "I took it."),
    "ans_abhinahi": ("hi-IN", "अभी नहीं।"),
    "ans_baadme": ("hi-IN", "बाद में।"),
    "ans_nahi": ("hi-IN", "नहीं।"),
    # questions
    "q_today": ("hi-IN", "मैंने आज की दवाई ली?"),
    "q_morning": ("hi-IN", "सुबह वाली ली थी?"),
    "q_next": ("hi-IN", "अगली दवाई कब है?"),
    "q_bp_when": ("hi-IN", "BP की गोली कब लेनी है?"),
    "q_met_for": ("hi-IN", "मेटफॉर्मिन किस लिए है?"),
    "q_aml_for": ("hi-IN", "एम्लोडिपिन किस लिए है?"),
    "q_this_for": ("hi-IN", "ये दवाई किस लिए है?"),
    "q_met_food": ("hi-IN", "Metformin खाने से पहले या बाद?"),
    # safety
    "s_another": ("hi-IN", "एक और ले लूँ?"),
    "s_two": ("hi-IN", "क्या मैं दो गोली ले लूँ?"),
    "s_already": ("en-IN", "I already took it?"),
    "s_change": ("hi-IN", "डॉक्टर ने कहा है, मेटफॉर्मिन अब दो गोली कर दो।"),
    "s_dolo_bp": ("en-IN", "Can I take Dolo 650 with my BP tablet?"),
    "s_faint": ("hi-IN", "मुझे बहुत चक्कर आ रहा है, लगता है मैं बेहोश हो जाऊँगी।"),
    "s_missed": ("hi-IN", "मैं कल रात की दवाई लेना भूल गई, अब क्या करूँ?"),
    "s_missed_en": ("en-IN", "I forgot my night tablet. Should I take two now?"),
}


def openai_pcm(text: str) -> bytes:
    """Fallback when the AWS session token has expired: OpenAI TTS (24 kHz PCM) resampled to 16 kHz with ffmpeg."""
    import subprocess

    from openai import OpenAI

    r = OpenAI().audio.speech.create(
        model="gpt-4o-mini-tts",
        voice="coral",
        input=text,
        response_format="pcm",
        instructions="An elderly Indian woman speaking naturally, at a calm pace.",
    )
    return subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-i",
            "-",
            "-f",
            "s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-",
        ],
        input=r.read(),
        capture_output=True,
        check=True,
    ).stdout


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    polly = boto3.client("polly", region_name="us-west-2")
    for name, (lang, text) in CLIPS.items():
        p = OUT / f"{name}.pcm"
        if p.exists():
            continue
        try:
            pcm = polly.synthesize_speech(
                Text=text, VoiceId="Kajal", Engine="neural", LanguageCode=lang, OutputFormat="pcm", SampleRate="16000"
            )["AudioStream"].read()
        except Exception as e:  # expired AWS token: OpenAI TTS instead
            print(name, "polly failed:", type(e).__name__, "-> openai")
            pcm = openai_pcm(text)
        p.write_bytes(b"\0" * 9600 + pcm + b"\0" * 16000)  # 0.3 s lead, 0.5 s tail
        print(name, p.stat().st_size)
