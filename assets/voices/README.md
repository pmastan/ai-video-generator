# Piper TTS Voice Models Folder

Place your downloaded Piper `.onnx` model file **and** its matching `.onnx.json` config
file in this folder.

Recommended starter English voice (balanced quality and speed, ~63 MB):
- `en_US-lessac-medium.onnx`
- `en_US-lessac-medium.onnx.json`

Other popular free English voices:
- `en_US-ryan-medium` (male narrator)
- `en_US-amy-medium` (clear female narrator)
- `en_GB-alba-medium` (British female narrator)
- `en_GB-alan-medium` (British male narrator)

Official Hugging Face repository:
https://huggingface.co/rhasspy/piper-voices/tree/main

Both files must share the exact same base name and stay in this directory.
Set `PIPER_MODEL` in `.env` (or `tts.model_path` in `config/default.yaml`) if you use
a different voice filename.
