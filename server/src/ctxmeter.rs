//! Context meter settings for the chat page: green / yellow / red marks on the model pill.
//! horizon.json "context_meter": {"yellow_tokens": 32768, "red_tokens": 40960, "calibrated": false,
//! "context_tokens": 65536, "models": {"<model id>": {"yellow_tokens": n, "red_tokens": n, "context_tokens": n}}}.
//! Red is the point where Qwen starts to degrade from context pressure; the default is a conservative, uncalibrated guess.
use serde_json::{json, Map, Value};

pub const DEFAULT_YELLOW: u64 = 32768;
pub const DEFAULT_RED: u64 = 40960;
pub const DEFAULT_CONTEXT: u64 = 65536;
const MIN: u64 = 1024;
const MAX: u64 = 4_000_000;

fn num(v: Option<&Value>) -> Option<u64> {
    let n = v?.as_u64().or_else(|| v?.as_f64().filter(|f| *f >= 0.0).map(|f| f as u64))?;
    if (MIN..=MAX).contains(&n) { Some(n) } else { None }
}

/// yellow must stay below red; a bad pair keeps red and pulls yellow down to three quarters of it.
fn pair(yellow: u64, red: u64) -> (u64, u64) {
    if yellow < red { (yellow, red) } else { (red / 4 * 3, red) }
}

/// The settings object the page reads from GET /v1/models (key "horizon_context_meter").
pub fn resolve(cfg: &Value) -> Value {
    let c = cfg.get("context_meter").filter(|c| c.is_object()).cloned().unwrap_or(json!({}));
    let red = num(c.get("red_tokens")).unwrap_or(DEFAULT_RED);
    let yellow = num(c.get("yellow_tokens")).unwrap_or(DEFAULT_YELLOW);
    let (yellow, red) = pair(yellow, red);
    let ctx = num(c.get("context_tokens")).unwrap_or(DEFAULT_CONTEXT);
    let mut models = Map::new();
    if let Some(m) = c.get("models").and_then(|m| m.as_object()) {
        for (id, o) in m.iter().take(64) {
            if id.is_empty() || id.len() > 160 || !o.is_object() {
                continue;
            }
            let mut e = Map::new();
            let r = num(o.get("red_tokens"));
            let y = num(o.get("yellow_tokens"));
            match (y, r) {
                (Some(y), Some(r)) => {
                    let (y, r) = pair(y, r);
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (None, Some(r)) => {
                    let (y, r) = pair(yellow.min(r.saturating_sub(1)), r);
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (Some(y), None) => {
                    let (y, r) = pair(y, red.max(y + 1));
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (None, None) => {}
            }
            if let Some(n) = num(o.get("context_tokens")) {
                e.insert("context_tokens".into(), json!(n));
            }
            if !e.is_empty() {
                models.insert(id.clone(), Value::Object(e));
            }
        }
    }
    json!({
        "yellow_tokens": yellow,
        "red_tokens": red,
        "calibrated": c.get("calibrated").and_then(|b| b.as_bool()).unwrap_or(false),
        "context_tokens": ctx,
        "models": models
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_when_missing() {
        let r = resolve(&json!({}));
        assert_eq!(r["yellow_tokens"], 32768);
        assert_eq!(r["red_tokens"], 40960);
        assert_eq!(r["calibrated"], false);
        assert_eq!(r["context_tokens"], 65536);
        assert_eq!(r["models"], json!({}));
    }

    #[test]
    fn config_values_and_calibrated_flag() {
        let r = resolve(&json!({"context_meter": {"yellow_tokens": 20000, "red_tokens": 30000, "calibrated": true}}));
        assert_eq!((r["yellow_tokens"].as_u64(), r["red_tokens"].as_u64()), (Some(20000), Some(30000)));
        assert_eq!(r["calibrated"], true);
    }

    #[test]
    fn bad_values_fall_back() {
        let r = resolve(&json!({"context_meter": {"yellow_tokens": "x", "red_tokens": -5, "calibrated": "yes"}}));
        assert_eq!((r["yellow_tokens"].as_u64(), r["red_tokens"].as_u64()), (Some(32768), Some(40960)));
        assert_eq!(r["calibrated"], false);
        let r = resolve(&json!({"context_meter": {"yellow_tokens": 50000, "red_tokens": 40000}}));
        assert!(r["yellow_tokens"].as_u64().unwrap() < r["red_tokens"].as_u64().unwrap());
        assert_eq!(r["red_tokens"], 40000);
        let r = resolve(&json!({"context_meter": 5}));
        assert_eq!(r["red_tokens"], 40960);
    }

    #[test]
    fn per_model_overrides() {
        let r = resolve(&json!({"context_meter": {"models": {
            "xai/grok-4.3": {"yellow_tokens": 100000, "red_tokens": 200000, "context_tokens": 256000},
            "only-red": {"red_tokens": 20000},
            "junk": {"red_tokens": "no"},
            "notobj": 3,
            "": {"red_tokens": 5000}
        }}}));
        let m = &r["models"];
        assert_eq!(m["xai/grok-4.3"]["red_tokens"], 200000);
        assert_eq!(m["xai/grok-4.3"]["context_tokens"], 256000);
        assert_eq!(m["only-red"]["red_tokens"], 20000);
        assert!(m["only-red"]["yellow_tokens"].as_u64().unwrap() < 20000);
        assert!(m.get("junk").is_none() && m.get("notobj").is_none() && m.get("").is_none());
    }
}
