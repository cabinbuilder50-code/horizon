//! Media routing for the Grok chat path: slash commands, conservative plain-words intent,
//! look-back through the request history for the latest generated image, and the central
//! runtime-capabilities list appended to Grok's system prompt on every request.
//! Pure functions (plus one path check) so they can be unit tested without the network.

use serde_json::Value;
use std::path::{Path, PathBuf};

const MAX_IMAGE_BYTES: u64 = 10 * 1024 * 1024;
const MAX_PROMPT: usize = 4000;

pub struct Route {
    pub kind: &'static str,
    /// What the user typed (after the command); shown in the result card.
    pub raw_prompt: String,
    /// What is sent to xAI (raw prompt, possibly with a context line in front).
    pub prompt: String,
    /// Source image for image-to-video: (file name, validated absolute path).
    pub image: Option<(String, PathBuf)>,
    /// File whose earlier /image prompt was prepended as context, if any.
    pub context_from: Option<String>,
    pub intent: Option<&'static str>,
}

pub fn msg_text(m: &Value) -> String {
    match m.get("content") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Array(parts)) => parts
            .iter()
            .filter_map(|p| p.get("text").and_then(|t| t.as_str()))
            .collect::<Vec<_>>()
            .join(" "),
        _ => String::new(),
    }
}

/// "/image x", "/video x", "/ VIDEO x", "/video\nx": case-insensitive, optional blanks after the slash.
pub fn parse_command(text: &str) -> Option<(&'static str, String)> {
    let rest = text.trim_start().strip_prefix('/')?;
    let rest = rest.trim_start_matches([' ', '\t']);
    for kind in ["image", "video"] {
        let n = kind.len();
        if rest.len() >= n && rest.is_char_boundary(n) && rest[..n].eq_ignore_ascii_case(kind) {
            let after = &rest[n..];
            if after.is_empty() || after.starts_with(char::is_whitespace) {
                return Some((kind, after.trim().to_string()));
            }
        }
    }
    None
}

/// "new <prompt>" opts out of history (no source image, no context).
fn strip_new(p: &str) -> (bool, String) {
    let (first, rest) = match p.split_once(char::is_whitespace) {
        Some((f, r)) => (f, r),
        None => (p, ""),
    };
    if first.eq_ignore_ascii_case("new") {
        (true, rest.trim().to_string())
    } else {
        (false, p.to_string())
    }
}

const LEADS: &[&str] = &["hey grok", "ok grok", "grok", "please", "can you", "could you", "would you", "will you", "go ahead and", "i want you to", "i'd like you to"];
const ARTICLES: &[&str] = &["a", "an", "another", "one", "some", "the", "new"];
const IMAGE_NOUNS: &[&str] = &["picture", "image", "drawing", "illustration", "poster", "painting", "sketch"];
const IMAGE_LINKS: &[&str] = &["of", "showing", "with", "depicting", "about", "in", "where", "for"];
const DEMONSTRATIVES: &[&str] = &["this", "that", "it", "them"];

fn words_of(text: &str) -> Vec<String> {
    let mut s = text.trim().to_lowercase();
    loop {
        let mut changed = false;
        for p in LEADS {
            if let Some(r) = s.strip_prefix(p) {
                if r.is_empty() || r.starts_with([' ', ',', ':']) {
                    s = r.trim_start_matches([' ', ',', ':']).to_string();
                    changed = true;
                }
            }
        }
        if !changed {
            break;
        }
    }
    s.split_whitespace()
        .map(|w| w.trim_matches(|c: char| c == ',' || c == '.' || c == '!' || c == '?').to_string())
        .filter(|w| !w.is_empty())
        .collect()
}

fn is_ref_object(w: &[String]) -> bool {
    // this / that / it / the last|latest|previous (one|image|picture) / the image|picture|scene
    match w {
        [a] => DEMONSTRATIVES.contains(&a.as_str()),
        [a, b] if a == "the" => matches!(b.as_str(), "image" | "picture" | "scene" | "last" | "latest" | "previous"),
        [a, b, c] if a == "the" => matches!(b.as_str(), "last" | "latest" | "previous") && matches!(c.as_str(), "one" | "image" | "picture"),
        _ => false,
    }
}

