    #[test]
    fn spoken_text_and_tool_round() {
        let mut f = SseFilter::new(false);
        for ch in ["Hel", "lo <thi", "nk>x</thi", "nk> there"] {
            f.push(&ev(ch));
        }
        f.push("data: [DONE]\n\n");
        assert_eq!(f.spoken_text(), "Hello  there");
        assert!(!f.is_tool_round());
        let mut g = SseFilter::new(true);
        g.push(&ev("Let me search."));
        let fin = format!("data: {}\n\n", json!({"choices":[{"index":0,"delta":{"tool_calls":[{"index":0}]},"finish_reason":"tool_calls"}]}));
        g.push(&fin);
        g.push("data: [DONE]\n\n");
        assert!(g.is_tool_round());
        assert_eq!(g.spoken_text(), "");
    }
    #[test]
    fn plain_for_speech_strips_markup() {
        let s = "# Title\n- **bold** and [link](https://x.y/z)\n```rust\nlet a = 1;\n```\n<div style=\"a:b\"><p>Hi &amp; bye</p><style>.x{}</style></div>\nsee https://example.com now";
        assert_eq!(plain_for_speech(s), "Title\nbold and link\nHi & bye\nsee now");
    }
    #[test]
    fn response_speech_nonstream() {
        let (t, tool) = response_speech(&json!({"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}));
        assert_eq!((t.as_str(), tool), ("ok", false));
        let (_, tool) = response_speech(&json!({"choices":[{"message":{"content":"","tool_calls":[{}]}}]}));
        assert!(tool);
    }
