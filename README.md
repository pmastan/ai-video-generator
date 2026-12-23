# Automated AI Video Generator (Windows)

A fully local, zero-paid-API Python pipeline for generating **YouTube Shorts** (`1080x1920`, 30–60s) and **Long Videos** (`1920x1080`, 5–10 min) as MP4 files using:

- **Python 3.11+** for automation
- **Piper TTS** for free local AI narration
- **Pexels Videos API** (free key) for relevant stock video footage
- **FFmpeg** for clip normalization, voice + background music mixing, subtitle burn-in, and MP4 encoding
- **Optional Ollama** for free local LLM script generation (falls back cleanly to the built-in offline script generator)

No paid video-generation services are used, and nothing is uploaded to YouTube automatically.

---

## Project Structure

```text
ai-video-generator/
├── main.py                       # CLI entry point (check-env, generate, batch)
├── requirements.txt              # Python dependencies
├── .env.example                  # Copy to .env and add your Pexels API key
├── config/
│   ├── default.yaml              # Video presets, audio mix, subtitle styles, TTS params
│   └── topics.example.yaml       # Example batch job list
├── assets/
│   ├── voices/                   # Piper .onnx + .onnx.json voice model files
│   ├── music/                    # Royalty-free .mp3/.wav background music tracks
│   └── fonts/                    # Optional custom .ttf font for overlays
├── cache/pexels/                 # Cached stock clips to save bandwidth/API calls
├── output/
│   ├── shorts/                   # Finished 1080x1920 MP4, SRT, and JSON metadata
│   ├── long/                     # Finished 1920x1080 MP4, SRT, and JSON metadata
│   └── work/                     # Intermediate audio, clips, and scripts
├── src/
│   ├── config.py                 # YAML + .env configuration loader
│   ├── models.py                 # Shared dataclasses
│   ├── script_generator.py       # Automatic script generation (offline + optional Ollama)
│   ├── tts_piper.py              # Local Piper TTS wrapper with exact WAV durations
│   ├── pexels_client.py          # Pexels API search, orientation matching & caching
│   ├── subtitles.py              # Automatic SRT & styled ASS subtitle builder
│   ├── metadata.py               # Configurable title, description, tags, chapters JSON
│   ├── ffmpeg_utils.py           # FFmpeg/FFprobe discovery & Windows path escaping
│   ├── video_composer.py         # Full FFmpeg assembly pipeline
│   └── pipeline.py               # End-to-end orchestrator
└── tests/
    └── test_script_and_subtitles.py
```

---

## Windows Setup Instructions

### 1. Create a Virtual Environment & Install Python Dependencies

Open PowerShell inside the project folder (`ai-video-generator`):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> If PowerShell blocks script activation, run:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 2. Install FFmpeg (includes FFprobe)

```powershell
winget install Gyan.FFmpeg
```

Close and reopen PowerShell after installation so `ffmpeg` and `ffprobe` are added to `PATH`.

### 3. Download a Free Piper Voice Model

Download both files for a voice (e.g. `en_US-lessac-medium`) from:
https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium

Save them into `assets\voices\`:
- `assets\voices\en_US-lessac-medium.onnx`
- `assets\voices\en_US-lessac-medium.onnx.json`

Or via PowerShell:

```powershell
Invoke-WebRequest `
  -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx" `
  -OutFile "assets\voices\en_US-lessac-medium.onnx"

Invoke-WebRequest `
  -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json" `
  -OutFile "assets\voices\en_US-lessac-medium.onnx.json"
```

### 4. Configure Your Free Pexels API Key

1. Create a free account at https://www.pexels.com/api/ and copy your API key.
2. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Edit `.env` and set:
   ```env
   PEXELS_API_KEY=your_real_pexels_key
   ```

### 5. (Optional) Add Background Music

Drop any royalty-free `.mp3` or `.wav` file into `assets\music\`. It will be looped, lowered underneath the narration, and faded out automatically.

### 6. Verify Your Environment

```powershell
python main.py check-env
```

---

## Usage Examples

### Offline Smoke Test (No API Key or Voice Model Needed)

Tests script generation, subtitles, and the FFmpeg 1080x1920 MP4 pipeline immediately:

```powershell
python main.py generate --topic "Quick Test Topic" --mode short --duration 30 --offline-demo
```

### Generate a YouTube Short (1080x1920, 30–60s)

```powershell
python main.py generate `
  --topic "5 Morning Habits That Boost Focus" `
  --mode short `
  --duration 45 `
  --title "5 Morning Habits That Double Your Focus" `
  --description "Simple morning habits to improve clarity and productivity." `
  --keywords "morning sunlight,coffee desk,journaling,focused working" `
  --tags "focus,productivity,habits,shorts"
```

### Generate a Long Video (1920x1080, 5–10 min)

```powershell
python main.py generate `
  --topic "How Deep Ocean Exploration Works" `
  --mode long `
  --duration 360 `
  --title "How Scientists Explore the Deepest Ocean" `
  --description "A complete guide to deep sea submersibles, pressure, and sonar." `
  --keywords "deep ocean,submarine,coral reef,ocean waves" `
  --tags "ocean,science,documentary"
```

### Run a Batch Job

```powershell
python main.py batch --topics config/topics.example.yaml
```

### Run Unit Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Output Files

Every completed job writes three files into `output/shorts/` or `output/long/`:
- `<job_id>.mp4` — Final H.264/AAC MP4 video
- `<job_id>.srt` — Standard SubRip subtitle file
- `<job_id>.json` — Title, description, tags, chapter timestamps (for long videos), and Pexels attributions

## Optional: Free Local LLM Scripts via Ollama

If you install [Ollama](https://ollama.com) locally and pull a model (`ollama pull llama3.2`), set in `.env`:

```env
USE_OLLAMA=true
OLLAMA_MODEL=llama3.2
```

When enabled and running, `src/script_generator.py` uses Ollama automatically; otherwise it falls back to the built-in offline generator.