/// Very conservative plain-words detection. Returns (kind, use_history). Prefers false negatives:
/// the message must START with the request (after polite lead-ins).
pub fn parse_intent(text: &str, has_image: bool) -> Option<(&'static str, bool)> {
    if text.chars().count() > 3500 {
        return None;
    }
    let w = words_of(text);
    let first = w.first()?.as_str();
    if first == "animate" {
        if !has_image {
            return None;
        }
        return if w.len() == 1 || is_ref_object(&w[1..]) { Some(("video", true)) } else { None };
    }
    if !matches!(first, "make" | "create" | "generate" | "draw" | "paint") {
        return None;
    }
    let mut i = 1;
    if w.get(i).map(|s| s.as_str()) == Some("me") {
        i += 1;
    }
    if w.get(i).is_some_and(|s| ARTICLES.contains(&s.as_str())) {
        i += 1;
    }
    let tok = w.get(i)?.clone();
    let colon = tok.ends_with(':');
    let noun = tok.trim_end_matches(':');
    // image: <verb> (me) (a) picture|image|... (of|showing|with|...|colon) <at least two more words>
    if IMAGE_NOUNS.contains(&noun) {
        let (linked, rest) = if colon {
            (true, w.len().saturating_sub(i + 1))
        } else {
            (w.get(i + 1).is_some_and(|s| IMAGE_LINKS.contains(&s.as_str())), w.len().saturating_sub(i + 2))
        };
        return if linked && rest >= 2 { Some(("image", false)) } else { None };
    }
    if matches!(first, "draw" | "paint") {
        return None;
    }
    // video: make a (short (clip|video|film|animation)) | clip | video | animation ...
    let mut j = i;
    match tok.as_str() {
        "short" => {
            j += 1;
            if w.get(j).is_some_and(|s| matches!(s.as_str(), "clip" | "video" | "film" | "animation")) {
                j += 1;
            }
        }
        "clip" | "video" | "animation" => j += 1,
        _ => return None,
    }
    let tail = &w[j..];
    let head = tail.first().map(|s| s.as_str());
    match head {
        None => has_image.then_some(("video", true)),
        Some("from") | Some("of") if is_ref_object(&tail[1..]) => has_image.then_some(("video", true)),
        Some("of") | Some("with") | Some("showing") | Some("where") | Some("about") | Some("depicting") | Some("featuring") if tail.len() >= 3 => {
            Some(("video", false))
        }
        _ => None,
    }
}

fn valid_image_name(n: &str) -> bool {
    let lower = n.to_ascii_lowercase();
    n.starts_with("grok-img-")
        && !n.contains("..")
        && n.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-' || c == '_')
        && [".jpg", ".jpeg", ".png", ".webp"].iter().any(|e| lower.ends_with(e))
}

/// File names like grok-img-123-4.jpg found anywhere in `text` (in order).
pub fn scan_image_names(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut from = 0;
    while let Some(pos) = text[from..].find("grok-img-") {
        let start = from + pos;
        let tail = &text[start..];
        let end = tail.find(|c: char| !(c.is_ascii_alphanumeric() || c == '.' || c == '-' || c == '_')).unwrap_or(tail.len());
        let tok = tail[..end].trim_end_matches('.');
        if valid_image_name(tok) {
            out.push(tok.to_string());
        }
        from = start + "grok-img-".len();
    }
    out
}

/// Latest generated image in the history (assistant turn), plus the /image prompt that made it.
pub fn find_recent_image(msgs: &[Value]) -> Option<(String, Option<String>)> {
    for idx in (0..msgs.len()).rev() {
        if msgs[idx].get("role").and_then(|r| r.as_str()) != Some("assistant") {
            continue;
        }
        let text = msg_text(&msgs[idx]);
        let Some(name) = scan_image_names(&text).into_iter().next() else { continue };
        let mut prior = None;
        for j in (0..idx).rev() {
            if msgs[j].get("role").and_then(|r| r.as_str()) != Some("user") {
                continue;
            }
            let ut = msg_text(&msgs[j]);
            if let Some((k, p)) = parse_command(&ut) {
                if k == "image" {
                    prior = Some(strip_new(&p).1);
                }
            } else if let Some(("image", _)) = parse_intent(&ut, false) {
                prior = Some(ut.trim().to_string());
            }
            break;
        }
        return Some((name, prior.filter(|p| !p.is_empty())));
    }
    None
}

