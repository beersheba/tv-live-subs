"""Stream a 16 kHz mono WAV to Soniox real-time STT + translation and print the results,
in the same format as test_client.py, for comparing it with the local server.

    uv run python soniox_client.py rec.wav --src he --dst ru --out rec.soniox.jsonl

Needs SONIOX_API_KEY (environment or server/.env). The glossary (static + learned terms) goes
to Soniox as session context, so both sides get the same terms; --no-glossary turns that off.

Protocol (wss://stt-rt.soniox.com/transcribe-websocket, key in the Authorization header):
  config JSON first, then binary PCM; an empty text frame ends the audio. Results carry tokens:
  final source tokens (translation_status "original") followed by their translation
  ("translation"). A line here is one run of source tokens plus the translation run after it.
"""
import argparse
import asyncio
import json
import os
import time
import wave

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tvsubs_server.terms import TermStore
from tvsubs_server.translate import load_env

URL = "wss://stt-rt.soniox.com/transcribe-websocket"
MARKERS = {"<end>", "<fin>"}


def session_config(a: argparse.Namespace) -> dict:
    cfg = {
        "model": a.model,
        "audio_format": "pcm_s16le",
        "sample_rate": 16000,
        "num_channels": 1,
        "enable_endpoint_detection": True,
        "translation": {"type": "one_way", "target_language": a.dst},
    }
    if a.src != "auto":
        cfg["language_hints"] = [a.src]
        cfg["language_hints_strict"] = True
    if a.glossary:
        terms = TermStore(a.glossary, a.learned)
        lang = "he" if a.src == "auto" else a.src
        pairs = {**terms.static_for(lang), **terms.learned_for(lang)}
        if pairs:
            cfg["context"] = {
                "terms": list(pairs),
                "translation_terms": [{"source": s, "target": t} for s, t in pairs.items()],
            }
    if a.context:
        cfg.setdefault("context", {})["text"] = a.context
    return cfg


class Lines:
    """Groups final tokens into (source, translation) lines and prints/saves each one."""

    def __init__(self, t0: float, speed: float, out):
        self.t0, self.speed, self.out = t0, speed, out
        self.src: list[str] = []
        self.dst: list[str] = []
        self.audio_end: float | None = None
        self.n = 0

    def add(self, token: dict) -> None:
        text = token.get("text", "")
        if text in MARKERS:
            return
        if token.get("translation_status") == "translation":
            self.dst.append(text)
            return
        if self.dst:  # a new source run starts: the previous line is complete
            self.flush()
        self.src.append(text)
        if token.get("end_ms") is not None:
            self.audio_end = token["end_ms"] / 1000

    def flush(self) -> None:
        if not self.src and not self.dst:
            return
        t = time.monotonic() - self.t0
        text, translation = "".join(self.src).strip(), "".join(self.dst).strip()
        # How far behind the audio the line arrived, in audio seconds (the replay can run faster).
        lag = round(t * self.speed - self.audio_end, 2) if self.audio_end is not None else None
        print(f"[{t:5.1f}s] #{self.n} {text}\n{'':9}-> {translation}"
              + (f"  (lag {lag:.1f}s)" if lag is not None else ""), flush=True)
        if self.out:
            self.out.write(json.dumps({"t": round(t, 2), "lag": lag, "text": text,
                                       "translation": translation}, ensure_ascii=False) + "\n")
            self.out.flush()
        self.src, self.dst, self.audio_end = [], [], None
        self.n += 1


async def main() -> None:
    load_env()
    p = argparse.ArgumentParser()
    p.add_argument("wav")
    p.add_argument("--src", default="he", help="source language, or 'auto' for language identification")
    p.add_argument("--dst", default="ru")
    p.add_argument("--model", default=os.environ.get("SONIOX_MODEL", "stt-rt-v6"))
    p.add_argument("--url", default=os.environ.get("SONIOX_WS_URL", URL))
    p.add_argument("--glossary", default="glossary.txt")
    p.add_argument("--no-glossary", dest="glossary", action="store_const", const=None)
    p.add_argument("--learned", default="learned_terms.tsv")
    p.add_argument("--context", help="free-form background text for the session (e.g. 'Israeli TV news')")
    p.add_argument("--speed", type=float, default=1.0, help="replay faster than real time")
    p.add_argument("--out", help="also write the lines as JSONL (for compare.py)")
    a = p.parse_args()

    key = os.environ.get("SONIOX_API_KEY")
    if not key:
        raise SystemExit("SONIOX_API_KEY is not set (environment or server/.env)")
    with wave.open(a.wav) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2
        pcm = w.readframes(w.getnframes())

    out = open(a.out, "w", encoding="utf-8") if a.out else None
    async with connect(a.url, additional_headers={"Authorization": f"Bearer {key}"}) as ws:
        await ws.send(json.dumps(session_config(a), ensure_ascii=False))
        lines = Lines(time.monotonic(), a.speed, out)

        async def reader() -> str | None:
            """Collects lines until the session finishes; returns the error, if Soniox sent one."""
            try:
                async for m in ws:
                    d = json.loads(m)
                    if d.get("error_code"):
                        lines.flush()
                        return f"soniox error {d['error_code']}: {d.get('error_message')}"
                    for token in d.get("tokens", []):
                        if token.get("is_final"):
                            lines.add(token)
                    if d.get("finished"):
                        break
            except ConnectionClosed:
                pass
            lines.flush()
            return None

        r = asyncio.create_task(reader())
        chunk = 3200  # 100 ms
        for i in range(0, len(pcm), chunk):
            if r.done():
                break
            await ws.send(pcm[i:i + chunk])
            await asyncio.sleep(0.1 / a.speed)
        if not r.done():
            await ws.send("")  # end of audio: the server finalizes everything and sends "finished"
        error = await r
    if out:
        out.close()
    if error:
        raise SystemExit(error)


asyncio.run(main())
