//! Stateful "never leak thinking" filter for assistant text.
//! Removes <think>..</think>, <thinking>..</thinking> and <|content_thinking|> spans,
//! even when a marker is split across streamed chunks.

const OPENERS: &[(&str, &[&str])] = &[
    ("<think>", &["</think>"]),
    ("<thinking>", &["</thinking>"]),
    // Special-token style marker: the same token toggles, plus explicit closers.
    (
        "<|content_thinking|>",
        &[
            "<|content_thinking|>",
            "<|/content_thinking|>",
            "</|content_thinking|>",
            "<|end_content_thinking|>",
            "<|content_thinking_end|>",
        ],
    ),
];
/// Close tags seen with no opener (the template put the opener in the prompt): drop the tag text only.
const STRAY_CLOSERS: &[&str] = &[
    "</think>",
    "</thinking>",
    "<|/content_thinking|>",
    "</|content_thinking|>",
    "<|end_content_thinking|>",
    "<|content_thinking_end|>",
];

#[derive(Default)]
pub struct ThinkFilter {
    buf: String,
    inside: Option<&'static [&'static str]>,
}

/// Length of the longest suffix of `s` that is a proper prefix of any of `pats`.
fn partial_suffix(s: &str, pats: &[&str]) -> usize {
    let mut best = 0;
    for p in pats {
        let max = p.len().saturating_sub(1).min(s.len());
        for n in (1..=max).rev() {
            if n <= best {
                break;
            }
            if s.is_char_boundary(s.len() - n) && p.as_bytes().starts_with(&s.as_bytes()[s.len() - n..]) {
                best = n;
                break;
            }
        }
    }
    best
}

impl ThinkFilter {
    pub fn new() -> Self {
        Self::default()
    }

    /// Feed a chunk; returns text that is safe to show.
    pub fn push(&mut self, chunk: &str) -> String {
        self.buf.push_str(chunk);
        let mut out = String::new();
        loop {
            match self.inside {
                None => {
                    // earliest opener or stray closer
                    let mut hit: Option<(usize, usize, Option<&'static [&'static str]>)> = None;
                    for (o, closers) in OPENERS {
                        if let Some(i) = self.buf.find(o) {
                            if hit.map_or(true, |h| i < h.0) {
                                hit = Some((i, o.len(), Some(*closers)));
                            }
                        }
                    }
                    for c in STRAY_CLOSERS {
                        if let Some(i) = self.buf.find(c) {
                            if hit.map_or(true, |h| i < h.0) {
                                hit = Some((i, c.len(), None));
                            }
                        }
                    }
                    if let Some((i, len, closers)) = hit {
                        out.push_str(&self.buf[..i]);
                        self.buf.drain(..i + len);
                        self.inside = closers;
                        continue;
                    }
                    let mut pats: Vec<&str> = OPENERS.iter().map(|o| o.0).collect();
                    pats.extend_from_slice(STRAY_CLOSERS);
                    let keep = partial_suffix(&self.buf, &pats);
                    let cut = self.buf.len() - keep;
                    out.push_str(&self.buf[..cut]);
                    self.buf.drain(..cut);
                    return out;
                }
                Some(closers) => {
                    let mut hit: Option<(usize, usize)> = None;
                    for c in closers {
                        if let Some(i) = self.buf.find(c) {
                            if hit.map_or(true, |h| i < h.0) {
                                hit = Some((i, c.len()));
                            }
                        }
                    }
                    if let Some((i, len)) = hit {
                        self.buf.drain(..i + len);
                        self.inside = None;
                        continue;
                    }
                    let keep = partial_suffix(&self.buf, closers);
                    let cut = self.buf.len() - keep;
                    self.buf.drain(..cut); // scratch text is discarded
                    return out;
                }
            }
        }
    }

    /// End of stream: release held-back plain text; an unterminated think span stays dropped.
    pub fn finish(&mut self) -> String {
        let rest = if self.inside.is_none() { std::mem::take(&mut self.buf) } else { String::new() };
        self.buf.clear();
        self.inside = None;
        rest
    }
}

pub fn strip_all(s: &str) -> String {
    let mut f = ThinkFilter::new();
    let mut o = f.push(s);
    o.push_str(&f.finish());
    o
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(chunks: &[&str]) -> String {
        let mut f = ThinkFilter::new();
        let mut o = String::new();
        for c in chunks {
            o.push_str(&f.push(c));
        }
        o.push_str(&f.finish());
        o
    }

    #[test]
    fn plain_passes() {
        assert_eq!(run(&["hello ", "world <b>x</b> a < b"]), "hello world <b>x</b> a < b");
    }
    #[test]
    fn whole_think_span() {
        assert_eq!(run(&["a<think>secret</think>b"]), "ab");
    }
    #[test]
    fn open_tag_split() {
        assert_eq!(run(&["a<thi", "nk>secret</th", "ink>b"]), "ab");
    }
    #[test]
    fn split_every_char() {
        let s = "x<think>hidden stuff</think>y<|content_thinking|>more<|content_thinking|>z";
        let chunks: Vec<String> = s.chars().map(|c| c.to_string()).collect();
        let refs: Vec<&str> = chunks.iter().map(|s| s.as_str()).collect();
        assert_eq!(run(&refs), "xyz");
    }
    #[test]
    fn content_thinking_toggle_and_explicit_close() {
        assert_eq!(run(&["a<|content_thinking|>s<|content_thinking|>b"]), "ab");
        assert_eq!(run(&["a<|content_thinking|>s<|/content_thinking|>b"]), "ab");
    }
    #[test]
    fn unterminated_span_dropped() {
        assert_eq!(run(&["a<think>never closed", " still hidden"]), "a");
    }
    #[test]
    fn stray_close_tag_removed() {
        assert_eq!(run(&["answer</think> more"]), "answer more");
    }
    #[test]
    fn false_partial_prefix_released() {
        assert_eq!(run(&["a <", "b"]), "a <b");
        assert_eq!(run(&["x <thi"]), "x <thi");
    }
    #[test]
    fn multiple_spans() {
        assert_eq!(run(&["<think>1</think>A<think>2</think>B"]), "AB");
    }
    #[test]
    fn multibyte_safe() {
        assert_eq!(run(&["é<think>ü</think>日", "本"]), "é日本");
    }
}