/// File inside media_dir only; real path must stay under the canonical media dir.
pub fn resolve_image(media_dir: &Path, name: &str) -> Option<PathBuf> {
    if !valid_image_name(name) {
        return None;
    }
    let dir = media_dir.canonicalize().ok()?;
    let p = dir.join(name).canonicalize().ok()?;
    let meta = std::fs::metadata(&p).ok()?;
    (p.starts_with(&dir) && meta.is_file() && meta.len() >= 64 && meta.len() <= MAX_IMAGE_BYTES).then_some(p)
}

fn trunc(s: &str, n: usize) -> String {
    let t: String = s.chars().take(n).collect();
    if s.chars().count() > n { format!("{t}…") } else { t }
}

/// Short revision-style image prompts ("make it darker", "add rain", "same but night").
pub fn is_edit_shorthand(p: &str) -> bool {
    let w = words_of(p);
    if w.is_empty() || w.len() > 25 {
        return false;
    }
    let lower = p.to_lowercase();
    let starts = ["make it", "make this", "make that", "change", "add", "remove", "now", "but", "same", "more", "less", "turn it", "redo", "again", "tweak", "swap", "replace", "fix"];
    let first2 = w.iter().take(2).cloned().collect::<Vec<_>>().join(" ");
    starts.iter().any(|s| first2 == *s || w[0] == *s)
        || lower.contains("the last one")
        || lower.contains("previous image")
        || lower.contains("that image")
        || lower.contains("this image")
}

/// Decide whether the last user turn is a media request and build everything the handler needs.
pub fn route(body: &Value, media_dir: &Path) -> Option<Route> {
    let msgs = body.get("messages")?.as_array()?;
    let last = msgs.last()?;
    if last.get("role").and_then(|r| r.as_str()) != Some("user") {
        return None;
    }
    let hist = &msgs[..msgs.len() - 1];
    let text = msg_text(last);
    let (kind, raw, intent, use_hist) = if let Some((k, r)) = parse_command(&text) {
        let (fresh, r) = strip_new(&r);
        (k, r, None, !fresh)
    } else {
        let has = find_recent_image(hist).is_some();
        let (k, uh) = parse_intent(&text, has)?;
        (k, text.trim().to_string(), Some(k), uh)
    };
    let mut r = Route { kind, raw_prompt: raw.clone(), prompt: raw.clone(), image: None, context_from: None, intent };
    if !use_hist {
        return Some(r);
    }
    let recent = find_recent_image(hist);
    let ctx_ok = raw.chars().count() <= 400;
    let budget = MAX_PROMPT.saturating_sub(raw.len() + 160);
    if kind == "video" {
        let explicit = scan_image_names(&raw).into_iter().next();
        let (name, from_recent) = match (&explicit, &recent) {
            (Some(n), _) => (Some(n.clone()), false),
            (None, Some((n, _))) => (Some(n.clone()), true),
            _ => (None, false),
        };
        if let Some(n) = name {
            if let Some(p) = resolve_image(media_dir, &n) {
                r.image = Some((n.clone(), p));
                if from_recent && ctx_ok && budget >= 80 {
                    if let Some((_, Some(prior))) = &recent {
                        r.prompt = format!(
                            "Scene context (the still was generated from this description): {}\n\nAnimation request: {}",
                            trunc(prior, 600.min(budget)),
                            raw
                        );
                        r.context_from = Some(n);
                    }
                }
            }
        }
    } else if let Some((n, Some(prior))) = &recent {
        if ctx_ok && budget >= 80 && is_edit_shorthand(&raw) {
            r.prompt = format!("Previous image description: {}\n\nRevision to apply: {}", trunc(prior, 1500.min(budget)), raw);
            r.context_from = Some(n.clone());
        }
    }
    Some(r)
}

// ---------- runtime capabilities (one central list; add a feature = add one entry) ----------

