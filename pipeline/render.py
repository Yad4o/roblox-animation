"""
Render helper, run on a built episode file:
    blender -b <ep>/<ep>.blend --python pipeline/render.py -- raw   draft|preview|final
    blender -b <ep>/<ep>.blend --python pipeline/render.py -- raw   preview smooth   # preview at the full 30 fps
    blender -b <ep>/<ep>.blend --python pipeline/render.py -- sheet            # one still per shot -> render/sheet/
    blender -b <ep>/<ep>.blend --python pipeline/render.py -- thumb  <frame>   # full-res still -> render/thumb.png

Speed (low-end laptops):
  draft    324x576, 3 samples, no shadows, no depth of field, every 3rd frame   (~10x faster than the old preview)
  preview  45% size, 6 samples, cheap shadows, no depth of field, every 2nd frame    (~4-6x faster than the old preview)
  final    1080x1920, 48 samples, raytraced reflections, every frame (one mp4, as before)
draft / preview write numbered JPEG frames into render/raw_<q>/ and can be RESUMED: run the same
command again after a crash / sleep and only the missing frames are rendered. When the render is done the
skipped frames are filled by repeating the previous one, so edit.py still sees a full 30 fps clip.
Progress with an ETA is printed every few frames ("PROGRESS ..." lines).
"""
import bpy, os, sys, json, shutil, time

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
mode = argv[0] if argv else "raw"
sc = bpy.context.scene
r = sc.render
ep = os.path.dirname(bpy.data.filepath)
out_dir = os.path.join(ep, "render")
os.makedirs(out_dir, exist_ok=True)

# pct = resolution %, samples = EEVEE AA samples, rt = raytracing, shadows, dof, step = render every Nth frame
QUALITY = {
    "draft":   dict(pct=30, samples=3,  rt=False, shadows=False, dof=False, step=3, shadow_steps=1),
    "preview": dict(pct=45, samples=6,  rt=False, shadows=True,  dof=False, step=2, shadow_steps=2),
    "final":   dict(pct=100, samples=48, rt=True,  shadows=True,  dof=True,  step=1, shadow_steps=6),
    "hd":      dict(pct=75, samples=6,  rt=False, shadows=True,  dof=False, step=1, shadow_steps=3),   # "final lite"
    "sheet":   dict(pct=25, samples=4,  rt=False, shadows=True,  dof=False, step=1, shadow_steps=1),
    "thumb":   dict(pct=100, samples=64, rt=True,  shadows=True,  dof=True,  step=1, shadow_steps=6),
}


def _set(obj, name, value):
    """Set an attribute if this Blender version has it (EEVEE option names move between releases)."""
    try:
        if hasattr(obj, name):
            setattr(obj, name, value)
            return True
    except Exception:
        pass
    return False


def apply(q):
    r.resolution_percentage = q["pct"]
    e = sc.eevee
    _set(e, "taa_render_samples", q["samples"])
    _set(e, "use_raytracing", q["rt"])
    _set(e, "shadow_pool_size", "1024")
    _set(e, "use_shadows", q["shadows"])
    _set(e, "shadow_ray_count", 1)
    _set(e, "shadow_step_count", q["shadow_steps"])
    _set(e, "use_volumetric_shadows", False)
    _set(e, "light_threshold", 0.05 if q["samples"] < 20 else 0.01)   # skip lights that add almost nothing
    r.use_motion_blur = False
    if not q["dof"]:                       # depth of field is one of the most expensive things in EEVEE
        for cam in bpy.data.cameras:
            cam.dof.use_dof = False
    if q["samples"] < 20:
        _set(r, "filter_size", 1.0)
        _set(r, "use_simplify", True)
        _set(r, "simplify_subdivision_render", 1)
    _set(r, "use_persistent_data", True)   # keep the scene in memory between frames
    _set(r, "use_compositing", False)      # nothing to composite / sequence in the raw render
    _set(r, "use_sequencer", False)


def still(frame, path):
    try:
        r.image_settings.media_type = 'IMAGE'
    except Exception:
        pass
    r.image_settings.file_format = 'PNG'
    sc.frame_set(frame)
    r.filepath = path
    bpy.ops.render.render(write_still=True)


