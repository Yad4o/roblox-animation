"""
Voiceover: per-shot narration/dialogue -> audio clips + word timings -> timing.json (re-times the episode).

    python pipeline/voiceover.py episodes/<ep>
    python pipeline/voiceover.py episodes/<ep> --only s10,s12     # regenerate some shots
    python pipeline/voiceover.py episodes/<ep> --engine edge       # force an engine
    python pipeline/voiceover.py --list-voices

Engines
  elevenlabs  natural, expressive (needs ELEVENLABS_API_KEY in .env; cast in public/audio/eleven_voices.json)
  edge        free Microsoft Edge TTS (fallback)
Choice: --engine > shots.json "tts" > format.json "tts" > elevenlabs if a key is set, else edge.

Outputs (in the episode folder):
    audio/<shot>.mp3       one clip per shot that has text
    timing.json            real shot start/duration + every word's absolute time (captions + lip sync)
    narration_preview.mp3  all clips back-to-back, just for listening
"""
import argparse, asyncio, json, os, re, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eleven  # noqa: E402
import vocab   # noqa: E402  (VOICE_EMOTIONS)

ROOT = Path(__file__).resolve().parent.parent

# Edge TTS cast: speaker -> (voice, rate, pitch). Overridden by format.json / shots.json "voices".
VOICES = {
    "narrator": ("en-US-RogerNeural", "+14%", "+10Hz"),
    "Theo":     ("en-US-AndrewNeural", "+10%", "+4Hz"),
    "Max":      ("en-US-GuyNeural", "+10%", "+2Hz"),
    "Lily":     ("en-US-AnaNeural", "+6%", "+0Hz"),
    "Mom":      ("en-US-EmmaNeural", "+6%", "+0Hz"),
    "Dad":      ("en-US-ChristopherNeural", "+4%", "-4Hz"),
    "King":     ("en-GB-RyanNeural", "-4%", "-8Hz"),
    "Officer":  ("en-US-EricNeural", "-6%", "-10Hz"),
    "Noob":     ("en-US-RogerNeural", "+14%", "+10Hz"),
}
ELEVEN_CFG = ROOT / "public" / "audio" / "eleven_voices.json"
BITRATE = {"edge": 48000, "elevenlabs": 128000}
LEAD_IN = 0.08               # silence before speech starts inside a shot
TAIL = 0.22                  # breathing room after the last word
TAIL_BEFORE_FADE = 0.5       # extra hold before fade_black transitions
MIN_SHOT = 0.9               # never cut faster than this


def auto_emotion(text):
    """A line the writer clearly shouts / trails off gets a matching delivery without any extra field."""
    words = re.findall(r"[A-Za-z']+", text)
    shout = [w for w in words if len(w) >= 3 and w.isupper()]
    if "?!" in text or "!!" in text or (text.count("!") >= 1 and shout):
        return "excited"
    if "..." in text and len(words) <= 8:
        return "dramatic"
    return None


def with_emotion(settings, emotion):
    """Deltas from vocab.VOICE_EMOTIONS on top of a speaker's ElevenLabs settings (clamped to valid ranges)."""
    e = vocab.VOICE_EMOTIONS.get(emotion)
    if not e:
        return settings
    out = dict(settings)
    out["stability"] = round(min(0.95, max(0.1, out.get("stability", 0.5) + e["stability"])), 3)
    out["style"] = round(min(1.0, max(0.0, out.get("style", 0.3) + e["style"])), 3)
    out["speed"] = round(min(1.2, max(0.7, out.get("speed", 1.0) + e["speed"])), 3)
    return out


# Voice polish (needs ffmpeg on PATH; skipped quietly without it): cleaner low end, clearer presence,
# even loudness, so every line sits at the same comfortable level over the music. Timing is unchanged.
GLOBAL_PITCH = float(os.environ.get("VOICE_PITCH", "0") or 0)    # semitones for every speaker (make.py --pitch N)
POLISH_AF = ("highpass=f=75,equalizer=f=220:t=q:w=1.0:g=-1.5,equalizer=f=3500:t=q:w=1.2:g=2.5,"
             "equalizer=f=9000:t=h:w=0.7:g=1.5,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=4,"
             "loudnorm=I=-15:TP=-1.5:LRA=8")