/// (command, description). {image_model} {video_model} {res} {dur} are filled from horizon.json.
const CAPS: &[(&str, &str)] = &[
    ("/image <prompt>", "make one image with {image_model}; Horizon shows it inline and saves it to ~/horizon/media. If the prompt reads as a revision (\"make it darker\", \"add rain\"), the earlier /image prompt is prepended as context."),
    ("/image new <prompt>", "same, but ignore anything earlier in the conversation."),
    ("/video <prompt>", "make a short clip with {video_model} ({dur}s, {res} by default); shown inline as mp4 and saved locally. By default it ANIMATES the most recent image from this conversation (image-to-video) and prepends that image's prompt as scene context, so shorthand like \"/video make the UFO beams pulse\" works."),
    ("/video new <prompt>", "text-to-video only; no source image, no earlier context."),
    ("/video <prompt> media/grok-img-<id>.jpg", "name a specific saved image to animate; an explicit file name beats the most recent image."),
    ("/diagram <description>", "turn a description into an interactive Archify diagram (architecture or sequence). Works with any chat model in the picker: the selected model writes the spec, Archify renders it on this machine, and the reply has an Open link plus a one-line summary; the file is saved to ~/horizon/media/archify-<id>.html. Plain words do NOT trigger it: if Blake wants a diagram, tell him to send /diagram followed by what to draw."),
    ("/help", "open Horizon's help: a card of Open links read from media/help-links.json: the reference wiki, the architecture diagram and the code repository."),
    ("plain-words requests", "Horizon itself routes clear requests such as \"make me a picture of ...\", \"draw me a poster of ...\", \"animate this\", \"make a short from that\", \"make a short clip of ...\" to the commands above (the log shows intent=image|video). If a request does not trigger, tell Blake the exact command to send."),
];

