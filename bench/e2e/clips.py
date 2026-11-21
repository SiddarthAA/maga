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
}

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    polly = boto3.client("polly", region_name="us-west-2")
    for name, (lang, text) in CLIPS.items():
        p = OUT / f"{name}.pcm"
        if p.exists():
            continue
        r = polly.synthesize_speech(Text=text, VoiceId="Kajal", Engine="neural", LanguageCode=lang,
                                    OutputFormat="pcm", SampleRate="16000")
        p.write_bytes(b"\0" * 9600 + r["AudioStream"].read() + b"\0" * 16000)  # 0.3 s lead, 0.5 s tail
        print(name, p.stat().st_size)