def pitch_af(semitones):
    """Pitch shift that keeps the duration (so lip-sync / captions / timing stay exact)."""
    if not semitones:
        return ""
    f = 2 ** (semitones / 12.0)
    return f"asetrate=44100*{f:.6f},aresample=44100,atempo={1 / f:.6f},"


def process(src, dst, semitones=0.0, do_polish=True):
    """src (untouched TTS audio) -> dst with pitch shift and/or polish. Returns True if ffmpeg did the work."""
    ff = shutil.which("ffmpeg")
    if not ff or (not semitones and not do_polish):
        if src != dst:
            shutil.copyfile(src, dst)
        return False
    af = pitch_af(semitones) + (POLISH_AF if do_polish else "anull")
    tmp = dst.with_name(dst.stem + ".tmp.mp3")
    try:
        r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(src), "-af", af, "-ar", "44100",
                            "-b:a", "192k", str(tmp)], capture_output=True, timeout=180)
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
            tmp.replace(dst)
            return True
    except Exception:
        pass
    if tmp.exists():
        tmp.unlink()
    if src != dst:
        shutil.copyfile(src, dst)
    return False


def polish(mp3):                       # kept for older callers
    return process(mp3, mp3, 0.0, True)


async def synth_edge(text, voice, rate, pitch):
    import edge_tts
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    audio, words = bytearray(), []
    async for ch in com.stream():
        if ch["type"] == "audio":
            audio.extend(ch["data"])
        elif ch["type"] == "WordBoundary":
            t0 = ch["offset"] / 1e7
            words.append((ch["text"], t0, t0 + ch["duration"] / 1e7))
    return bytes(audio), words


def pick_engine(data, fmt_json, forced):
    eng = forced or data.get("tts") or fmt_json.get("tts") or ("elevenlabs" if eleven.available() else "edge")
    if eng == "elevenlabs" and not eleven.available():
        print("! ElevenLabs requested but no ELEVENLABS_API_KEY in .env -> using edge")
        eng = "edge"
    return eng


def eleven_cast(data):
    cfg = json.loads(ELEVEN_CFG.read_text(encoding="utf-8"))
    cast = dict(cfg["voices"])
    for name, spec in data.get("characters", {}).items():
        if "eleven_voice" in spec:
            cast[name] = spec["eleven_voice"]
        elif name not in cast and spec.get("base") in cast:
            cast[name] = cast[spec["base"]]
    for k, v in data.get("eleven_voices", {}).items():
        cast[k] = {**cast.get(k, {}), **v}
    return data.get("eleven_model", cfg.get("model", "eleven_multilingual_v2")), cast


