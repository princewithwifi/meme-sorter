# Meme Sorter, Deduplicator & Compressor

An automated pipeline that deduplicates, identifies, names, categorizes, compresses, and indexes a mixed meme collection (downloaded images, screenshots, textless reaction images, GIFs, videos, and metadata sidecars) while keeping the original files untouched.

---

## Directory Structure

```text
memes-sorter/
├── memes/                  # Original source collection (untouched, 837 files / 292.99 MB)
├── sorted/                 # Final organized & compressed output (837 files / 206.84 MB)
│   ├── anime_manga/        # 209 files
│   ├── relatable_humor/    # 109 files
│   ├── shitpost_absurd/    # 80 files
│   ├── quotes_mindset/     # 78 files
│   ├── gaming_popculture/  # 72 files
│   ├── reaction_no_text/   # 59 files
│   ├── social_comments/    # 54 files
│   ├── indian_desi/        # 52 files
│   ├── dark_edgy_humor/    # 39 files
│   ├── wholesome_cute/     # 31 files
│   ├── tech_nerd/          # 19 files
│   ├── non_meme_metadata/  # 24 hidden .comments/*.xml sidecar files
│   ├── duplicates/         # 11 exact & near-duplicate files
│   ├── metadata.json       # Full searchable metadata (JSON)
│   └── metadata.csv        # Spreadsheet-friendly metadata (CSV)
├── organize_memes.py       # Hashing, perceptual dHash clustering, source heuristics
├── ai_labels.json          # AI-assigned names, folders, text/screenshot flags, captions
├── finalize_memes.py       # Final sorting, smart media compression & metadata export
└── README.md               # This documentation
```

---

## How It Works (Step-by-Step)

### 1. Indexing & Two-Stage Deduplication
To avoid wasting time or tokens processing duplicates, every file in `memes/` goes through two checks:
- **Exact Duplicate Check (`SHA-256`)**: Computes a byte-level SHA-256 hash. Identical files (including identical re-saves) are flagged immediately (`4` non-XML exact duplicates found, plus `.xml` sidecar duplicates).
- **Perceptual Near-Duplicate Check (`dHash`)**: Computes a 64-bit difference hash (`compute_dhash`) on a `9x8` grayscale thumbnail using Pillow + NumPy. Any two images with a Hamming distance `<= 6` (such as a meme downloaded from Reddit and the same meme saved from WhatsApp at a different compression/resolution) are flagged as near-duplicates (`7` near-duplicates found).
- All `11` duplicates are separated into `sorted/duplicates/` and linked back to their original via `duplicate_of` in the metadata.

### 2. Token-Efficient AI Identification (5×5 Contact Sheets)
Instead of sending 800+ individual images to a vision model:
- The `802` unique media items (static images, first frame of `.gif` files, and 1 extracted frame from `.mp4` videos via `ffmpeg`) are tiled into **33 numbered 5×5 contact sheets** (`25` memes per image, `360×360` px per cell).
- Each cell is labeled `M001`..`M802`, allowing AI vision to inspect **25 memes per image read** (~96% token reduction).
- For each meme, the model outputs structured metadata stored in `ai_labels.json`:
  - `name`: Descriptive `snake_case` filename slug (e.g., `grumpy_cat_happy_new_years`, `michael_scott_everyone_stay_calm`).
  - `folder`: One of the 11 semantic topic folders.
  - `has_text`: `true` if the image has captions/speech bubbles/readable text; `false` if textless.
  - `is_screenshot`: `true` if it has UI/reader/chat/status-bar screenshot traits.
  - `caption_summary`: Short summary of the text or visual joke.

### 3. Source & Text Classification
The pipeline distinguishes all the types in your collection:
- **Downloaded vs. Screenshot**: Detected via filename patterns (`Screenshot`, `WhatsApp`, `FB_IMG`, hash filenames), aspect ratio + PNG checks, and AI visual inspection (`is_screenshot` + `source_type` fields).
  - Final counts: `480` downloaded, `230` screenshots, `100` GIFs, `3` videos, `24` metadata sidecars.
- **Text vs. No-Text Memes**: Pure reaction/textless memes go into `reaction_no_text/` (`59` files), while textless memes belonging to a specific fandom/topic (like anime panels or wholesome photos without captions) keep their topic folder and are flagged `has_text: false` in metadata (`128` total textless memes).

### 4. Smart Quality-Preserving Compression (`finalize_memes.py`)
Compression runs in parallel (`ThreadPoolExecutor`) with a strict safety check: **compressed files are only kept if they are strictly smaller than the original; otherwise, the original bytes are copied untouched.**

