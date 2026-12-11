//! /help: open Horizon's help (reference wiki and architecture diagram).
//! Placeholder until those pages are generated. No model call.

use serde_json::Value;
use std::path::Path;

/// "/help", "/ HELP", "/help anything": same loose matching as /diagram.
/// Rejects lookalikes such as "/helpful".
pub fn parse_command(text: &str) -> Option<String> {
    let rest = text.trim_start().strip_prefix('/')?;
    let rest = rest.trim_start_matches([' ', '\t']);
    let n = "help".len();
    if rest.len() >= n && rest.is_char_boundary(n) && rest[..n].eq_ignore_ascii_case("help") {
        let after = &rest[n..];
        if after.is_empty() || after.starts_with(char::is_whitespace) {
            return Some(after.trim().to_string());
        }
    }
    None
}

/// The leftover text when the last message of the request is a /help command.
pub fn route(body: &Value) -> Option<String> {
    let last = body.get("messages")?.as_array()?.last()?;
    if last.get("role").and_then(|r| r.as_str()) != Some("user") {
        return None;
    }
    parse_command(&crate::mediactx::msg_text(last))
}

/// True when the generated wiki file is already on disk (we never create it here).
pub fn populated(home: &Path) -> bool {
    let p = home.join("media").join("horizon-help.html");
    p.is_file() && p.metadata().map(|m| m.len() > 0).unwrap_or(false)
}

/// Miasma placeholder page served at GET /horizon/help when the wiki file is absent.
pub fn placeholder_page() -> String {
    String::from(
        r#"<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Horizon Help</title>
<style>
html,body{margin:0;background:#222222;color:#c2c2b0;font-family:system-ui,sans-serif;}
.hz-back-bar{position:fixed;top:0;left:0;right:0;z-index:1000;display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#222222;color:#c2c2b0;border-bottom:2px solid #78824b;border-radius:0;padding:8px 12px;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,monospace;font-size:13px;line-height:1.3;}
.hz-back-bar a{color:#c2c2b0;text-decoration:none;border:2px solid #78824b;border-radius:0;padding:4px 10px;background:#222222;}
.hz-back-bar a:hover{color:#222222;background:#78824b;}
main{max-width:900px;margin:0 auto;padding:72px 24px 24px;}
h1{color:#78824b;font-weight:normal;margin:0 0 16px;padding-bottom:8px;border-bottom:2px solid #78824b;border-radius:0;}
.hz-slot{border:2px solid #78824b;border-radius:0;background:#191919;padding:16px;margin:16px 0;}
.hz-slot h2{margin:0 0 8px;color:#78824b;font-size:14px;font-weight:normal;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,monospace;}
.hz-empty{margin:0;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,monospace;opacity:0.85;}
</style>
</head>
<body>
<nav class="hz-back-bar" aria-label="Horizon navigation">
<a href="/admin/chat">Back to chat</a>
</nav>
<main>
<h1>Horizon Help</h1>
<p>Not yet populated</p>
<section class="hz-slot">
<h2>Reference wiki</h2>
<p class="hz-empty">Not yet populated</p>
</section>
<section class="hz-slot">
<h2>Architecture diagram</h2>
<p class="hz-empty">Not yet populated</p>
</section>
</main>
</body>
</html>
"#,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parse_command_loose_match() {
        assert_eq!(parse_command("/help").unwrap(), "");
        assert_eq!(parse_command("/ HELP").unwrap(), "");
        assert_eq!(parse_command("/help anything").unwrap(), "anything");
        assert_eq!(parse_command("  /HeLp\nmore").unwrap(), "more");
        assert_eq!(parse_command("/\thelp").unwrap(), "");
        assert_eq!(parse_command("/ help  wiki").unwrap(), "wiki");
    }

    #[test]
    fn parse_command_rejects_lookalikes() {
        assert!(parse_command("/helpful").is_none());
        assert!(parse_command("/helps").is_none());
        assert!(parse_command("/helpfulness").is_none());
        assert!(parse_command("hello /help").is_none());
        assert!(parse_command("help").is_none());
        assert!(parse_command("/ünïcode").is_none());
    }

    #[test]
    fn route_reads_last_user_message() {
        let body = json!({"messages":[{"role":"user","content":"/help"}]});
        assert_eq!(route(&body), Some("".into()));
        let body = json!({"messages":[{"role":"user","content":"/help please"}]});
        assert_eq!(route(&body), Some("please".into()));
        let body = json!({"messages":[{"role":"user","content":"/help"},{"role":"assistant","content":"x"}]});
        assert!(route(&body).is_none());
        let body = json!({"messages":[{"role":"user","content":"/helpful"}]});
        assert!(route(&body).is_none());
        let body = json!({"messages":[{"role":"assistant","content":"/help"}]});
        assert!(route(&body).is_none());
    }

    #[test]
    fn placeholder_page_is_miasma_horizon() {
        let p = placeholder_page();
        assert!(p.contains("<title>Horizon Help</title>"));
        assert!(p.contains("Not yet populated"));
        assert!(p.contains("Reference wiki"));
        assert!(p.contains("Architecture diagram"));
        assert!(p.contains("#222222") && p.contains("#c2c2b0") && p.contains("#78824b"));
        assert!(p.contains("JetBrains Mono"));
        assert!(p.contains("2px solid"));
        assert!(p.contains("/admin/chat"));
        assert!(!p.contains("target=_blank") && !p.contains("target=\"_blank\""));
    }

    #[test]
    fn populated_is_false_when_missing() {
        let dir = std::env::temp_dir().join(format!("hz-help-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("media")).unwrap();
        assert!(!populated(&dir));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
