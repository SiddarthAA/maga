# Tiny sanity check: English facts vs code-mixed Hindi/Kannada queries. Not a benchmark.
import glob
import statistics as st
import sys
import time

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

FACTS = [
    "Amma takes Metformin 500 mg every night after dinner.",
    "Amma takes Amlodipine 5 mg every morning for blood pressure.",
    "Priya is Amma's granddaughter; she lives in Bangalore and studies in class 6.",
    "Rahul is Amma's son; he lives in Seattle and calls every Sunday.",
    "Amma likes M.S. Subbulakshmi bhajans, especially Venkatesa Suprabhatam.",
    "Amma's neighbour Lakshmi aunty helps with groceries on Tuesdays.",
    "Dr. Ramesh at Jayadeva hospital is Amma's cardiologist; next appointment is on 3 December.",
    "Amma goes for a walk in Cubbon Park at 6 am.",
    "Amma received a fake SMS claiming her SBI account was blocked; she did not click the link.",
    "Amma's favourite TV serial is Anupamaa at 9 pm.",
    "The milkman Raju comes at 7 am and is paid monthly.",
    "Amma's knee hurts in cold weather; she uses Volini spray.",
    "Amma's daughter-in-law is Sneha; she is a doctor.",
    "Amma's spectacles are kept in the drawer next to the TV.",
    "Amma fasts on Ekadashi and eats only fruits.",
    "Amma's WhatsApp group 'Family' includes Rahul, Sneha and Priya.",
]
QS = [
    ("raat ko kaunsi dawai leni hai?", 0),
    ("मेरी BP की गोली कब लेनी है?", 1),
    ("Priya kaun hai, kis class mein hai?", 2),
    ("ನನ್ನ ಮಗ ಎಲ್ಲಿ ಇರ್ತಾನೆ?", 3),
    ("koi achha bhajan lagao", 4),
    ("sabzi lene kaun help karta hai?", 5),
    ("doctor ka appointment kab hai?", 6),
    ("aaj walk kahan jaana hai", 7),
    ("bank wala message aaya tha, kya woh fraud tha?", 8),
    ("ghutne mein dard ho raha hai, kya lagaun?", 11),
    ("doodh wala kab aata hai?", 10),
    ("ನನ್ನ ಕನ್ನಡಕ ಎಲ್ಲಿ ಇಟ್ಟಿದ್ದೀನಿ?", 13),
    ("ekadashi pe kya khana hai?", 14),
    ("nanna mommagalu Priya yaava class nalli odtidaale?", 2),
    ("बहू क्या काम करती है?", 12),
    ("ನಾನು ಯಾವ ಸೀರಿಯಲ್ ನೋಡ್ತೀನಿ?", 9),
]


def f(pat):
    return glob.glob("hf/**/" + pat, recursive=True)[0]


class Onnx:
    def __init__(s, repo, onnx, pool, qp="", dp="", out=0, threads=4):
        o = ort.SessionOptions()
        o.intra_op_num_threads = threads
        s.sess = ort.InferenceSession(f(f"models--{repo}/**/{onnx}"), o, providers=["CPUExecutionProvider"])
        s.tok = Tokenizer.from_file(f(f"models--{repo}/**/tokenizer.json"))
        s.tok.enable_truncation(256)
        s.pool, s.qp, s.dp, s.out = pool, qp, dp, out
        s.names = [i.name for i in s.sess.get_inputs()]

    def enc(s, texts, prefix):
        s.tok.enable_padding()
        e = s.tok.encode_batch([prefix + t for t in texts])
        ids = np.array([x.ids for x in e], dtype=np.int64)
        m = np.array([x.attention_mask for x in e], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": m}
        if "token_type_ids" in s.names:
            feed["token_type_ids"] = np.zeros_like(ids)
        outs = s.sess.run(None, feed)
        if s.pool == "sent":
            v = outs[s.out]
        else:
            h = outs[0]
            v = h[:, 0] if s.pool == "cls" else (h * m[..., None]).sum(1) / m.sum(1, keepdims=True)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def q(s, t):
        return s.enc(t, s.qp)

    def d(s, t):
        return s.enc(t, s.dp)


class M2V:
    def __init__(s):
        from model2vec import StaticModel

        s.m = StaticModel.from_pretrained(glob.glob("hf/models--minishlab--potion-multilingual-128M/snapshots/*")[0])

    def q(s, t):
        v = s.m.encode(t)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    d = q


models = {
    "multilingual-e5-small int8 (118MB)": lambda: Onnx(
        "Xenova--multilingual-e5-small", "model_quantized.onnx", "mean", "query: ", "passage: "
    ),
    "bge-m3 int8 (570MB)": lambda: Onnx("Xenova--bge-m3", "model_quantized.onnx", "cls"),
    "embeddinggemma-300m int8 (309MB)": lambda: Onnx(
        "onnx-community--embeddinggemma-300m-ONNX",
        "model_quantized.onnx",
        "sent",
        "task: search result | query: ",
        "title: none | text: ",
        out=1,
    ),
    "potion-multilingual-128M (model2vec static)": M2V,
}


def main():
    only = sys.argv[1:]
    for name, mk in models.items():
        if only and not any(o in name for o in only):
            continue
        try:
            m = mk()
        except Exception as e:
            print(name, "LOAD ERR", e)
            continue
        D = m.d(FACTS)
        Q = m.q([q for q, _ in QS])
        S = Q @ D.T
        ranks = [int((S[i] > S[i, g]).sum()) + 1 for i, (_, g) in enumerate(QS)]
        h1 = np.mean([r == 1 for r in ranks])
        h3 = np.mean([r <= 3 for r in ranks])
        mrr = np.mean([1 / r for r in ranks])
        xs = []
        for i in range(40):
            a = time.perf_counter()
            m.q([QS[i % len(QS)][0]])
            xs.append((time.perf_counter() - a) * 1000)
        xs = sorted(xs[5:])
        print(
            f"{name}: hit@1={h1:.2f} hit@3={h3:.2f} MRR={mrr:.2f} | 1-query encode p50={st.median(xs):.1f}ms p95={xs[int(0.95 * len(xs)) - 1]:.1f}ms | ranks={ranks}",
            flush=True,
        )


if __name__ == "__main__":
    main()
