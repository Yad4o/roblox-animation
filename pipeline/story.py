"""
ONE FILE IN: a single story JSON (what ChatGPT writes for you) -> an episode folder the pipeline can render.

    python pipeline/story.py my_story.json            # check it (prints errors you can paste back to ChatGPT)
    python pipeline/make.py  my_story.json            # check + voice + render + edit, everything from that one file

The story file IS the episode's shots.json (format: episodes/SHOTLIST_FORMAT.md; the exact words ChatGPT may
use are in CHATGPT_PROMPT.md). Everything the system needs is inside it: title, narrator, cast, voices,
every shot with its line / set / camera / actions, music, hook title, publish captions.

The loader forgives what chat models usually get wrong: ```json fences, text before / after the JSON,
// comments, trailing commas, a wrong "episode" name (it is rewritten to match the folder).
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent


def _strip_comments(text):
    """Remove // and /* */ comments that are outside of strings."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True; out.append(ch)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def parse_story_text(text):
    """-> dict. Raises ValueError with a readable message."""
    text = text.lstrip("\ufeff").strip()
    fence = re.findall(r"```(?:json|JSON)?\s*(.*?)```", text, re.S)
    if fence:
        text = max(fence, key=len).strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object found in the file (it must start with { and end with })")
    text = text[a:b + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fixed = re.sub(r",(\s*[}\]])", r"\1", _strip_comments(text))
    try:
        return json.loads(fixed)
    except json.JSONDecodeError as e:
        lines = fixed.splitlines()
        ctx = lines[e.lineno - 1].strip()[:100] if 0 < e.lineno <= len(lines) else ""
        raise ValueError(f"invalid JSON: {e.msg} at line {e.lineno}, column {e.colno}: {ctx!r}") from None


def slug(s):
    s = re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")
    return s[:48] or "story"


def ingest(path, episodes_dir=None):
    """Read a story file, create episodes/<name>/shots.json. Returns (episode_dir, data)."""
    path = Path(path)
    data = parse_story_text(path.read_text(encoding="utf-8-sig"))
    name = slug(data.get("episode") or data.get("title") or path.stem)
    data["episode"] = name
    ep = Path(episodes_dir or ROOT / "episodes") / name
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "shots.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return ep, data


def check(ep):
    """Run the validator; returns (errors, warnings)."""
    import validate
    return validate.validate(ep)


def feedback(errors, warnings):
    """Text to paste back to ChatGPT."""
    if not errors:
        return ""
    lines = ["The story file has problems. Fix ALL of them and send me the complete corrected JSON file again"
             " (only the JSON, nothing else):", ""]
    lines += [f"- {e}" for e in errors]
    if warnings:
        lines += ["", "Also consider (not blocking):"] + [f"- {w}" for w in warnings]
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(sys.argv) < 2:
        sys.exit("usage: python pipeline/story.py my_story.json")
    try:
        ep, data = ingest(sys.argv[1])
    except ValueError as e:
        sys.exit(f"ERROR {e}\n\nSend this back to ChatGPT: 'Your JSON is invalid ({e}). Send the complete file again, JSON only.'")
    errs, warns = check(ep)
    print(f"episode folder: {ep}")
    for w in warns:
        print("WARN ", w)
    for e in errs:
        print("ERROR", e)
    if errs:
        print("\n--- paste this back to ChatGPT ---\n" + feedback(errs, warns))
        sys.exit(1)
    print("story OK: python pipeline/make.py", sys.argv[1])