def install_progress(total, t0, first, step):
    """Print 'PROGRESS done/total ... ETA' as frames finish (make.py shows these live)."""
    state = {"done": 0, "t": t0}

    def post(scene, *a):
        state["done"] += 1
        d = state["done"]
        if d == 1 or d % 3 == 0 or d == total:
            el = time.time() - t0
            eta = el / d * (total - d)
            print(f"PROGRESS {d}/{total} frames  elapsed {el / 60:.1f} min  ETA {eta / 60:.1f} min", flush=True)

    bpy.app.handlers.render_post.append(post)


def fill_skipped(frames_dir, first, last):
    """Repeat the previous rendered frame into the frames that were skipped (frame_step > 1)."""
    have = {int(f[2:6]): f for f in os.listdir(frames_dir) if f.startswith("f_") and f.endswith(".jpg") and len(f) == 10}
    prev, made = None, 0
    for n in range(first, last + 1):
        if n in have:
            prev = have[n]
            continue
        if prev is None:
            continue
        shutil.copyfile(os.path.join(frames_dir, prev), os.path.join(frames_dir, f"f_{n:04d}.jpg"))
        made += 1
    return made


if mode == "raw":
    qname = argv[1] if len(argv) > 1 else "preview"
    smooth = "smooth" in argv
    lite = qname == "final" and "lite" in argv      # 1080x1920 final made from 810x1440 frames, every frame, resumable
    q = dict(QUALITY["hd" if lite else qname])
    apply(q)
    if qname == "final" and not lite:
        # one mp4 at every frame, exactly as before
        r.filepath = os.path.join(out_dir, f"raw_{qname}.mp4")
        try:
            r.ffmpeg.ffmpeg_preset = 'GOOD'
        except Exception:
            pass
        print(f"RENDER raw {qname} {sc.frame_start}-{sc.frame_end} -> {r.filepath}", flush=True)
        install_progress(sc.frame_end - sc.frame_start + 1, time.time(), sc.frame_start, 1)
        bpy.ops.render.render(animation=True)
        print("DONE", r.filepath, flush=True)
    else:
        step = 1 if smooth else q["step"]
        frames_dir = os.path.join(out_dir, f"raw_{qname}")
        os.makedirs(frames_dir, exist_ok=True)
        try:
            r.image_settings.media_type = 'IMAGE'
        except Exception:
            pass
        r.image_settings.file_format = 'JPEG'
        r.image_settings.quality = 88
        r.image_settings.color_mode = 'RGB'
        r.use_file_extension = True
        r.use_overwrite = False            # resume: frames that already exist are skipped
        r.use_placeholder = False
        sc.frame_step = step               # frame_step lives on the scene, not on render settings
        r.filepath = os.path.join(frames_dir, "f_")
        todo = [f for f in range(sc.frame_start, sc.frame_end + 1, step)
                if not os.path.exists(os.path.join(frames_dir, f"f_{f:04d}.jpg"))]
        print(f"RENDER raw {qname} every {step}th frame {sc.frame_start}-{sc.frame_end}: "
              f"{len(todo)} to render, {(sc.frame_end - sc.frame_start) // step + 1 - len(todo)} already done "
              f"-> {frames_dir}", flush=True)
        if todo:
            install_progress(len(todo), time.time(), sc.frame_start, step)
            bpy.ops.render.render(animation=True)
        made = fill_skipped(frames_dir, sc.frame_start, sc.frame_end)
        print(f"filled {made} skipped frames", flush=True)
        print("DONE", frames_dir, flush=True)
elif mode == "sheet":
    apply(QUALITY["sheet"])
    sheet = os.path.join(out_dir, "sheet")
    os.makedirs(sheet, exist_ok=True)
    marks = sorted(sc.timeline_markers, key=lambda m: m.frame)
    ends = [m.frame for m in marks[1:]] + [sc.frame_end + 1]
    info = []
    for m, e in zip(marks, ends):
        f = (m.frame + e) // 2 if len(argv) < 2 else min(e - 1, m.frame + int(argv[1]))
        p = os.path.join(sheet, f"{m.name}.png")
        still(f, p)
        info.append({"id": m.name, "frame": f, "png": p})
    with open(os.path.join(sheet, "sheet.json"), "w") as fh:
        json.dump(info, fh, indent=1)
    print("DONE sheet", len(info), flush=True)
elif mode == "thumb":
    apply(QUALITY["thumb"])
    still(int(argv[1]) if len(argv) > 1 else 1, os.path.join(out_dir, "thumb.png"))
    print("DONE thumb", flush=True)