async def main(ep_dir, only=frozenset(), force=False, engine=None):
    ep = Path(ep_dir)
    data = json.loads((ep / "shots.json").read_text(encoding="utf-8"))
    out = ep / "audio"
    out.mkdir(exist_ok=True)
    narrator = data.get("narrator", "Theo")
    fp = ROOT / "formats" / data.get("format", "_") / "format.json"
    fmt_json = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    eng = pick_engine(data, fmt_json, engine)
    print("tts engine:", eng)

    voices = dict(VOICES)
    voices.update({k: tuple(v) for k, v in fmt_json.get("voices", {}).items()})
    voices.update({k: tuple(v) for k, v in data.get("voices", {}).items()})
    for name, spec in data.get("characters", {}).items():
        if "voice" in spec:
            voices[name] = tuple(spec["voice"])
    if eng == "elevenlabs":
        model, cast = eleven_cast(data)

    shots = data["shots"]
    texts = [(s.get("text") or "").strip() for s in shots]
    sem = asyncio.Semaphore(2 if eng == "elevenlabs" else 4)
    results = {}
    bill = {"lines": 0, "chars": 0}
    can_polish = shutil.which("ffmpeg") is not None
    if GLOBAL_PITCH and not can_polish:
        print("! pitch needs ffmpeg (not found): pitch change skipped")
    if not can_polish:
        print("(voice polish skipped: ffmpeg not found on PATH. Install it - e.g. `winget install ffmpeg` - for cleaner, evenly loud voices)")

    async def do(i, shot):
        sid, text = shot["id"], texts[i]
        if not text:
            return
        mp3 = out / f"{sid}.mp3"
        src = out / f"{sid}.src.mp3"         # the untouched TTS audio: pitch / polish are re-applied from it for free
        meta = out / f"{sid}.json"
        spk = shot.get("speaker", "narrator")
        if eng == "elevenlabs":
            v = cast.get(spk) or cast["narrator"]
            settings = {k: v[k] for k in ("stability", "similarity_boost", "style", "speed", "use_speaker_boost") if k in v}
            emo = shot.get("emotion") or auto_emotion(text)
            if emo and emo != "none":
                settings = with_emotion(settings, emo)
            # neighbouring lines of the same speaker give the model the flow of the story
            prev_t = next((texts[j] for j in range(i - 1, -1, -1) if texts[j] and shots[j].get("speaker", "narrator") == spk), None)
            next_t = next((texts[j] for j in range(i + 1, len(shots)) if texts[j] and shots[j].get("speaker", "narrator") == spk), None)
            key = f"eleven|{model}|{v['voice']}|{json.dumps(settings, sort_keys=True)}|{text}"
            st = round(GLOBAL_PITCH + float(v.get("pitch", 0.0)), 2)      # semitones, applied after TTS (no credits)
        else:
            st = 0.0
            voice, rate, pitch = voices.get(spk, voices["narrator"])
            key = f"{voice}|{rate}|{pitch}|{text}"
        if not force and sid not in only and mp3.exists() and meta.exists():
            cached = json.loads(meta.read_text(encoding="utf-8"))
            if cached.get("key") == key:          # same text + voice -> reuse (no API call)
                if (can_polish and not cached.get("polished")) or round(cached.get("pitch", 0.0), 2) != st:
                    if not src.exists():
                        if round(cached.get("pitch", 0.0), 2) != 0.0:
                            pass                  # cannot undo an old shift without the source: regenerate below
                        else:
                            shutil.copyfile(mp3, src)
                    if src.exists():
                        cached["polished"] = process(src, mp3, st, can_polish)
                        cached["pitch"] = st
                        meta.write_text(json.dumps(cached, indent=1), encoding="utf-8")
                        results[sid] = cached
                        return
                else:
                    results[sid] = cached
                    return
        bill["lines"] += 1
        bill["chars"] += len(text)
        async with sem:
            for attempt in range(3):
                try:
                    if eng == "elevenlabs":
                        vid = eleven.resolve_voice(v["voice"])
                        audio, words = await asyncio.to_thread(eleven.tts, text, vid, model, settings, prev_t, next_t)
                    else:
                        audio, words = await synth_edge(text, voice, rate, pitch)
                    break
                except KeyError:
                    raise
                except Exception:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1.5)
        src.write_bytes(audio)
        info = {"key": key, "engine": eng, "speaker": spk, "audio_len": round(len(audio) * 8 / BITRATE[eng], 3),
                "words": [[w, round(a, 3), round(b, 3)] for w, a, b in words]}
        info["polished"] = process(src, mp3, st, can_polish)
        info["pitch"] = st
        meta.write_text(json.dumps(info, indent=1), encoding="utf-8")
        results[sid] = info
        print(f"  {sid} {spk:9s} {info['audio_len']:5.2f}s  {text[:60]}")

    await asyncio.gather(*(do(i, s) for i, s in enumerate(shots)))
    if bill["lines"]:
        print(f"generated {bill['lines']} line(s), {bill['chars']} characters"
              f"{' (ElevenLabs credits)' if eng == 'elevenlabs' else ''}; unchanged lines were reused from the cache")

    # ---- re-time
    t = 0.0
    timing = {"episode": data["episode"], "fps": data["fps"], "narrator": narrator, "engine": eng, "shots": []}
    preview = bytearray()
    for s in shots:
        sid = s["id"]
        info = results.get(sid)
        if info:
            # TTS clips can carry trailing silence, so time the shot from the last word
            speech_end = info["words"][-1][2] if info["words"] else info["audio_len"]
            tail = TAIL_BEFORE_FADE if s.get("transition") == "fade_black" else TAIL
            dur = max(MIN_SHOT, LEAD_IN + speech_end + tail + s.get("hold", 0.0))
            words = [{"w": w, "t0": round(t + LEAD_IN + a, 3), "t1": round(t + LEAD_IN + b, 3)} for w, a, b in info["words"]]
            preview.extend((out / f"{sid}.mp3").read_bytes())
        else:
            dur, words = s.get("duration", 1.5) + s.get("hold", 0.0), []
        dur = round(dur, 3)
        timing["shots"].append({
            "id": sid, "start": round(t, 3), "duration": dur,
            "start_frame": round(t * data["fps"]) + 1, "frames": max(1, round(dur * data["fps"])),
            "speaker": s.get("speaker", "narrator"),
            "audio": f"audio/{sid}.mp3" if info else None,
            "audio_start": round(t + LEAD_IN, 3) if info else None,
            "words": words,
        })
        t += dur
    timing["total"] = round(t, 3)
    timing["total_frames"] = round(t * data["fps"])
    (ep / "timing.json").write_text(json.dumps(timing, indent=1, ensure_ascii=False), encoding="utf-8")
    (ep / "narration_preview.mp3").write_bytes(bytes(preview))
    print(f"\nTotal {t:.1f}s ({timing['total_frames']} frames @ {data['fps']}fps), engine {eng}")
    print("wrote", ep / "timing.json")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("episode_dir", nargs="?")
    ap.add_argument("--only", default="", help="comma-separated shot ids to regenerate")
    ap.add_argument("--force", action="store_true", help="regenerate every clip")
    ap.add_argument("--engine", choices=["elevenlabs", "edge"])
    ap.add_argument("--list-voices", action="store_true")
    ap.add_argument("--pitch", type=float, help="semitones for every speaker, e.g. -2 deeper, +2 higher (free, no credits)")
    ap.add_argument("--pitch-demo", default="", help='comma list of semitones: write sample clips of one line, e.g. "-3,-1.5,0,1.5,3"')
    ap.add_argument("--shot", default="", help="shot id for --pitch-demo (default: first line)")
    a = ap.parse_args()
    if a.pitch is not None:
        GLOBAL_PITCH = a.pitch
    if a.pitch_demo:
        ep = Path(a.episode_dir)
        tim = json.loads((ep / "timing.json").read_text(encoding="utf-8"))
        sh = next((x for x in tim["shots"] if x["audio"] and (not a.shot or x["id"] == a.shot)), None)
        if not sh:
            sys.exit("no voiced shot found: run the voice stage first")
        base = ep / "audio" / f"{sh['id']}.src.mp3"
        base = base if base.exists() else ep / "audio" / f"{sh['id']}.mp3"
        demo = ep / "audio" / "pitch_demo"
        demo.mkdir(exist_ok=True)
        for x in [float(v) for v in a.pitch_demo.split(",") if v.strip()]:
            dst = demo / f"{sh['id']}_{x:+g}.mp3"
            process(base, dst, x, True)
            print(dst)
        sys.exit(0)
    if a.list_voices:
        print("edge cast:")
        for k, v in VOICES.items():
            print(f"  {k:9s} {v}")
        print("elevenlabs cast (public/audio/eleven_voices.json):")
        for k, v in json.loads(ELEVEN_CFG.read_text(encoding="utf-8"))["voices"].items():
            print(f"  {k:9s} {v}")
        print("elevenlabs key:", "found" if eleven.available() else "missing (.env ELEVENLABS_API_KEY=...)")
        sys.exit(0)
    if not a.episode_dir:
        ap.error("episode_dir required")
    asyncio.run(main(a.episode_dir, set(filter(None, a.only.split(","))), a.force, a.engine))