| File Type | Extensions Supported | Compression Strategy | Quality / Settings |
| :--- | :--- | :--- | :--- |
| **JPEG** | `.jpg`, `.jpeg`, `.jgfhhfhfpeg` (auto-fixed to `.jpg`) | EXIF auto-orient + progressive optimized JPEG | Screenshots: `quality=88, subsampling=0` (4:4:4 keeps text sharp)<br>Other JPEGs: `quality=85, subsampling=2` |
| **PNG** | `.png` | Checks if alpha channel is actually used (`is_opaque_image`) | **Opaque PNGs > 120 KB** (most screenshots): converted to `quality=90, subsampling=0` JPEG if `< 85%` of original size<br>**Transparent or small PNGs**: lossless `PNG optimize=True` |
| **WebP** | `.webp` | Re-encoded with Pillow WebP optimizer | `quality=85, method=4` |
| **Animated GIF** | `.gif` | `ffmpeg` palette optimization for files **> 2 MB** | `fps=15`, max width `480px`, `128`-color Lanczos palette + Bayer dither (kept only if `< 92%` of original size) |
| **Video** | `.mp4`, `.mov`, `.webm`, `.mkv` | `ffmpeg` H.264 transcode for files **> 3 MB** | `libx264 -crf 26 -preset fast -movflags +faststart -acodec aac -b:a 128k` (kept only if `< 90%` of original size) |
| **Sidecar XML** | `.xml` (`.comments/*.xml`) | Isolated from meme folders without alteration | Moved to `sorted/non_meme_metadata/` |

**Overall Compression Result:** `292.99 MB` → `206.84 MB` (**86.14 MB / 29.4% saved**).

---

## Folder Categories

| Folder | Description | Count |
| :--- | :--- | ---: |
| `anime_manga` | Anime memes, manga/manhwa panels, weeb jokes | 209 |
| `relatable_humor` | Everyday life, school/work, procrastination, relatable captions | 109 |
| `shitpost_absurd` | Surreal, random, brainrot, and absurd edits | 80 |
| `quotes_mindset` | Motivational, sad/deep quotes, life advice, philosophy | 78 |
| `gaming_popculture` | Video games, movies, TV shows, cartoons, celebrities | 72 |
| `reaction_no_text` | Textless reaction faces, templates, and visual reactions | 59 |
| `social_comments` | Screenshots of YouTube, Reddit, Twitter/X comments & posts | 54 |
| `indian_desi` | Hindi/Hinglish memes, Bollywood, Indian TV & desi humor | 52 |
| `dark_edgy_humor` | Dark humor, cynical jokes, edgy roasts | 39 |
| `wholesome_cute` | Wholesome memes, cute animals/cats, relationship warmth | 31 |
| `tech_nerd` | Programming, science, math, physics, and internet humor | 19 |
| `non_meme_metadata` | Hidden `.comments/*.xml` Oplus/gThumb sidecar files | 24 |
| `duplicates` | Exact SHA-256 and perceptual dHash near-duplicate files | 11 |

---

## Metadata Schema (`metadata.json` & `metadata.csv`)

Every file in `sorted/` has an entry with the following fields:

- `id`: Unique ID (`M001`–`M802`, `DUP_*`, or `META_*`)
- `original_path`: Relative path inside `memes/`
- `new_path`: Relative path inside `sorted/`
- `filename`: Cleaned, descriptive filename
- `folder`: Assigned category folder
- `source_type`: `downloaded`, `screenshot`, `gif`, `video`, or `metadata_sidecar`
- `is_screenshot`: `true` / `false`
- `has_text`: `true` / `false`
- `caption_summary`: Short text/visual summary
- `is_duplicate`: `true` / `false`
- `duplicate_of`: Original relative path if `is_duplicate` is `true`
- `width`, `height`: Image pixel dimensions (`0` for GIF/video/XML entries where not applicable)
- `dhash`, `sha256`: Perceptual and cryptographic hashes
- `original_size_bytes`, `compressed_size_bytes`, `savings_percent`: Compression metrics

### Example: Querying Metadata with Python
Find all **textless memes** or **screenshots**:
```python
import json

with open("memes-sorter/sorted/metadata.json") as f:
    memes = json.load(f)

no_text = [m for m in memes if m["has_text"] is False and not m["is_duplicate"]]
screenshots = [m for m in memes if m["is_screenshot"]]
```

---

## Requirements & Re-Running

### Dependencies
- **Python 3** with `Pillow` (`PIL`) and `numpy`
- **`ffmpeg`** (for video thumbnail extraction and large GIF/video compression)

### Re-running the Final Organizer
If you edit `ai_labels.json` (for example, to rename a meme or move it to another valid folder) and want to rebuild `sorted/` cleanly from `memes/`:
```bash
python3 memes-sorter/finalize_memes.py
```
