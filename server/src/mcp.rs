//! Filtered MCP passthrough policy. Pure functions so they can be unit-tested without a network.
use serde_json::{json, Value};

pub const ALLOWED: &[&str] = &[
    "localweb__search",
    "localweb__scrape",
    "localweb__crawl",
    "localweb__map",
    "rag__query_rag",
    "rag__rag_stats",
    "rag__list_collections",
];

pub fn is_allowed(name: &str) -> bool {
    ALLOWED.contains(&name)
}

/// Effective policy: the hard allowlist AND, when given, the narrower per-tool list from horizon.json.
pub fn permitted(name: &str, narrow: Option<&[String]>) -> bool {
    is_allowed(name) && narrow.map_or(true, |n| n.iter().any(|x| x == name))
}

/// Local stdio MCP tools (horizon.json mcp_local_servers) are off unless explicitly named in mcp_allowed_tools.
pub fn local_permitted(name: &str, narrow: Option<&[String]>) -> bool {
    narrow.map_or(false, |n| n.iter().any(|x| x == name))
}

/// Keep only allowed tools in a `{"tools":[...]}` listing. Anything malformed becomes an empty list.
pub fn filter_tools_list(v: &Value, narrow: Option<&[String]>) -> Value {
    let tools: Vec<Value> = v
        .get("tools")
        .and_then(|t| t.as_array())
        .map(|a| {
            a.iter()
                .filter(|t| t.get("name").and_then(|n| n.as_str()).map_or(false, |n| permitted(n, narrow)))
                .cloned()
                .collect()
        })
        .unwrap_or_default();
    json!({ "tools": tools })
}

/// Validate an execute request body `{"tool_name":..., "arguments":...}`.
pub fn check_execute(v: &Value, narrow: Option<&[String]>) -> Result<(), String> {
    let name = v
        .get("tool_name")
        .and_then(|n| n.as_str())
        .ok_or_else(|| "missing tool_name".to_string())?;
    if permitted(name, narrow) {
        Ok(())
    } else {
        Err(format!("tool not allowed: {name}"))
    }
}


/// True when a JSON Schema object actually describes arguments (non-empty
/// properties, required names, or combinators). An empty `{type:object, properties:{}}`
/// is not useful and should be replaced from `inputSchema` when present.
fn schema_has_shape(v: &Value) -> bool {
    let Some(o) = v.as_object() else {
        return false;
    };
    if let Some(props) = o.get("properties").and_then(|p| p.as_object()) {
        if !props.is_empty() {
            return true;
        }
    }
    for k in ["required", "anyOf", "oneOf", "allOf", "$defs", "definitions", "items"] {
        match o.get(k) {
            Some(Value::Array(a)) if !a.is_empty() => return true,
            Some(Value::Object(m)) if !m.is_empty() => return true,
            Some(Value::String(s)) if !s.is_empty() => return true,
            Some(v) if !v.is_null() && !v.is_array() && !v.is_object() && !v.is_string() => return true,
            _ => {}
        }
    }
    false
}

/// Copy MCP `inputSchema` onto OpenAI-style `parameters`. The chat page builds
/// function tools with `t.parameters || {type:object, properties:{}}`, so a tool
/// that only has `inputSchema` (Playwright, and any other stdio MCP server)
/// would otherwise reach the model with no argument schema.
pub fn with_openai_parameters(mut t: Value) -> Value {
    if !t.is_object() {
        return t;
    }
    let params = t
        .get("parameters")
        .filter(|p| schema_has_shape(p))
        .cloned()
        .or_else(|| t.get("inputSchema").filter(|p| p.is_object()).cloned())
        .unwrap_or_else(|| json!({"type": "object", "properties": {}}));
    t["parameters"] = params;
    t
}

