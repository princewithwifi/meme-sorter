#!/usr/bin/env python3
"""
Meme Organizer, Deduplicator, Compressor & Metadata Generator.
Processes memes from a source directory into a structured output directory
without modifying the original files.
"""

import csv
import hashlib
import json
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

SOURCE_DIR = Path("/home/king/Desktop/memessorted/memes")
OUTPUT_DIR = Path("/home/king/Desktop/memessorted/sorted")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".jgfhhfhfpeg"}
GIF_EXTS = {".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}

SCREENSHOT_RE = re.compile(r"(screenshot|screen_?shot|scrn|capture|snap)", re.I)
DOWNLOAD_RE = re.compile(
    r"(download|fb_img|whatsapp|wa\d+|reddit|pinterest|tumblr|twitter|x_|ig_|insta|images \(\d+\)|^[0-9a-f]{16,}$)",
    re.I,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """Compute 64-bit difference hash (dHash) as hex string."""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    arr = np.asarray(gray, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = diff.flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(b)
    return f"{val:016x}"


def hamming_distance(h1: str, h2: str) -> int:
    return (int(h1, 16) ^ int(h2, 16)).bit_count()


def detect_caption_bar(img: Image.Image) -> bool:
    """Heuristic: check if top or bottom 15% of image is a uniform white/black caption bar."""
    try:
        small = img.convert("L").resize((64, 64), Image.Resampling.BILINEAR)
        arr = np.asarray(small, dtype=np.float32)
        top = arr[:10, :]
        bottom = arr[-10:, :]
        for band in (top, bottom):
            std = float(np.std(band))
            mean = float(np.mean(band))
            # Uniformly bright (white bar) or uniformly dark (black bar)
            if std < 35.0 and (mean > 210.0 or mean < 45.0):
                return True
    except Exception:
        pass
    return False


def detect_source_type(path: Path, ext: str, width: int, height: int) -> str:
    name = path.stem
    if ext in GIF_EXTS:
        return "gif"
    if ext in VIDEO_EXTS:
        return "video"
    if ext not in IMAGE_EXTS:
        return "other"
    if SCREENSHOT_RE.search(name):
        return "screenshot"
    if DOWNLOAD_RE.search(name):
        return "downloaded"
    # Common phone/desktop screenshot aspect ratios with PNG
    if ext == ".png" and width > 0 and height > 0:
        ratio = max(width, height) / min(width, height)
        if 1.7 <= ratio <= 2.3 and min(width, height) >= 720:
            return "screenshot"
    return "downloaded"


def clean_stem(stem: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_-")
    if len(cleaned) > 40:
        cleaned = cleaned[:40].rstrip("_-")
    return cleaned.lower() or "meme"


def is_meaningful_name(stem: str) -> bool:
    """Return True if filename looks human-named rather than random hash/timestamp."""
    if re.fullmatch(r"[0-9a-f_-]{12,}", stem, re.I):
        return False
    if re.fullmatch(r"(img|dsc|screenshot|fb_img|wa|vid|pxl)?[_-]?\d+([_-]\d+)*", stem, re.I):
        return False
    if len(stem) < 3:
        return False
    return True


def compress_and_save_image(src: Path, dst: Path, ext: str) -> tuple[Path, int]:
    """
    Save image to dst with near-lossless compression.
    Returns (final_dst_path, compressed_size_bytes).
    Only uses compressed version if it is smaller than original.
    """
    orig_size = src.stat().st_size
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Fix typoed extension
    if ext == ".jgfhhfhfpeg":
        dst = dst.with_suffix(".jpg")
        ext = ".jpg"

    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)

            if ext in (".jpg", ".jpeg"):
                rgb = im.convert("RGB")
                rgb.save(dst, format="JPEG", quality=85, optimize=True, progressive=True)
            elif ext == ".png":
                if not has_alpha and orig_size > 200_000:
                    # Convert large opaque PNGs to high-quality JPEG for big savings
                    jpg_dst = dst.with_suffix(".jpg")
                    im.convert("RGB").save(jpg_dst, format="JPEG", quality=88, optimize=True, progressive=True)
                    if jpg_dst.stat().st_size < orig_size:
                        return jpg_dst, jpg_dst.stat().st_size
                    jpg_dst.unlink(missing_ok=True)
                im.save(dst, format="PNG", optimize=True)
            elif ext == ".webp":
                im.save(dst, format="WEBP", quality=85, method=4)
            else:
                shutil.copy2(src, dst)
    except Exception:
        shutil.copy2(src, dst)

    if dst.exists() and dst.stat().st_size >= orig_size:
        # Compression didn't help; keep original bytes
        shutil.copy2(src, dst)

    return dst, dst.stat().st_size


def main():
    if not SOURCE_DIR.exists():
        raise SystemExit(f"Source directory not found: {SOURCE_DIR}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in SOURCE_DIR.rglob("*") if p.is_file())
    print(f"Found {len(files)} files in {SOURCE_DIR}")

    seen_sha256: dict[str, str] = {}
    dhash_clusters: list[tuple[str, int]] = []  # (representative_dhash, cluster_id)
    next_cluster_id = 1

    records = []
    total_orig_bytes = 0
    total_comp_bytes = 0
    dup_count = 0

    for idx, src in enumerate(files, 1):
        ext = src.suffix.lower()
        orig_size = src.stat().st_size
        total_orig_bytes += orig_size
        sha = sha256_file(src)

        is_dup = sha in seen_sha256
        dup_of = seen_sha256.get(sha, "")
        if not is_dup:
            seen_sha256[sha] = str(src.relative_to(SOURCE_DIR))
        else:
            dup_count += 1

        width = height = 0
        dhash = ""
        has_caption = False
        cluster_id = None

        if ext in IMAGE_EXTS:
            try:
                with Image.open(src) as im:
                    width, height = im.size
                    dhash = compute_dhash(im)
                    has_caption = detect_caption_bar(im)
            except Exception:
                pass

        if dhash and not is_dup:
            # Find matching template cluster (Hamming distance <= 8)
            for rep_hash, cid in dhash_clusters:
                if hamming_distance(dhash, rep_hash) <= 8:
                    cluster_id = cid
                    break
            if cluster_id is None:
                cluster_id = next_cluster_id
                dhash_clusters.append((dhash, cluster_id))
                next_cluster_id += 1

        source_type = detect_source_type(src, ext, width, height)

        # Determine target category folder
        if is_dup:
            category = "duplicates"
        elif source_type == "gif":
            category = "gifs"
        elif source_type == "video":
            category = "videos"
        elif source_type == "other":
            category = "other"
        elif source_type == "screenshot":
            category = "screenshots"
        elif has_caption:
            category = "captioned_memes"
        else:
            category = "image_memes"

        # Build clean filename
        stem = src.stem
        if is_meaningful_name(stem):
            base_name = clean_stem(stem)
        else:
            prefix = f"t{cluster_id:03d}_" if cluster_id else ""
            base_name = f"{prefix}{category[:-1] if category.endswith('s') else category}_{idx:04d}"

        target_ext = ".jpg" if ext == ".jgfhhfhfpeg" else ext
        dst = OUTPUT_DIR / category / f"{base_name}{target_ext}"

        # Handle filename collisions
        counter = 1
        while dst.exists():
            dst = OUTPUT_DIR / category / f"{base_name}_{counter}{target_ext}"
            counter += 1

        if ext in IMAGE_EXTS:
            final_dst, comp_size = compress_and_save_image(src, dst, ext)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            final_dst = dst
            comp_size = dst.stat().st_size

        total_comp_bytes += comp_size
        savings = round((1 - comp_size / orig_size) * 100, 2) if orig_size > 0 else 0.0

        records.append(
            {
                "original_path": str(src.relative_to(SOURCE_DIR)),
                "new_path": str(final_dst.relative_to(OUTPUT_DIR)),
                "filename": final_dst.name,
                "category": category,
                "source_type": source_type,
                "has_caption_bar": has_caption,
                "template_cluster_id": cluster_id,
                "is_duplicate": is_dup,
                "duplicate_of": dup_of,
                "dhash": dhash,
                "sha256": sha,
                "width": width,
                "height": height,
                "original_size_bytes": orig_size,
                "compressed_size_bytes": comp_size,
                "savings_percent": savings,
            }
        )

    # Write metadata.json and metadata.csv
    meta_json = OUTPUT_DIR / "metadata.json"
    with open(meta_json, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)

    meta_csv = OUTPUT_DIR / "metadata.csv"
    if records:
        with open(meta_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
            writer.writeheader()
            writer.writerows(records)

    # Summary
    cat_counts = defaultdict(int)
    for r in records:
        cat_counts[r["category"]] += 1

    saved_mb = (total_orig_bytes - total_comp_bytes) / (1024 * 1024)
    pct = (1 - total_comp_bytes / total_orig_bytes) * 100 if total_orig_bytes else 0
    print(f"\nDone! Processed {len(records)} files.")
    print(f"Duplicates found: {dup_count}")
    print(f"Template clusters: {len(dhash_clusters)}")
    print(
        f"Size: {total_orig_bytes / (1024*1024):.2f} MB -> "
        f"{total_comp_bytes / (1024*1024):.2f} MB (saved {saved_mb:.2f} MB / {pct:.1f}%)"
    )
    print("Categories:")
    for k, v in sorted(cat_counts.items()):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
