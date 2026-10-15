#!/usr/bin/env python3
"""
Final Meme Organizer, Smart Compressor & Metadata Builder.
Combines perceptual/hash deduplication, AI-extracted names/categories/tags,
lossless/near-lossless image & media compression, and full metadata export.
"""

import csv
import json
import re
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image, ImageOps

SOURCE_DIR = Path("/home/king/Desktop/memessorted/memes")
OUTPUT_DIR = Path("/home/king/Desktop/memessorted/sorted")
INDEX_PATH = Path("/home/king/.gemini/antigravity-cli/brain/ea0e00f5-d89f-4f2d-acac-ec25fc16ee88/scratch/meme_index.json")
LABELS_PATH = Path("/home/king/Desktop/memessorted/ai_labels.json")

VALID_FOLDERS = {
    "anime_manga",
    "reaction_no_text",
    "relatable_humor",
    "dark_edgy_humor",
    "wholesome_cute",
    "indian_desi",
    "quotes_mindset",
    "social_comments",
    "gaming_popculture",
    "tech_nerd",
    "shitpost_absurd",
}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".jgfhhfhfpeg"}
GIF_EXTS = {".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}


def sanitize_slug(name: str, fallback: str = "meme") -> str:
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    if len(slug) > 48:
        slug = slug[:48].rstrip("_")
    return slug or fallback


def is_opaque_image(im: Image.Image) -> bool:
    if im.mode in ("RGB", "L", "1"):
        return True
    if im.mode in ("RGBA", "LA"):
        alpha_band = im.getchannel("A")
        lo, _ = alpha_band.getextrema()
        return lo == 255
    if im.mode == "P":
        return "transparency" not in im.info
    return False


def compress_media(src: Path, dst: Path, ext: str, is_screenshot: bool) -> tuple[Path, int]:
    """
    Compress image/GIF/video without noticeable quality loss.
    Always verifies compressed output is strictly smaller than original;
    otherwise keeps original bytes untouched.
    """
    orig_size = src.stat().st_size
    dst.parent.mkdir(parents=True, exist_ok=True)

    if ext == ".jgfhhfhfpeg":
        dst = dst.with_suffix(".jpg")
        ext = ".jpg"

    if ext in IMAGE_EXTS:
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)
                opaque = is_opaque_image(im)

                if ext in (".jpg", ".jpeg"):
                    q = 88 if is_screenshot else 85
                    subs = 0 if is_screenshot else 2
                    im.convert("RGB").save(
                        dst, format="JPEG", quality=q, subsampling=subs, optimize=True, progressive=True
                    )
                elif ext == ".png":
                    if opaque and orig_size > 120_000:
                        # Opaque PNGs (mostly screenshots) compress ~75-85% smaller as 4:4:4 Q90 JPEG
                        jpg_dst = dst.with_suffix(".jpg")
                        im.convert("RGB").save(
                            jpg_dst, format="JPEG", quality=90, subsampling=0, optimize=True, progressive=True
                        )
                        if jpg_dst.stat().st_size < orig_size * 0.85:
                            return jpg_dst, jpg_dst.stat().st_size
                        jpg_dst.unlink(missing_ok=True)
                    im.save(dst, format="PNG", optimize=True)
                elif ext == ".webp":
                    im.save(dst, format="WEBP", quality=85, method=4)
                else:
                    shutil.copy2(src, dst)
        except Exception:
            shutil.copy2(src, dst)

    elif ext in GIF_EXTS and orig_size > 2_000_000:
        # Optimize large GIFs via 15fps + max 480px width + 128-color palette
        tmp_gif = dst.with_name(f".tmp_{dst.name}")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(src),
                    "-vf", "fps=15,scale='min(480,iw)':-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer",
                    str(tmp_gif),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )
            if tmp_gif.exists() and tmp_gif.stat().st_size < orig_size * 0.92:
                tmp_gif.replace(dst)
                return dst, dst.stat().st_size
        except Exception:
            pass
        finally:
            tmp_gif.unlink(missing_ok=True)
        shutil.copy2(src, dst)

    elif ext in VIDEO_EXTS and orig_size > 3_000_000:
        tmp_vid = dst.with_name(f".tmp_{dst.name}")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(src),
                    "-vcodec", "libx264", "-crf", "26", "-preset", "fast",
                    "-movflags", "+faststart", "-acodec", "aac", "-b:a", "128k",
                    str(tmp_vid),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=True,
            )
            if tmp_vid.exists() and tmp_vid.stat().st_size < orig_size * 0.90:
                tmp_vid.replace(dst)
                return dst, dst.stat().st_size
        except Exception:
            pass
        finally:
            tmp_vid.unlink(missing_ok=True)
        shutil.copy2(src, dst)

    else:
        shutil.copy2(src, dst)

    if not dst.exists() or dst.stat().st_size >= orig_size:
        shutil.copy2(src, dst)

    return dst, dst.stat().st_size