/// Apply `with_openai_parameters` to every entry in `tools` and `disabled_tools`.
pub fn list_with_openai_parameters(mut v: Value) -> Value {
    for key in ["tools", "disabled_tools"] {
        if let Some(a) = v.get_mut(key).and_then(|x| x.as_array_mut()) {
            for t in a.iter_mut() {
                *t = with_openai_parameters(t.take());
            }
        }
    }
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allowed_tools() {
        for n in ALLOWED {
            assert!(check_execute(&json!({"tool_name": n, "arguments": {}}), None).is_ok());
        }
    }
    #[test]
    fn index_tools_blocked() {
        assert!(check_execute(&json!({"tool_name":"rag__index_text"}), None).is_err());
        assert!(check_execute(&json!({"tool_name":"rag__index_docs"}), None).is_err());
        assert!(!is_allowed("rag__index_anything"));
    }
    #[test]
    fn unknown_and_malformed_blocked() {
        assert!(check_execute(&json!({"tool_name":"shell__run"}), None).is_err());
        assert!(check_execute(&json!({"tool_name":"localweb__search2"}), None).is_err());
        assert!(check_execute(&json!({"tool_name":"localweb__"}), None).is_err());
        assert!(check_execute(&json!({"arguments":{}}), None).is_err());
        assert!(check_execute(&json!({"tool_name": 5}), None).is_err());
    }
    #[test]
    fn listing_filtered() {
        let l = json!({"tools":[
            {"name":"localweb__search"},{"name":"rag__index_text"},{"name":"rag__query_rag"},
            {"name":"other__x"},{"name":"rag__index_docs"},{"nonsense":1}]});
        let f = filter_tools_list(&l, None);
        let names: Vec<&str> = f["tools"].as_array().unwrap().iter().map(|t| t["name"].as_str().unwrap()).collect();
        assert_eq!(names, vec!["localweb__search", "rag__query_rag"]);
        assert_eq!(filter_tools_list(&json!("garbage"), None), json!({"tools":[]}));
    }
    #[test]
    fn local_tools_default_off() {
        assert!(!local_permitted("playwright__scrape_url", None));
        let n = vec!["localweb__search".to_string(), "localweb__scrape".to_string()];
        assert!(!local_permitted("playwright__scrape_url", Some(&n[..])));
        let y = vec!["playwright__scrape_url".to_string()];
        assert!(local_permitted("playwright__scrape_url", Some(&y[..])));
        assert!(!local_permitted("playwright__screenshot_url", Some(&y[..])));
    }
    #[test]
    fn narrow_list_only_search() {
        let n = vec!["localweb__search".to_string()];
        let n = Some(&n[..]);
        assert!(check_execute(&json!({"tool_name":"localweb__search"}), n).is_ok());
        for t in ["localweb__scrape", "localweb__crawl", "localweb__map", "rag__query_rag", "rag__index_text"] {
            assert!(check_execute(&json!({"tool_name": t}), n).is_err(), "{t}");
        }
        // a narrow list can never widen the hard allowlist
        let wide = vec!["rag__index_text".to_string()];
        assert!(check_execute(&json!({"tool_name":"rag__index_text"}), Some(&wide[..])).is_err());
        let l = json!({"tools":[{"name":"localweb__search"},{"name":"localweb__map"},{"name":"rag__query_rag"}]});
        assert_eq!(filter_tools_list(&l, n)["tools"].as_array().unwrap().len(), 1);
    }

    #[test]
    fn input_schema_becomes_parameters() {
        let t = json!({
            "name": "playwright__scrape_url",
            "description": "Open a URL and return text",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The URL to open"},
                    "max_chars": {"type": "integer"}
                },
                "required": ["url"]
            }
        });
        let out = with_openai_parameters(t);
        assert_eq!(out["parameters"]["properties"]["url"]["type"], "string");
        assert_eq!(out["parameters"]["required"][0], "url");
        assert!(out["parameters"]["properties"].get("max_chars").is_some());
        // MCP field is kept; the page just needs parameters as well.
        assert_eq!(out["inputSchema"]["required"][0], "url");
    }

    #[test]
    fn existing_nonempty_parameters_kept() {
        let t = json!({
            "name": "localweb__search",
            "parameters": {"type":"object","properties":{"query":{"type":"string"}},"required":["query"]},
            "inputSchema": {"type":"object","properties":{}}
        });
        let out = with_openai_parameters(t);
        assert_eq!(out["parameters"]["required"][0], "query");
        assert!(out["parameters"]["properties"].get("query").is_some());
    }

    #[test]
    fn empty_parameters_filled_from_input_schema() {
        let t = json!({
            "name": "playwright__get_page_metadata",
            "parameters": {"type":"object","properties":{}},
            "inputSchema": {
                "type":"object",
                "properties":{"url":{"type":"string"}},
                "required":["url"]
            }
        });
        let out = with_openai_parameters(t);
        assert_eq!(out["parameters"]["properties"]["url"]["type"], "string");
        assert_eq!(out["parameters"]["required"][0], "url");
    }

    #[test]
    fn missing_both_gets_empty_object_schema() {
        let out = with_openai_parameters(json!({"name": "x"}));
        assert_eq!(out["parameters"], json!({"type":"object","properties":{}}));
    }

    #[test]
    fn list_maps_tools_and_disabled() {
        let v = json!({
            "tools":[{
                "name":"playwright__scrape_url",
                "inputSchema":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}
            }],
            "disabled_tools":[{
                "name":"playwright__screenshot_url",
                "inputSchema":{"type":"object","properties":{"url":{"type":"string"},"full_page":{"type":"boolean"}},"required":["url"]}
            }]
        });
        let out = list_with_openai_parameters(v);
        assert_eq!(out["tools"][0]["parameters"]["required"][0], "url");
        assert!(out["tools"][0]["parameters"]["properties"].get("url").is_some());
        assert!(out["disabled_tools"][0]["parameters"]["properties"].get("url").is_some());
        // Simulate the chat page: t.parameters || empty object.
        let page_params = out["tools"][0].get("parameters").cloned()
            .unwrap_or(json!({"type":"object","properties":{}}));
        assert!(page_params["properties"].get("url").is_some(), "page would still send an empty schema");
    }
}
