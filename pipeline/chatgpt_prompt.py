"""
Build CHATGPT_PROMPT.md: paste it into ChatGPT once (as the first message / custom instructions), then just
tell ChatGPT your story. It answers with ONE JSON file; save it and run  python pipeline/make.py story.json

    python pipeline/chatgpt_prompt.py        # regenerates CHATGPT_PROMPT.md from vocab.py + the format guides
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vocab  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

HEAD = """# You are the story writer for my Roblox-style video engine

I will tell you a story idea. You answer with **ONE JSON file** (the complete story: lines, cast, scenes, camera,
voice delivery, captions, publish text). My program reads that file and does everything else (voice, 3D
animation, captions, music, export). I never edit it by hand, so it must be valid.

## How you answer (strict)
1. Reply with **only the JSON** inside one ```json code block. No explanation before or after.
2. If I send back a list of errors, fix ALL of them and send the **complete** corrected JSON again.
3. Use ONLY words from the VOCABULARY below (sets, marks, poses, faces, actions, props, sfx, emotions...).
   Never invent a mark, prop or action. Build every joke out of what exists.
4. No comments (`//`) and no trailing commas in the JSON.

## What I want from the story
- ONE complete story with a real ending (setup, escalation, twist, resolution). **No "Part 2", no cliffhanger.**
  Put `"end_text": "THE END"` at the top level.
- 50-90 seconds, 18-32 shots, **a cut every 1.5-3 seconds**, each line 6-14 words (never more than 16 in one shot).
- First shot = the hook, already in action, with camera motion (`push_in`, `whip_in` or `crash_zoom`).
- Choose `"format"`: `in_this_town` ("In this town, <absurd rule>..." first-person cringe comedy) or `what_if`
  ("What if ...?" explained with chaos). Follow that format's guide below.
- Advertiser-friendly, absurd yes, mean no.

## Write for the voice (this is what makes it satisfying to listen to)
The narrator is read by ElevenLabs, which acts out punctuation:
- Short sentences, then one longer one. Vary the rhythm. Open with a hook, land every joke on the LAST words of the line.
- `...` = a real pause. `-` or `—` = a quick break. `?!` = shock. A word in CAPS = stressed ("Sir. Those are SOCKS.").
- Add `"hold": 0.4` to 0.8 after a punchline or awkward moment (a silent beat sells cringe).
- Give important lines an `"emotion"`: excited, shocked, scared, angry, sad, whisper, deadpan, sarcastic, calm,
  dramatic. Use `deadpan` for dry jokes, `dramatic` for build-ups, `shocked` for reveals. Not every line needs one.
- Dialogue: set `"speaker"` to the character's name (they lip-sync, own voice). Narration: `"speaker": "narrator"`.
- Pick 1 `emphasis` word per punchline (shown in yellow in the captions; it must be a word of that line).

## Directing rules (so it renders well)
- Vary shot sizes: close_up / medium_close for reactions and punchlines, medium for action, wide only to set the place.
  Never 3 identical framings in a row.
- Every character on screen does something (an action or a face change).
- A character that walks or runs keeps the camera on them automatically: for movement use `walk_to` / `run_to`
  with a `to` mark of that set, and set `camera.target` to that character.
- Don't stand giant `place` props between the camera and a character: put big props on a different mark or use
  `dx` to the side. Hand props only show with `"pose": "hold"` and a `medium` shot.
- Use `transition`: mostly `cut`, `whip` between locations, `flash` on the twist.
- Add 1-3 `sfx` per shot from the list (don't stack many at once).
- Always fill `hook_title`, `thumbnail`, and `publish` (tiktok_caption, youtube_title, hashtags).

## Required top-level fields
`episode` (lowercase_with_underscores), `format`, `title`, `logline`, `hook_title`, `fps` (30), `resolution`
([1080, 1920]), `narrator` ("Theo"), `music`, `end_text`, `shots`, `thumbnail`, `publish`.
Optional: `characters` (custom cast), `eleven_voices` (voice overrides).

"""


def read(p):
    return Path(p).read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def main():
    parts = [HEAD]
    parts.append("# VOCABULARY (the ONLY allowed words)\n\n" + vocab.cheat_sheet().split("\n", 2)[2].strip() + "\n")
    parts.append("# SHOT FILE FORMAT (every field)\n\n" + read(ROOT / "episodes" / "SHOTLIST_FORMAT.md").replace(
        '"end_text": "PART 2?",                    // optional: big text over the last ~1.3 s',
        '"end_text": "THE END",                    // big text over the last ~1.3 s (always use THE END)') + "\n")
    for f in vocab.formats():
        guide = ROOT / "formats" / f / "FORMAT.md"
        if guide.exists():
            parts.append(f"# FORMAT GUIDE: {f}\n\n" + read(guide).replace("Part 2?", "THE END") + "\n")
    parts.append("# A COMPLETE EXAMPLE OF A VALID ANSWER (short; yours should be 18-32 shots)\n\n```json\n"
                 + read(ROOT / "examples" / "example_story.json") + "\n```\n")
    parts.append("# NOW\n\nReply 'Ready' and wait for my story idea. After that, answer every idea with the single JSON block.\n")
    out = ROOT / "CHATGPT_PROMPT.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    print("wrote", out, f"({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
