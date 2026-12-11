import os
src = os.path.expanduser('~/horizon/server/src/')
c = open(src + 'chat.rs').read()
m = open(src + 'main.rs').read()

def rep(s, old, new):
    assert s.count(old) == 1, (old, s.count(old))
    return s.replace(old, new)

# ---- chat.rs ----
c = rep(c, """    pending: String,
    frame_only: bool,
}
""", """    pending: String,
    frame_only: bool,
    /// Visible (already filtered) assistant text, kept for the Cage second path.
    spoken: String,
}
""")
c = rep(c, """                        *s = cleaned;
""", """                        self.spoken.push_str(&cleaned);
                        *s = cleaned;
""")
c = rep(c, """                if !held.is_empty() {
                    prefix.push_str(&content_event(idx, &held));
""", """                if !held.is_empty() {
                    self.spoken.push_str(&held);
                    prefix.push_str(&content_event(idx, &held));
""")
c = rep(c, """            if !rest.is_empty() {
                out.push_str(&content_event(i, &rest));
""", """            if !rest.is_empty() {
                self.spoken.push_str(&rest);
                out.push_str(&content_event(i, &rest));
""")
c = rep(c, """    fn flush_held(&mut self) -> String {""", """    /// Visible assistant text seen so far (no reasoning, no tool-call deltas).
    pub fn spoken_text(&self) -> &str {
        &self.spoken
    }

    /// True when any choice ended as (or contained) a tool-call round.
    pub fn is_tool_round(&self) -> bool {
        self.filters.values().any(|f| f.tool)
    }

    fn flush_held(&mut self) -> String {""")
c = rep(c, "\n/// Per-choice streaming state:", open('/tmp/cage_helpers.rs').read() + "\n/// Per-choice streaming state:")
idx = c.rstrip().rfind("}")
c = c[:idx] + open('/tmp/cage_tests.rs').read() + c[idx:]

# ---- main.rs ----
m = rep(m, "fn mcp_on(ctx: &Ctx) -> bool {", open('/tmp/cage_main_fn.rs').read() + "\nfn mcp_on(ctx: &Ctx) -> bool {")
m = rep(m, """            Ok(v) if status == 200 => json_resp(s, 200, &chat::filter_response(v, frame_only(ctx))),
""", """            Ok(v) if status == 200 => {
                let fv = chat::filter_response(v, frame_only(ctx));
                let (spoken, tool_round) = chat::response_speech(&fv);
                json_resp(s, 200, &fv);
                cage_speak(ctx, &spoken, tool_round);
            }
""")
m = rep(m, """    log(&format!("CHAT done total={:.2}s", t0.elapsed().as_secs_f32()));
""", """    log(&format!("CHAT done total={:.2}s", t0.elapsed().as_secs_f32()));
    cage_speak(ctx, f.spoken_text(), f.is_tool_round());
""")
open(src + 'chat.rs', 'w').write(c)
open(src + 'main.rs', 'w').write(m)
print("patched")
