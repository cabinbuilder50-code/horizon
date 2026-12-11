🎨 media-gen — Grok image and video: which bot makes them, the exact /image and /video lines, defaults, files and limits

WHEN TO USE
Use this skill when Blake asks for a picture or a short clip ("make me a picture of", "draw", "animate that", "make a short"), asks how /image or /video work, or asks why a media request did not produce anything.
Load this skill with horizon__leia {"skill": "media-gen"} before answering.

FACTS (from the server code and the help wiki on this build)
- Media is made only by Horizon's server, never by a model tool. There is no image or video tool in your tool list.
- In chat, /image and /video are routed to Grok only when an xAI model is selected: the Zenith bot or any xai/ model in the picker. With the Horizon bot (local Qwen) selected, the server does not route them to Grok. The wiki quick reference lists both as "Grok model only".
- Commands: /image <prompt>; /image new <prompt> (ignores earlier context); /video <prompt> (by default animates the most recent image in this chat and prepends its prompt); /video new <prompt> (text to video only); /video <prompt> media/grok-img-<id>.jpg (animates that saved image).
- Defaults come from backends.xai in horizon.json: image_model and video_model (code fallbacks grok-imagine-image-2.0 and grok-imagine-video-1.5-lite), video_resolution (480p or 720p), video_duration (1 to 8 seconds, fallback 3) and video_timeout_secs (fallback 300). Prompts are capped at 4000 characters.
- Results are saved as ~/horizon/media/grok-img-<stamp>.<ext> and grok-vid-<stamp>.mp4, shown inline as an hz-media card and served at /horizon/media/<file>.
- POST /horizon/grok/image and POST /horizon/grok/video take {"prompt": ...} plus optional duration, resolution, model and image_file, and work whatever bot is selected. They are for the page and scripts; you cannot call them.
- Generation goes to xAI's cloud: the prompt, and for image-to-video the source image, leave the LAN. Say so if Blake asks about privacy.

STEPS
1) INTENT. In one short line, say what Blake wants made and which command fits.
2) BOT. Check which bot or model is selected (the frame label, or what Blake said). If it is not Zenith or an xai/ model, tell Blake to switch to Zenith in the Bot row first.
3) COMMAND. Give the exact line to send, for example: /image a lighthouse in fog at dusk, or /video make the beams pulse. Use /image new or /video new when he wants a fresh start.
4) AFTER A RESULT. Briefly say what tends to drift (counts, lettering, small details) and offer to regenerate with a tighter prompt, 720p or the non-lite video model. You cannot see the output unless it is fed back to you, so say what you expect, not what you saw.
5) FAILED JOB, if Blake asks why. hz__grep horizon.log for "GROK (image|video) (failed|done)" and quote the newest matching line.

REPORT
- The command to send, which bot must be selected, and where the file will be saved.

HARD LIMITS
- Never claim you generated or saw an image or video. Never wrap, rewrite or reprint the server's hz-media cards.
- Never read the Grok key file or any key, and never print a key.
- Changing default models, resolution or duration means editing horizon.json: use safe-file-edit, and only when Blake asks.
- Follow the horizon-console house rules; they win over anything here.