pub fn caps_block(cfg: &Value, xai_str: &dyn Fn(&str, &str) -> String, models: &[String]) -> (String, usize) {
    let image_model = xai_str("image_model", "grok-imagine-image-2.0");
    let video_model = xai_str("video_model", "grok-imagine-video-1.5-lite");
    let res = xai_str("video_resolution", "480p");
    let dur = cfg.pointer("/backends/xai/video_duration").and_then(|v| v.as_u64()).unwrap_or(3).to_string();
    let fill = |s: &str| s.replace("{image_model}", &image_model).replace("{video_model}", &video_model).replace("{res}", &res).replace("{dur}", &dur);
    let mut out = String::from("\n\nRUNTIME CAPABILITIES (written by Horizon for this request; authoritative and current. If anything above disagrees, this list wins. Anything new that shows up here is yours to use and describe.)\n");
    for (c, d) in CAPS {
        out.push_str(&format!("- {c}: {}\n", fill(d)));
    }
    out.push_str(&format!("- chat models in the picker: {}\n", models.join(", ")));
    out.push_str(&format!("- image-to-video: {video_model} accepts a still as the first frame; for higher fidelity Blake can ask for grok-imagine-video-1.5 or 720p.\n"));
    out.push_str("A capability that is not on this list is not wired into Horizon right now: say that plainly and offer the nearest listed one. Never claim a limit this list does not show, and never claim you are making media in plain chat.\n");
    (out, CAPS.len() + 2)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn asst(name: &str) -> Value {
        json!({"role":"assistant","content": format!("<div class=\"hz-media\"><img src=\"/horizon/media/{name}\" alt=\"x\"><div>image · m · 16s · saved locally: <a href=\"/horizon/media/{name}\">media/{name}</a></div></div>")})
    }

    #[test]
    fn commands_tolerant() {
        assert_eq!(parse_command("/image a cat").unwrap(), ("image", "a cat".into()));
        assert_eq!(parse_command("  /VIDEO\nwave").unwrap(), ("video", "wave".into()));
        assert_eq!(parse_command("/ video  wave").unwrap(), ("video", "wave".into()));
        assert_eq!(parse_command("/\timage").unwrap(), ("image", "".into()));
        assert!(parse_command("/videos x").is_none());
        assert!(parse_command("/imagery").is_none());
        assert!(parse_command("hello /image").is_none());
        assert!(parse_command("/ünïcode").is_none());
    }

    #[test]
    fn intent_fires_only_when_clear() {
        assert_eq!(parse_intent("Make me a picture of a red fox in snow", false), Some(("image", false)));
        assert_eq!(parse_intent("can you draw me a poster of a retro rocket?", false), Some(("image", false)));
        assert_eq!(parse_intent("Generate an image: a neon alley at night", false), Some(("image", false)));
        assert_eq!(parse_intent("animate this", true), Some(("video", true)));
        assert_eq!(parse_intent("animate this", false), None);
        assert_eq!(parse_intent("make a short from that", true), Some(("video", true)));
        assert_eq!(parse_intent("make a short clip of a cat chasing a laser", false), Some(("video", false)));
        for t in [
            "how do I make a picture of my screen in gimp",
            "draw a conclusion from these numbers",
            "make a picture frame tutorial",
            "make a video game plan for me",
            "make a video that explains docker",
            "animate the transition in my css",
            "I want to make a picture of",
            "what is a good way to create an image of a cat",
            "make it shorter",
            "paint the fence",
            "make a short summary of this",
        ] {
            assert!(parse_intent(t, true).is_none(), "misrouted: {t}");
        }
    }

    #[test]
    fn history_lookup_and_context() {
        let msgs = vec![
            json!({"role":"user","content":"/image A planetarium tower at night"}),
            asst("grok-img-1796633646460-5.jpg"),
            json!({"role":"user","content":"nice"}),
            json!({"role":"assistant","content":"thanks"}),
            json!({"role":"user","content":"/video new fresh idea"}),
        ];
        let (n, p) = find_recent_image(&msgs).unwrap();
        assert_eq!(n, "grok-img-1796633646460-5.jpg");
        assert_eq!(p.as_deref(), Some("A planetarium tower at night"));
        assert!(find_recent_image(&msgs[..1]).is_none());
        let parts = vec![json!({"role":"assistant","content":[{"type":"text","text":"see media/grok-img-9-1.png."}]})];
        assert_eq!(find_recent_image(&parts).unwrap().0, "grok-img-9-1.png");
    }

    #[test]
    fn route_video_uses_image_and_opt_out() {
        let dir = std::env::temp_dir().join(format!("hzmedia-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("grok-img-1-1.jpg"), vec![0xFFu8; 200]).unwrap();
        std::fs::write(dir.join("grok-img-2-2.jpg"), vec![0xFFu8; 200]).unwrap();
        let hist = |last: &str| json!({"messages":[
            {"role":"user","content":"/image misty harbor"}, asst("grok-img-1-1.jpg"),
            {"role":"user","content": last}]});
        let r = route(&hist("/video animate this"), &dir).unwrap();
        assert_eq!(r.kind, "video");
        assert_eq!(r.image.as_ref().unwrap().0, "grok-img-1-1.jpg");
        assert!(r.prompt.contains("misty harbor") && r.prompt.ends_with("animate this"));
        assert_eq!(r.raw_prompt, "animate this");
        let r = route(&hist("/video pulse the lights grok-img-2-2.jpg"), &dir).unwrap();
        assert_eq!(r.image.as_ref().unwrap().0, "grok-img-2-2.jpg");
        assert!(r.context_from.is_none());
        let r = route(&hist("/video new a wave"), &dir).unwrap();
        assert!(r.image.is_none() && r.prompt == "a wave");
        let r = route(&hist("animate this"), &dir).unwrap();
        assert_eq!(r.intent, Some("video"));
        assert!(r.image.is_some());
        let body = json!({"messages":[{"role":"assistant","content":"media/grok-img-77-7.jpg"},{"role":"user","content":"/video go"}]});
        assert!(route(&body, &dir).unwrap().image.is_none());
        let r = route(&hist("/image make it darker"), &dir).unwrap();
        assert!(r.prompt.starts_with("Previous image description: misty harbor"));
        let r = route(&hist("/image a brand new castle on a hill with a dragon"), &dir).unwrap();
        assert_eq!(r.prompt, r.raw_prompt);
        assert!(route(&hist("what did you think of it?"), &dir).is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn path_validation() {
        let dir = std::env::temp_dir().join(format!("hzmedia-test2-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(resolve_image(&dir, "../etc/passwd").is_none());
        assert!(resolve_image(&dir, "grok-img-1-..jpg").is_none());
        assert!(resolve_image(&dir, "grok-img-1/../x.jpg").is_none());
        assert!(resolve_image(&dir, "other.jpg").is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn caps_block_reflects_list() {
        let cfg = json!({"backends":{"xai":{"video_duration":3}}});
        let (b, n) = caps_block(&cfg, &|_, d| d.to_string(), &["grok-4.7".into()]);
        assert!(b.contains("RUNTIME CAPABILITIES") && b.contains("/video new <prompt>") && b.contains("/help") && b.contains("grok-4.7"));
        assert!(b.contains("3s") && n == CAPS.len() + 2);
    }
}
