# Story -> video in 3 steps (one file in)

## What the system needs as input
**ONE file: a story `.json`.** Nothing else. It holds the whole story: title, narrator, every line of voice-over,
which scene / characters / camera / actions / voice emotion each shot uses, music, captions, publish text.
Everything else (voice, animation, captions, music, export) is automatic.

Also needed once on your PC: Blender 5.x, Python 3.11+, `pip install -r requirements.txt`, and your ElevenLabs key in
`.env` (`ELEVENLABS_API_KEY=...`, see `.env.example`; without it the free Edge voice is used).
Optional: `ffmpeg` on PATH (`winget install ffmpeg`) makes the voices cleaner and evenly loud.

## 1. Get the file from ChatGPT
1. Paste the whole of **`CHATGPT_PROMPT.md`** into ChatGPT once (new chat, or a Project's instructions).
2. Tell it your story in plain words. It answers with one JSON block. Save it as `my_story.json`.
3. Check it: `python pipeline/story.py my_story.json`. If it prints errors, paste the "paste this back to ChatGPT"
   block into the chat; it sends a fixed file.
(Regenerate the prompt after engine changes: `python pipeline/chatgpt_prompt.py`.)

## 2. Make the video
```
python pipeline/make.py my_story.json --draft     # quickest look at the story (small, 10 fps frames, no shadows)
python pipeline/make.py my_story.json             # preview (45% size, 15 fps frames, cheap shadows)
python pipeline/make.py my_story.json --final     # 1080x1920, publish package in publish/<episode>/
```
It prints live progress with an ETA while rendering. If the laptop sleeps or Blender crashes, run the **same command
again**: voice lines are cached (no ElevenLabs credits wasted) and frames already rendered are skipped.
Other flags: `--smooth` (preview at 30 fps), `--sheet` (one still per shot to check framing), `--from raw`, `--only voice`.

## 3. Upload
Preview: `episodes/<episode>/out/<episode>_preview.mp4` (or `_draft`). Final: `publish/<episode>/`.