def main():
    index_items = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    labels = json.loads(LABELS_PATH.read_text(encoding="utf-8"))

    # Rebuild sorted output cleanly
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Prepare destination paths sequentially (to guarantee zero filename collisions)
    tasks = []
    used_paths: set[Path] = set()

    for idx, item in enumerate(index_items, 1):
        src = Path(item["abs_path"])
        ext = item["ext"]
        is_dup = item["is_duplicate"]
        mid = item["id"] or f"DUP_{idx:03d}"
        lbl = labels.get(mid, {}) if not is_dup else {}

        if is_dup:
            folder = "duplicates"
            slug = sanitize_slug(src.stem, f"dup_{idx:03d}")
            has_text = None
            is_screenshot = item["auto_source"] == "screenshot"
            caption = f"Duplicate of {item['duplicate_of']}"
        else:
            raw_folder = lbl.get("folder", "relatable_humor")
            folder = raw_folder if raw_folder in VALID_FOLDERS else "relatable_humor"
            slug = sanitize_slug(lbl.get("name", ""), mid.lower())
            has_text = bool(lbl.get("has_text", True))
            is_screenshot = bool(lbl.get("is_screenshot", False)) or (item["auto_source"] == "screenshot")
            caption = str(lbl.get("caption_summary", ""))[:120]

        if ext in GIF_EXTS:
            media_type = "gif"
        elif ext in VIDEO_EXTS:
            media_type = "video"
        elif is_screenshot:
            media_type = "screenshot"
        else:
            media_type = "downloaded"

        target_ext = ".jpg" if ext == ".jgfhhfhfpeg" else ext
        dst = OUTPUT_DIR / folder / f"{slug}{target_ext}"
        n = 2
        while dst in used_paths or dst.with_suffix(".jpg") in used_paths:
            dst = OUTPUT_DIR / folder / f"{slug}_{n}{target_ext}"
            n += 1
        used_paths.add(dst)

        tasks.append((item, src, dst, ext, mid, folder, media_type, is_screenshot, has_text, caption))

    # Also include hidden .comments/*.xml files in non_meme_metadata/
    xml_files = sorted(p for p in SOURCE_DIR.rglob("*.xml") if p.is_file())
    for xidx, xp in enumerate(xml_files, 1):
        rel = str(xp.relative_to(SOURCE_DIR))
        dst = OUTPUT_DIR / "non_meme_metadata" / f"{xidx:02d}_{xp.name}"
        item = {
            "rel_path": rel,
            "ext": ".xml",
            "sha256": "",
            "dhash": "",
            "width": 0,
            "height": 0,
            "orig_size": xp.stat().st_size,
            "is_duplicate": False,
            "duplicate_of": "",
        }
        tasks.append((item, xp, dst, ".xml", f"META_{xidx:02d}", "non_meme_metadata", "metadata_sidecar", False, False, "Original gThumb/Oplus XML comment file"))

    # Execute compression & file creation in parallel
    records = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(compress_media, src, dst, ext, is_scr): (item, mid, folder, media_type, is_scr, has_text, caption)
            for (item, src, dst, ext, mid, folder, media_type, is_scr, has_text, caption) in tasks
        }
        for fut in as_completed(future_map):
            item, mid, folder, media_type, is_scr, has_text, caption = future_map[fut]
            final_dst, comp_size = fut.result()
            orig_size = item["orig_size"]
            savings = round((1 - comp_size / orig_size) * 100, 2) if orig_size > 0 else 0.0
            records.append(
                {
                    "id": mid,
                    "original_path": item["rel_path"],
                    "new_path": str(final_dst.relative_to(OUTPUT_DIR)),
                    "filename": final_dst.name,
                    "folder": folder,
                    "source_type": media_type,
                    "is_screenshot": is_scr,
                    "has_text": has_text,
                    "caption_summary": caption,
                    "is_duplicate": item["is_duplicate"],
                    "duplicate_of": item["duplicate_of"],
                    "width": item["width"],
                    "height": item["height"],
                    "dhash": item["dhash"],
                    "sha256": item["sha256"],
                    "original_size_bytes": orig_size,
                    "compressed_size_bytes": comp_size,
                    "savings_percent": savings,
                }
            )

    records.sort(key=lambda r: r["id"])

    with open(OUTPUT_DIR / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)

    with open(OUTPUT_DIR / "metadata.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    orig_total = sum(r["original_size_bytes"] for r in records)
    comp_total = sum(r["compressed_size_bytes"] for r in records)
    saved_mb = (orig_total - comp_total) / (1024 * 1024)
    pct = (1 - comp_total / orig_total) * 100 if orig_total else 0

    print(f"Organized {len(records)} total files into {OUTPUT_DIR}")
    print(f"Total size: {orig_total/(1024*1024):.2f} MB -> {comp_total/(1024*1024):.2f} MB (saved {saved_mb:.2f} MB / {pct:.1f}%)")
    print("Folder counts:", dict(sorted(Counter(r["folder"] for r in records).items())))
    print("Source types:", dict(sorted(Counter(r["source_type"] for r in records).items())))


if __name__ == "__main__":
    main()
