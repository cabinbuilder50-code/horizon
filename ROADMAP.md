# Horizon Roadmap

Future Horizon ideas from Blake's voice call on 2026-12-07, in Blake's priority order.
None of these are started. Each needs Blake's go before work begins, and each follows the
standing rules: open source first, nothing leaves the LAN without Blake's go, back up before edits,
and intent, validate, double-verify, complete for every action.

## 1. Signal/Telegram remote access bridge
- Rust libsignal server on the Desktop, with a phone client.
- Lets Blake reach Horizon and retrieve files remotely.
- **Gated until Blake says go.** It reaches outside the LAN, so it needs his explicit approval for any relay, tunnel or account.
- Depends on: nothing on this list.

## 2. Python drawing MCP
- The Desktop CPU renders images with PIL and Matplotlib. No model load, so it doesn't compete with Qwen for memory.
- Depends on: nothing on this list. It's the base for items 3, 4 and 7.

## 3. Blender MCP
- 3D rendering in Blender, with STL export.
- Depends on: item 2 for the Python tool pattern. Must exist before item 5.

## 4. CAD-to-Python-to-Blender pipeline
- Photo with a 3-4-5 block as the scale reference, then geometry inference, then STL output.
- Depends on: items 2 and 3. Must exist before item 7.

## 5. 3D printer JSON direct output
- Skip Orca Slicer and send directly from STL to the printer's API.
- Depends on: item 3 for STL. Pairs with item 6.

## 6. Filament profile MCP
- Scrape the manufacturer's URL and auto-generate the printer profile, replacing QR and RFID tags.
- Depends on: item 5, which uses the profiles.

## 7. Photo-to-CAD with scale anchor
- A photo with a known-size anchor, turned into CAD geometry.
- Depends on: item 4.

## 8. Portable Horizon on laptops
- Local LLMs pointed at a Horizon app on each laptop, with the Desktop as the hub on the LAN.
- Depends on: nothing on this list. It stays LAN-only.

## 9. Z-Image Turbo on the Mac Studio
- Local image generation alongside Horizon's Grok-only /image path.
- Memory conflict: Qwen already sits near 23 GB of the Studio's 27 GB oMLX ceiling, so one would have to unload or the two would fight for room.
- Not yet confirmed whether Z-Image Turbo is still installed after OpenBot's 2026-11-10 removal. Blake declined the read-only check on 2026-12-07.
- Depends on: a memory plan with the oMLX bot, which owns Studio oMLX.
