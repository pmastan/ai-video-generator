# Background Music Folder

Place royalty-free background music files (`.mp3`, `.wav`, `.m4a`, `.ogg`) in this folder.

Good free sources (check each track's license):
- YouTube Audio Library (https://studio.youtube.com)
- Pixabay Music (https://pixabay.com/music/)
- Free Music Archive (https://freemusicarchive.org/)

If a track is placed here, the video composer automatically selects it (or the track
specified via `--music` / `music_file`), loops it to match the video duration, lowers
its volume underneath the Piper TTS voice-over, and fades it out smoothly at the end.

If this folder is empty, videos are still generated cleanly with voice-over only.
