# Troubleshooting

| Symptom | Fix |
|---|---|
| Dashboard says **worker offline** | Start `python -m app.workers.run` (or `docker compose up -d worker`). Check its log for errors. |
| "Ollama is not reachable" | Start Ollama (`ollama serve` or the desktop app). In Docker, the API reaches the host via `host.docker.internal`; on Linux this needs Docker 20.10+ (already configured in compose). |
| "model not found" in Ollama test | `ollama pull <model>` with exactly the model name set in AI Provider Settings. |
| "Run scripts/generate_env.py" error | `.env` is missing or `SECRET_KEY` is empty. Run the script once. |
| Stored tokens/keys suddenly invalid | `TOKEN_ENCRYPTION_KEY` changed. Restore the old `.env`, or reconnect accounts and re-enter keys. |
| Voice blocked / "licence" error | The voice is marked *verify* (tick *licence checked* after reading it) or *no* (non-commercial; choose another). |
| Video sounds robotic / "Robotic voice (eSpeak)" badge | The chosen natural voice was not available, so eSpeak was used and the video was held. Open AI Provider Settings, click *Download Kokoro voices* and wait for *ready*, then press *Re-render* on the video in the Studio. |
| Kokoro download fails | The machine must reach github.com. Or download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0 into `storage/voices/kokoro/`. On a low-memory PC set `KOKORO_MODEL_FILE=kokoro-v1.0.int8.onnx` in `.env` (about 90 MB, slightly less natural). |
| Piper voice download fails | The machine must reach huggingface.co. Or download `<voice>.onnx` and `.onnx.json` manually from https://huggingface.co/rhasspy/piper-voices into `storage/voices/`. |
| Arabic/Urdu text looks disconnected | Install `libraqm0` and the Noto Sans Arabic / Noto Nastaliq Urdu fonts (included in the Docker image). |
| Videos have only animated backgrounds | No Pexels/Pixabay key, or no match for the scene's search words. Add a free key or edit scene visual queries. |
| Video **held** | Open it in the Studio: reasons are listed (unverified figures, safety words, duplicate script, failed QC). Edit the script and *Re-render*, or approve after review. |
| YouTube `quotaExceeded` | Daily quota used up; jobs retry later automatically. Reduce uploads or request more quota in Google Cloud. |
| YouTube asks to reconnect every week | OAuth consent screen is in *Testing*; publish the app (see PLATFORMS.md). |
| TikTok posts are private | Your TikTok app is not audited yet; apply for the Direct Post audit. |
| TikTok job stuck on *Needs confirmation* | Required by TikTok: press **Confirm** in the queue, choose privacy and agree to the Music Usage Confirmation. |
| Meta: "no Pages found" | Your Facebook user must manage the Page, and you must select it in the Meta login dialog. For Instagram, the account must be Professional and linked to the Page. |
| Facebook Reel rejected | Reels must be 3–90 s and 9:16. Set the channel's duration and format accordingly. |
| Database connection refused (manual) | Check `DATABASE_URL`; for Supabase use the **session** pooler (port 5432). |
| Port 3000/8000 in use | Stop the other program or change the published ports in `docker-compose.yml`. |
| Disk full | Delete old videos in the Studio; check *Storage used* in Budget Management. |

Logs: `docker compose logs -f api worker` (Docker) or the terminal windows (manual).
Health overview: **System Settings → System health**.
