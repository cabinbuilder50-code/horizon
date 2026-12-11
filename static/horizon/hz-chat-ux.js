// Horizon chat UX: /new context dividers, restyled code-block copy,
// right-click message menu, and a Tools section in the model-picker popover.
// All names use hz- / horizon. Hooks the existing Alpine chat object; does
// not duplicate send, delete, attach, or stream logic.
(function () {
  var COPY_MS = 1500;
  var HZ_DIVIDER_ROLE = "hz-divider";

  function ready(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  function chatData(el) {
    if (window.Alpine && typeof Alpine.$data === "function" && el) {
      try {
        var d = Alpine.$data(el);
        if (d && typeof d.sendMessage === "function") return d;
      } catch (e) {}
    }
    var n = el || document.body;
    while (n) {
      var stack = n._x_dataStack;
      if (stack) {
        for (var i = 0; i < stack.length; i++) {
          if (stack[i] && typeof stack[i].sendMessage === "function") return stack[i];
        }
      }
      n = n.parentElement;
    }
    var all = document.querySelectorAll("[x-data]");
    for (var j = 0; j < all.length; j++) {
      stack = all[j]._x_dataStack;
      if (!stack) continue;
      for (var k = 0; k < stack.length; k++) {
        if (stack[k] && typeof stack[k].sendMessage === "function") return stack[k];
      }
    }
    return null;
  }

  function isDivider(msg) {
    return !!(msg && (msg._hzDivider || msg.role === HZ_DIVIDER_ROLE));
  }

  function lastDividerIndex(messages) {
    if (!messages || !messages.length) return -1;
    for (var i = messages.length - 1; i >= 0; i--) if (isDivider(messages[i])) return i;
    return -1;
  }

  function formatHzTime(ts) {
    var d = ts ? new Date(ts) : new Date();
    if (isNaN(d.getTime())) d = new Date();
    var s = "";
    try { s = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) || ""; } catch (e) {}
    if (s && s.trim()) return s.trim();
    var h = d.getHours(), m = d.getMinutes();
    var ap = h >= 12 ? "PM" : "AM";
    h = h % 12; if (!h) h = 12;
    return h + ":" + String(m).padStart(2, "0") + " " + ap;
  }

  function textOf(data, msg) {
    if (!msg) return "";
    if (typeof data.getTextContent === "function") {
      try { return String(data.getTextContent(msg.content) || ""); } catch (e) {}
    }
    if (typeof msg.content === "string") return msg.content;
    if (Array.isArray(msg.content)) {
      return msg.content.map(function (p) {
        return p && (p.text || p.content || "") || "";
      }).join("\n");
    }
    return msg.content == null ? "" : String(msg.content);
  }

  function hasHzMedia(msg) {
    try {
      return JSON.stringify(msg || {}).indexOf("/horizon/media/") !== -1;
    } catch (e) {
      return false;
    }
  }

  function saveSession(data) {
    if (data.currentChatId && typeof data.saveCurrentChat === "function") {
      data.saveCurrentChat(data.currentChatId);
    } else if (typeof data.saveChatHistory === "function") {
      data.saveChatHistory();
    }
    if (typeof data.scheduleEnhanceMessages === "function") data.scheduleEnhanceMessages();
  }

  function sessionOf(data) {
    if (!data.currentChatId || typeof data.getChatSession !== "function") return null;
    return data.getChatSession(data.currentChatId, true);
  }

  function makeDivider(data, when) {
    var id = typeof data.newMessageId === "function"
      ? data.newMessageId()
      : "hz-div-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
    var iso = (when && new Date(when).toISOString()) || new Date().toISOString();
    var time = formatHzTime(iso);
    var label = "new context · " + time;
    return {
      id: id,
      role: HZ_DIVIDER_ROLE,
      content: "",
      _hzDivider: true,
      _hzTime: time,
      _hzLabel: label,
      createdAt: iso
    };
  }

  // Insert a context divider. beforeIndex === null appends at the end (/new).
  // Start-from-here passes the index of the message that should begin context,
  // and drops later dividers so this cut is the most recent one.
  function hzInsertDivider(data, beforeIndex) {
    var session = sessionOf(data);
    if (!session) return null;
    var msgs = session.messages || [];
    var at = beforeIndex == null ? msgs.length : Math.max(0, Math.min(beforeIndex, msgs.length));
    var div = null;
    if (beforeIndex != null && at > 0 && isDivider(msgs[at - 1])) {
      div = msgs[at - 1];
      var kept = [];
      for (var i = 0; i < msgs.length; i++) {
        if (i > at - 1 && isDivider(msgs[i])) continue;
        kept.push(msgs[i]);
      }
      session.messages = kept;
      data.messages = kept;
      saveSession(data);
      return div;
    }
    div = makeDivider(data);
    var next = msgs.slice(0, at).concat([div], msgs.slice(at)).filter(function (m, i) {
      if (i <= at) return true;
      return !isDivider(m);
    });
    session.messages = next;
    data.messages = next;
    saveSession(data);
    return div;
  }

  function hzDeleteOne(data, index) {
    if (typeof data.isCurrentChatStreaming === "function" && data.isCurrentChatStreaming()) return { ok: false };
    var session = sessionOf(data);
    if (!session || !session.messages || !session.messages[index]) return { ok: false };
    var msg = session.messages[index];
    var mediaLeft = hasHzMedia(msg);
    session.messages.splice(index, 1);
    data.messages = session.messages;
    if (typeof data.syncFooterStatsFromMessages === "function") {
      data.syncFooterStatsFromMessages(session.messages);
    }
    saveSession(data);
    return { ok: true, mediaLeft: mediaLeft };
  }

  function hzAddToInput(data, text) {
    if (!text) return;
    var cur = String(data.inputMessage || "");
    data.inputMessage = cur.trim() ? cur.replace(/\s+$/, "") + "\n" + text : text;
    var tick = data.$nextTick || function (fn) { setTimeout(fn, 0); };
    tick.call(data, function () {
      var el = data.$refs && data.$refs.messageInput;
      if (!el) el = document.querySelector(".input-container textarea");
      if (el) {
        el.focus();
        if (typeof data.autoResize === "function") data.autoResize(el);
      }
    });
  }

  function sliceForApi(messages, context) {
    var cut = lastDividerIndex(messages);
    if (cut < 0) return { messages: messages, context: context };
    var sliced = messages.slice(cut + 1);
    var ctx = {};
    if (context) {
      for (var k in context) if (Object.prototype.hasOwnProperty.call(context, k)) ctx[k] = context[k];
    } else ctx = {};
    function adj(i) {
      if (i == null) return i;
      if (typeof i !== "number" || i <= cut) return null;
      return i - cut - 1;
    }
    if ("_variantUserIndex" in ctx) ctx._variantUserIndex = adj(ctx._variantUserIndex);
    if ("_excludeVariantsAtUserIndex" in ctx) ctx._excludeVariantsAtUserIndex = adj(ctx._excludeVariantsAtUserIndex);
    return { messages: sliced, context: ctx };
  }

  // ---- /new + request filtering ----
  function hookChat(data) {
    if (!data || data._hzUxHooked) return !!data;
    data._hzUxHooked = true;

    var origSend = data.sendMessage.bind(data);
    data.sendMessage = async function () {
      var text = String(this.inputMessage || "").trim();
      var noFiles = (!this.uploadImages || this.uploadImages.length === 0)
        && (!this.uploadDocuments || this.uploadDocuments.length === 0);
      if (noFiles && /^\/new$/i.test(text)) {
        this.inputMessage = "";
        try { if (window.__hzMeterReset) window.__hzMeterReset(); } catch (e) {}
        var self = this;
        if (!this.currentChatId && typeof this.startNewChat === "function") {
          await this.startNewChat({ preserveDraft: true });
        }
        hzInsertDivider(self, null);
        self.$nextTick && self.$nextTick(function () {
          if (self.$refs && self.$refs.messageInput && typeof self.resetTextareaHeight === "function") {
            self.resetTextareaHeight(self.$refs.messageInput);
          }
          var el = document.querySelector(".hz-new-divider:last-of-type");
          if (el && el.scrollIntoView) el.scrollIntoView({ block: "center" });
        });
        return;
      }
      return origSend();
    };

    if (typeof data.buildChatCompletionBody === "function") {
      var origBody = data.buildChatCompletionBody.bind(data);
      data.buildChatCompletionBody = function (messages, context, depth) {
        var sliced = sliceForApi(messages, context);
        return origBody(sliced.messages, sliced.context, depth);
      };
    } else if (typeof data.buildMessagesForApi === "function") {
      var origApi = data.buildMessagesForApi.bind(data);
      data.buildMessagesForApi = function (messages, systemPrompt, opts) {
        var cut = lastDividerIndex(messages);
        var msgs = cut < 0 ? messages : messages.slice(cut + 1);
        var o = opts || {};
        if (cut >= 0) {
          o = {};
          for (var k in (opts || {})) if (Object.prototype.hasOwnProperty.call(opts, k)) o[k] = opts[k];
          function adj(i) {
            if (i == null || typeof i !== "number" || i <= cut) return null;
            return i - cut - 1;
          }
          if ("variantUserIndex" in o) o.variantUserIndex = adj(o.variantUserIndex);
          if ("excludeVariantsAtUserIndex" in o) o.excludeVariantsAtUserIndex = adj(o.excludeVariantsAtUserIndex);
        }
        return origApi(msgs, systemPrompt, o);
      };
    }

    if (typeof data.addCodeCopyButtons === "function") {
      var origCopy = data.addCodeCopyButtons.bind(data);
      data.addCodeCopyButtons = function (root) {
        origCopy(root);
        hzStyleCopyButtons(root || document.getElementById("messagesContainer"));
      };
    }
    hzStyleCopyButtons(document.getElementById("messagesContainer"));
    return true;
  }

  // ---- Code copy button: restyle the existing oMLX button, do not add a second one. ----
  var HZ_COPY_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"></rect><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"></path></svg>';
  var HZ_CHECK_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"></path></svg>';

  function codeTextFromButton(btn) {
    var wrapper = btn.closest(".code-block-wrapper") || btn.parentElement;
    var code = wrapper && wrapper.querySelector("pre code");
    if (!code) code = btn.parentElement && btn.parentElement.parentElement && btn.parentElement.parentElement.querySelector("pre code");
    return code ? String(code.textContent || "") : "";
  }

  function paintCopyBtn(btn, copied) {
    btn.classList.add("hz-code-copy");
    btn.type = "button";
    btn.setAttribute("aria-label", copied ? "Copied" : "Copy all code");
    btn.title = copied ? "Copied" : "Copy all code";
    btn.innerHTML = (copied ? HZ_CHECK_ICON : HZ_COPY_ICON) + '<span class="hz-code-copy-label">' + (copied ? "copied" : "copy all") + "</span>"; /* HD-88 */
    btn.classList.toggle("is-copied", !!copied);
  }

  function bindCopyBtn(btn, data) {
    if (btn.dataset.hzCopyBound) return;
    btn.dataset.hzCopyBound = "1";
    btn.onclick = null; /* HD-88: drop the oMLX onclick so it cannot repaint the old Copy text */
    paintCopyBtn(btn, false);
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      var text = codeTextFromButton(btn);
      var p;
      if (data && typeof data._copyText === "function") p = data._copyText(text);
      else if (navigator.clipboard && window.isSecureContext) p = navigator.clipboard.writeText(text);
      else p = Promise.resolve().then(function () {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand("copy"); } catch (err) {}
        document.body.removeChild(ta);
      });
      Promise.resolve(p).then(function () {
        paintCopyBtn(btn, true);
        setTimeout(function () { paintCopyBtn(btn, false); }, COPY_MS);
      });
    }, true);
  }

  function hzStyleCopyButtons(root) {
    var scope = root || document;
    var btns = scope.querySelectorAll ? scope.querySelectorAll(".code-copy-btn") : [];
    var data = chatData(scope.nodeType ? scope : document.body);
    for (var i = 0; i < btns.length; i++) bindCopyBtn(btns[i], data);
  }

  // ---- Right-click menu on chat messages (not the composer input). ----
  var hzMenu = null;
  var hzMenuState = { index: -1, codeText: "", msgText: "" };

  function closeHzMenu() {
    if (hzMenu) hzMenu.hidden = true;
    hzMenuState.index = -1;
  }

  function ensureHzMenu() {
    if (hzMenu) return hzMenu;
    hzMenu = document.createElement("div");
    hzMenu.id = "hz-msg-menu";
    hzMenu.className = "hz-msg-menu";
    hzMenu.setAttribute("role", "menu");
    hzMenu.hidden = true;
    hzMenu.innerHTML =
      '<button type="button" class="hz-msg-menu-item" role="menuitem" data-hz-act="delete" tabindex="-1">' +
        '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>' +
        "Delete</button>" +
      '<button type="button" class="hz-msg-menu-item" role="menuitem" data-hz-act="add" tabindex="-1">' +
        '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"></path><path d="M12 5v14"></path></svg>' +
        "Add to chat</button>" +
      '<button type="button" class="hz-msg-menu-item" role="menuitem" data-hz-act="start" tabindex="-1">' +
        '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"></path><path d="m12 5 7 7-7 7"></path></svg>' +
        "Start from here</button>";
    document.body.appendChild(hzMenu);
    hzMenu.addEventListener("click", function (e) {
      var item = e.target.closest("[data-hz-act]");
      if (!item) return;
      e.preventDefault();
      e.stopPropagation();
      runHzMenuAct(item.getAttribute("data-hz-act"));
    });
    hzMenu.addEventListener("keydown", function (e) {
      var items = Array.prototype.slice.call(hzMenu.querySelectorAll("[data-hz-act]"));
      var i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); closeHzMenu(); return; }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        items[(i + 1) % items.length].focus();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        items[(i - 1 + items.length) % items.length].focus();
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (i >= 0) runHzMenuAct(items[i].getAttribute("data-hz-act"));
      }
    });
    return hzMenu;
  }

  function runHzMenuAct(act) {
    var data = chatData();
    var index = hzMenuState.index;
    closeHzMenu();
    if (!data || index < 0) return;
    if (act === "delete") hzDeleteOne(data, index);
    else if (act === "add") hzAddToInput(data, hzMenuState.codeText || hzMenuState.msgText);
    else if (act === "start") hzInsertDivider(data, index);
  }

  function messageRootFrom(target) {
    var node = target && target.nodeType === 3 ? target.parentElement : target;
    if (!node || !node.closest) return null;
    if (node.closest(".input-container") || node.closest("#hz-msg-menu")) return null;
    if (node.closest("textarea, input, select, [contenteditable='true']")) {
      // Allow inside a message bubble, but never inside the composer or an edit field.
      if (node.closest(".input-container") || node.closest(".inline-edit-textarea") || node.closest(".user-message-bubble textarea")) {
        return null;
      }
    }
    var row = node.closest("[data-msg-index], .message-fade-in");
    if (!row) return null;
    if (row.querySelector && row.querySelector(".hz-new-divider") && row.querySelector(".hz-new-divider").offsetParent !== null) {
      // If this row is only a divider (other roles hidden), skip the menu.
      var divOnly = true;
      var kids = row.children;
      for (var i = 0; i < kids.length; i++) {
        if (kids[i].classList.contains("hz-new-divider")) continue;
        var style = window.getComputedStyle(kids[i]);
        if (style.display !== "none" && style.visibility !== "hidden") divOnly = false;
      }
      if (divOnly) return null;
    }
    return row;
  }

  function openHzMenu(e) {
    var row = messageRootFrom(e.target);
    if (!row) return false;
    var data = chatData(row);
    if (!data) return false;
    var index = parseInt(row.getAttribute("data-msg-index"), 10);
    if (isNaN(index)) return false;
    var msg = (data.messages || [])[index];
    if (!msg || isDivider(msg)) return false;
    var codeEl = e.target.closest && e.target.closest("pre, code");
    var codeText = "";
    if (codeEl) {
      var code = codeEl.tagName === "CODE" ? codeEl : codeEl.querySelector("code") || codeEl;
      codeText = String(code.textContent || "");
    }
    hzMenuState = { index: index, codeText: codeText, msgText: textOf(data, msg) };
    var menu = ensureHzMenu();
    menu.hidden = false;
    var x = e.clientX, y = e.clientY;
    menu.style.left = "0px";
    menu.style.top = "0px";
    var w = menu.offsetWidth, h = menu.offsetHeight;
    var left = Math.min(x, window.innerWidth - w - 8);
    var top = Math.min(y, window.innerHeight - h - 8);
    if (left < 8) left = 8;
    if (top < 8) top = 8;
    menu.style.left = left + "px";
    menu.style.top = top + "px";
    var first = menu.querySelector("[data-hz-act]");
    if (first) first.focus();
    return true;
  }

  // ---- Add new model: six local-server presets, port probe, save (GET /horizon/probe, POST /horizon/model-servers) ----
  var hzAm = null;
  function amEsc(x) { return String(x == null ? "" : x).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function amPresets() {
    try { return JSON.parse(document.getElementById("hz-model-presets").textContent) || []; } catch (e) { return []; }
  }
  function amStyle() {
    if (document.getElementById("hz-am-style")) return;
    var s = document.createElement("style");
    s.id = "hz-am-style";
    s.textContent =
      "#hz-am{position:fixed;inset:0;z-index:100000;background:rgba(10,10,10,.72);display:flex;align-items:center;justify-content:center;font-family:'JetBrainsMono Nerd Font',ui-monospace,Menlo,monospace}" +
      "#hz-am .hz-am-box{width:min(560px,94vw);max-height:90vh;overflow:auto;background:#222222;color:#c2c2b0;border:1px solid #78824b;padding:16px 18px;font-size:13px;line-height:1.5}" +
      "#hz-am h2{margin:0 0 4px;font-size:14px;letter-spacing:.1em;text-transform:uppercase;color:#78824b}" +
      "#hz-am .hz-am-sub,#hz-am .hz-am-dim{color:#8a8f6a}" +
      "#hz-am .hz-am-presets{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:10px 0}" +
      "#hz-am .hz-am-preset{background:#191919;color:#c2c2b0;border:1px solid #3a3d2c;padding:7px 8px;text-align:left;cursor:pointer;font:inherit}" +
      "#hz-am .hz-am-preset[aria-pressed=true]{border-color:#78824b;background:#2a2c20;color:#c2c2b0}" +
      "#hz-am .hz-am-preset small{display:block;color:#8a8f6a}" +
      "#hz-am label{display:block;margin:8px 0 2px;color:#8a8f6a;font-size:12px}" +
      "#hz-am input[type=text],#hz-am input[type=password]{width:100%;box-sizing:border-box;background:#191919;color:#c2c2b0;border:1px solid #3a3d2c;padding:6px 8px;font:inherit}" +
      "#hz-am .hz-am-row{display:flex;gap:8px}#hz-am .hz-am-row>div{flex:1}#hz-am .hz-am-row>div.hz-am-port{flex:0 0 110px}" +
      "#hz-am .hz-am-btns{display:flex;gap:8px;margin-top:12px}" +
      "#hz-am button.hz-am-btn{background:#191919;color:#c2c2b0;border:1px solid #78824b;padding:6px 12px;cursor:pointer;font:inherit}" +
      "#hz-am button.hz-am-btn:disabled{opacity:.45;cursor:default}" +
      "#hz-am button.hz-am-btn.hz-am-go{background:#78824b;color:#191919}" +
      "#hz-am .hz-am-res{margin-top:10px;border-left:2px solid #78824b;padding:6px 10px;background:#1c1c1a;display:none}" +
      "#hz-am .hz-am-warn{color:#c9a554}#hz-am .hz-am-ok{color:#78824b}#hz-am .hz-am-bad{color:#c9a554}" +
      "#hz-am .hz-am-saved{margin-top:12px;border-top:1px solid #3a3d2c;padding-top:8px}" +
      "#hz-am .hz-am-saved div.hz-am-item{display:flex;justify-content:space-between;gap:8px;padding:2px 0}";
    document.head.appendChild(s);
  }
  function amCloseOnKey(e) { if (e.key === "Escape") closeHzAddModel(); }
  function closeHzAddModel() {
    if (hzAm) { hzAm.remove(); hzAm = null; }
    document.removeEventListener("keydown", amCloseOnKey, true);
  }
  function hzOpenAddModel() {
    amStyle();
    closeHzAddModel();
    var presets = amPresets();
    var st = { preset: "", probed: "", warnings: [], busy: false };
    var o = document.createElement("div");
    o.id = "hz-am";
    o.setAttribute("role", "dialog");
    o.setAttribute("aria-label", "Add new model");
    var btns = presets.map(function (p) {
      return '<button type="button" class="hz-am-preset" data-am-preset="' + amEsc(p.id) + '" aria-pressed="false">' + amEsc(p.label) +
        '<small>' + (p.port ? "port " + amEsc(p.port) : "you type the port") + (p.note ? " &middot; " + amEsc(p.note) : "") + "</small></button>";
    }).join("");
    o.innerHTML =
      '<div class="hz-am-box"><h2>Add new model</h2>' +
      '<div class="hz-am-sub">Local server on this machine or the LAN. All six speak the OpenAI chat format: <span class="hz-am-dim">POST /v1/chat/completions, GET /v1/models</span>.</div>' +
      '<div class="hz-am-presets">' + btns + "</div>" +
      '<div class="hz-am-row"><div><label for="hz-am-host">Host (IPv4, default 127.0.0.1; LAN addresses allowed)</label><input type="text" id="hz-am-host" value="127.0.0.1" autocomplete="off" spellcheck="false"></div>' +
      '<div class="hz-am-port"><label for="hz-am-port">Port</label><input type="text" id="hz-am-port" inputmode="numeric" autocomplete="off"></div></div>' +
      '<div id="hz-am-keyrow" style="display:none"><label for="hz-am-key">API key (optional, Custom only; stored in a key file, never shown again)</label><input type="password" id="hz-am-key" autocomplete="new-password" spellcheck="false"></div>' +
      '<label for="hz-am-label">Label (optional)</label><input type="text" id="hz-am-label" autocomplete="off">' +
      '<div class="hz-am-res" id="hz-am-res" role="status"></div>' +
      '<div class="hz-am-btns"><button type="button" class="hz-am-btn" id="hz-am-check">Check port</button><button type="button" class="hz-am-btn hz-am-go" id="hz-am-save" disabled>Save</button><button type="button" class="hz-am-btn" id="hz-am-close">Close</button></div>' +
      '<div class="hz-am-saved" id="hz-am-saved"></div>' +
      '<div class="hz-am-dim" style="margin-top:8px;font-size:12px">Saved servers are registered in horizon.json (model_servers). Routing chat to a saved server is not wired up yet.</div></div>';
    document.body.appendChild(o);
    hzAm = o;
    document.addEventListener("keydown", amCloseOnKey, true);
    var $ = function (id) { return o.querySelector("#" + id); };
    function key() { return st.preset + "|" + $("hz-am-host").value.trim() + "|" + $("hz-am-port").value.trim(); }
    function show(html) { var r = $("hz-am-res"); r.style.display = html ? "block" : "none"; r.innerHTML = html; }
    function pick(id) {
      var p = presets.filter(function (x) { return x.id === id; })[0];
      if (!p) return;
      st.preset = id; st.probed = ""; st.warnings = [];
      Array.prototype.forEach.call(o.querySelectorAll(".hz-am-preset"), function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-am-preset") === id ? "true" : "false"); });
      $("hz-am-port").value = p.port ? String(p.port) : "";
      $("hz-am-keyrow").style.display = id === "custom" ? "block" : "none";
      if (id !== "custom") $("hz-am-key").value = "";
      $("hz-am-save").disabled = false;
      show("");
    }
    function renderProbe(v, saved) {
      var h = "";
      if (v.listening) h += '<div class="hz-am-ok">Listening on ' + amEsc(v.host) + ":" + amEsc(v.port) + (v.openai_compatible ? ", OpenAI-compatible" : "") + " (" + amEsc(v.ms) + " ms)</div>";
      else h += '<div class="hz-am-bad">Not listening on ' + amEsc(v.host) + ":" + amEsc(v.port) + "</div>";
      h += '<div class="hz-am-dim">' + amEsc(v.hint || "") + "</div>";
      if (v.models && v.models.length) h += '<div class="hz-am-dim">Models: ' + v.models.slice(0, 8).map(amEsc).join(", ") + (v.model_count > 8 ? " &hellip; (" + amEsc(v.model_count) + ")" : "") + "</div>";
      var w = v.warnings || [];
      st.warnings = w;
      if (w.length) {
        h += w.map(function (x) { return '<div class="hz-am-warn">&#9888; ' + amEsc(x.message) + "</div>"; }).join("");
        h += '<label style="color:#c2c2b0"><input type="checkbox" id="hz-am-confirm"> I understand; save anyway</label>';
      } else if (saved !== true) {
        h += '<div class="hz-am-ok">No warnings.</div>';
      }
      show(h);
    }
    function probe(thenSave) {
      var host = $("hz-am-host").value.trim(), port = $("hz-am-port").value.trim();
      if (!st.preset) { show('<div class="hz-am-warn">Pick one of the six servers first.</div>'); return Promise.resolve(); }
      show('<div class="hz-am-dim">Checking&hellip;</div>');
      return fetch("/horizon/probe?host=" + encodeURIComponent(host) + "&port=" + encodeURIComponent(port) + "&preset=" + encodeURIComponent(st.preset), { cache: "no-store" })
        .then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
        .then(function (x) {
          if (!x.j.ok) { show('<div class="hz-am-warn">' + amEsc(x.j.error || "probe failed") + "</div>"); return; }
          st.probed = key();
          renderProbe(x.j);
          if (thenSave && !(x.j.warnings || []).length) return save();
        })
        .catch(function (e) { show('<div class="hz-am-warn">' + amEsc(e.message || "probe failed") + "</div>"); });
    }
    function loadSaved() {
      return fetch("/horizon/model-servers", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
        var l = j.servers || [];
        $("hz-am-saved").innerHTML = l.length ? '<div class="hz-am-dim">Saved servers</div>' + l.map(function (s) {
          return '<div class="hz-am-item"><span>' + amEsc(s.label) + ' <span class="hz-am-dim">' + amEsc(s.host) + ":" + amEsc(s.port) + (s.has_key ? " &middot; key " + amEsc(s.key) : "") + '</span></span><button type="button" class="hz-am-btn" data-am-rm="' + amEsc(s.id) + '">Remove</button></div>';
        }).join("") : "";
      }).catch(function () {});
    }
    function save() {
      var c = $("hz-am-confirm");
      var body = { preset: st.preset, host: $("hz-am-host").value.trim(), port: $("hz-am-port").value.trim(), label: $("hz-am-label").value.trim(), confirm: !!(c && c.checked) };
      var k = $("hz-am-key").value;
      if (k) body.key = k;
      return fetch("/horizon/model-servers", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
        .then(function (x) {
          if (x.s === 409 && x.j.needs_confirm) { var p = x.j.probe || {}; p.warnings = x.j.warnings; renderProbe(p); show($("hz-am-res").innerHTML + '<div class="hz-am-warn">Tick the box to confirm, then Save again.</div>'); return; }
          if (!x.j.ok) { show('<div class="hz-am-warn">' + amEsc(x.j.error || "save failed") + "</div>"); return; }
          $("hz-am-key").value = "";
          show('<div class="hz-am-ok">Saved as ' + amEsc(x.j.id) + ".</div>");
          return loadSaved();
        })
        .catch(function (e) { show('<div class="hz-am-warn">' + amEsc(e.message || "save failed") + "</div>"); });
    }
    o.addEventListener("click", function (e) {
      var t = e.target;
      if (t === o || (t.id === "hz-am-close")) { closeHzAddModel(); return; }
      var pb = t.closest && t.closest("[data-am-preset]");
      if (pb) { pick(pb.getAttribute("data-am-preset")); return; }
      var rm = t.closest && t.closest("[data-am-rm]");
      if (rm) {
        fetch("/horizon/model-servers/remove", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: rm.getAttribute("data-am-rm") }) }).then(loadSaved);
        return;
      }
      if (t.id === "hz-am-check") { probe(false); return; }
      if (t.id === "hz-am-save") {
        if (st.probed !== key()) probe(true); else save();
      }
    });
    o.addEventListener("input", function () { if (st.probed && st.probed !== key()) { st.probed = ""; } });
    loadSaved();
  }

  // ---- Composer: hide daily-unused icons; Tools rows in the model popover. ----
  var TOOL_DEFS = [
    { id: "cage", label: "Cage speech (speak replies on Desktop speakers)", icon: "cage", show: function () { return true; }, run: function () { var b = document.getElementById("hz-cage-toggle"); if (b) b.click(); }, on: function () { var b = document.getElementById("hz-cage-toggle"); return !!(b && b.classList.contains("is-on")); } },
    { id: "image", label: "Upload image", icon: "image", show: function (d) { return d.hasVisionSupport && d.hasVisionSupport(); }, run: function (d) { if (d.$refs && d.$refs.imageInput) d.$refs.imageInput.click(); } },
    { id: "document", label: "Attach document", icon: "file", show: function (d) { return d.hasDocumentSupport && d.hasDocumentSupport() && !(d.hasAsrSupport && d.hasAsrSupport()); }, run: function (d) { if (d.$refs && d.$refs.documentInput) d.$refs.documentInput.click(); } },
    { id: "audio", label: "Attach audio or video", icon: "audio", show: function (d) { return d.hasAsrSupport && d.hasAsrSupport(); }, run: function (d) { if (d.$refs && d.$refs.audioInput) d.$refs.audioInput.click(); } },
    { id: "search", label: "Web search", icon: "globe", show: function (d) { return !(d.hasAsrSupport && d.hasAsrSupport()); }, run: function (d) { if (typeof d.toggleWebSearch === "function") d.toggleWebSearch(); }, on: function (d) { return !!(d.chatSettings && d.chatSettings.webSearchEnabled); } },
    { id: "mic", label: "Microphone", icon: "mic", show: function (d) { return d.hasAsrSupport && d.hasAsrSupport() && d.isRealtimeSttModel && d.isRealtimeSttModel(); }, run: function (d) { if (typeof d.toggleMicTranscription === "function") d.toggleMicTranscription(); }, on: function (d) { return d.micActive && d.micActive(); } },
    { id: "chats", label: "Chat list", icon: "menu", show: function () { return true; }, run: function (d) { d.sidebarOpen = true; } },
    { id: "settings", label: "Settings", icon: "settings", show: function () { return true; }, run: function (d) { if (typeof d.openRightDrawer === "function") d.openRightDrawer(); } },
    { id: "sampling", label: "Sampling and profiles", icon: "sliders", show: function () { return true; }, run: function (d) { d.rightSidebarTab = "profile"; if (typeof d.openRightDrawer === "function") d.openRightDrawer(); } },
    { id: "addmodel", label: "Add new model", icon: "plus", show: function () { return true; }, run: function () { hzOpenAddModel(); } },
    { id: "temporary", label: "Temporary chat", icon: "dash", show: function () { return true; }, run: function (d) { if (typeof d.toggleTemporaryChat === "function") d.toggleTemporaryChat(); }, on: function (d) { return d.isTemporaryChat && d.isTemporaryChat(); }, disabled: function (d) { return (d.messages || []).length > 0; } },
    { id: "clear", label: "Clear all chats", icon: "trash", show: function () { return true; }, run: function (d) { if (typeof d.clearAllHistory === "function") d.clearAllHistory(); } }
  ];

  var ICONS = {
    plus: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"></path><path d="M12 5v14"></path></svg>',
    cage: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"></path><path d="M16 9a5 5 0 0 1 0 6"></path><path d="M19.364 18.364a9 9 0 0 0 0-12.728"></path></svg>',
    image: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="3" rx="2"></rect><circle cx="9" cy="9" r="2"></circle><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"></path></svg>',
    file: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"></path><path d="M14 2v4a2 2 0 0 0 2 2h4"></path></svg>',
    audio: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 10v3"></path><path d="M6 6v11"></path><path d="M10 3v18"></path><path d="M14 8v7"></path><path d="M18 5v13"></path><path d="M22 10v3"></path></svg>',
    globe: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"></path><path d="M2 12h20"></path></svg>',
    mic: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"></path><path d="M19 10v2a7 7 0 0 1-14 0v-2"></path><line x1="12" x2="12" y1="19" y2="22"></line></svg>',
    menu: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" x2="20" y1="12" y2="12"></line><line x1="4" x2="20" y1="6" y2="6"></line><line x1="4" x2="20" y1="18" y2="18"></line></svg>',
    settings: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"></path><circle cx="12" cy="12" r="3"></circle></svg>',
    sliders: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="21" x2="14" y1="4" y2="4"></line><line x1="10" x2="3" y1="4" y2="4"></line><line x1="21" x2="12" y1="12" y2="12"></line><line x1="8" x2="3" y1="12" y2="12"></line><line x1="21" x2="16" y1="20" y2="20"></line><line x1="12" x2="3" y1="20" y2="20"></line><line x1="14" x2="14" y1="2" y2="6"></line><line x1="8" x2="8" y1="10" y2="14"></line><line x1="16" x2="16" y1="18" y2="22"></line></svg>',
    dash: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 9a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2"></path><path d="M3 15a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2"></path></svg>',
    trash: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>'
  };


  function clearComposerPlaceholder() {
    var tas = document.querySelectorAll(".input-container textarea");
    for (var i = 0; i < tas.length; i++) {
      tas[i].removeAttribute("placeholder");
      tas[i].placeholder = "";
    }
  }
  function markBarMoved() {
    var bar = document.querySelector(".composer-toolbar");
    if (!bar) return;
    var menus = bar.querySelectorAll(":scope > .composer-menu");
    // 0 = attach/plus, 1 = sampling (before the flex spacer / cage). Model picker and reasoning stay.
    if (menus[0] && menus[0].querySelector(".composer-icon-btn [data-lucide='plus'], .composer-icon-btn i[data-lucide='plus']")) {
      menus[0].classList.add("hz-bar-moved");
    } else if (menus[0]) {
      // Fallback: first menu is the attach plus in current markup.
      var firstBtn = menus[0].querySelector(".composer-icon-btn");
      if (firstBtn && firstBtn.getAttribute("aria-label") && /attach/i.test(firstBtn.getAttribute("aria-label"))) {
        menus[0].classList.add("hz-bar-moved");
      } else if (menus[0].querySelector('[data-lucide="plus"]')) {
        menus[0].classList.add("hz-bar-moved");
      }
    }
    for (var i = 0; i < menus.length; i++) {
      if (menus[i].querySelector('[data-lucide="sliders-horizontal"]')) menus[i].classList.add("hz-bar-moved");
    }
    var searchChip = bar.querySelector(".composer-pill--active, button.composer-pill");
    bar.querySelectorAll(":scope > button.composer-pill, :scope > button.composer-pill--active").forEach(function (el) {
      if (el.classList.contains("composer-pill--active") || (el.querySelector('[data-lucide="globe"]') && el.textContent.indexOf("Search") !== -1)) {
        el.classList.add("hz-bar-moved");
      }
    });
    bar.querySelectorAll(":scope > button.composer-icon-btn").forEach(function (btn) {
      if (btn.id === "hz-cage-toggle") return;
      if (btn.getAttribute("aria-label") === "Temporary chat" || btn.querySelector('[data-lucide="message-square-dashed"], [data-lucide="message-square"]')) {
        btn.classList.add("hz-bar-moved");
        return;
      }
      if (btn.querySelector('[data-lucide="menu"]')) { btn.classList.add("hz-bar-moved"); return; }
      if (btn.querySelector('[data-lucide="settings"]')) { btn.classList.add("hz-bar-moved"); return; }
      if (btn.querySelector('[data-lucide="mic"]') || btn.getAttribute("title") && /record/i.test(btn.getAttribute("title") || "")) {
        btn.classList.add("hz-bar-mic");
      }
    });
    var clearBtn = document.getElementById("hz-clear-all-chats");
    if (clearBtn) clearBtn.classList.add("hz-bar-moved");
    var send = bar.querySelector(".hz-send-idle") || bar.querySelector('button[x-show*="!isCurrentChatStreaming"]');
    if (send) send.classList.add("hz-send-idle");
    var stop = bar.querySelector('button[x-show*="isCurrentChatStreaming()"]');
    if (stop) stop.classList.add("hz-stop-btn");
  }

  function renderTools() {
    var panel = document.getElementById("hz-tools-panel");
    if (!panel) return;
    var data = chatData(panel);
    var html = '<div class="hz-tools-head">Tools</div>';
    html += '<div class="hz-tools-hint">Type /new in the chat for a fresh model context.</div>';
    if (data) {
      for (var i = 0; i < TOOL_DEFS.length; i++) {
        var t = TOOL_DEFS[i];
        var show = true;
        try { show = t.show(data); } catch (e) { show = true; }
        if (!show) continue;
        var on = false, disabled = false;
        try { on = t.on ? !!t.on(data) : false; } catch (e2) {}
        try { disabled = t.disabled ? !!t.disabled(data) : false; } catch (e3) {}
        html += '<button type="button" class="hz-tools-row' + (on ? " is-on" : "") + '" data-hz-tool="' + t.id + '"' +
          (disabled ? " disabled" : "") + ">" + (ICONS[t.icon] || "") + "<span>" + t.label + "</span></button>";
      }
    }
    panel.innerHTML = html;
  }

  function onToolClick(e) {
    var btn = e.target.closest && e.target.closest("[data-hz-tool]");
    if (!btn || btn.disabled) return;
    var data = chatData(btn);
    if (!data) return;
    var id = btn.getAttribute("data-hz-tool");
    for (var i = 0; i < TOOL_DEFS.length; i++) {
      if (TOOL_DEFS[i].id === id) {
        e.preventDefault();
        e.stopPropagation();
        TOOL_DEFS[i].run(data);
        setTimeout(renderTools, 0);
        return;
      }
    }
  }


  function hzPopoverVisible(el) {
    if (!el) return false;
    var s = window.getComputedStyle(el);
    return s.display !== "none" && s.visibility !== "hidden" && s.opacity !== "0";
  }

  // Keep picker-row popovers fully inside the viewport. The model pill sits
  // on the left, so a right-aligned menu was getting cropped off the left.
  function clampHzPickerPopover(popover, anchor) {
    if (!popover || !anchor) return;
    var pad = 8, gap = 8;
    var vw = window.innerWidth, vh = window.innerHeight;
    var rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    var width = Math.min(28 * rem, vw - pad * 2);
    var ar = anchor.getBoundingClientRect();

    popover.style.position = "fixed";
    popover.style.zIndex = "60";
    popover.style.boxSizing = "border-box";
    popover.style.width = width + "px";
    popover.style.maxWidth = (vw - pad * 2) + "px";
    popover.style.right = "auto";
    popover.style.bottom = "auto";
    popover.style.overflowX = "hidden";
    popover.style.overflowY = "auto";
    popover.style.maxHeight = (vh - pad * 2) + "px";
    // Temporary placement so scrollHeight is measurable.
    popover.style.left = pad + "px";
    popover.style.top = pad + "px";

    var natural = popover.scrollHeight;
    var spaceAbove = ar.top - gap - pad;
    var spaceBelow = vh - ar.bottom - gap - pad;
    var topDock = !!document.querySelector(".hz-composer-top");
    var openUp = topDock ? false : (spaceAbove >= Math.min(natural, 8 * rem) || spaceAbove >= spaceBelow);
    var avail = openUp ? spaceAbove : spaceBelow;
    if (avail < 80) {
      openUp = topDock ? false : spaceAbove >= spaceBelow;
      avail = openUp ? spaceAbove : spaceBelow;
    }
    var maxH = Math.max(80, avail);
    popover.style.maxHeight = maxH + "px";
    var h = Math.min(popover.scrollHeight, maxH);

    var top = openUp ? (ar.top - gap - h) : (ar.bottom + gap);
    if (top < pad) top = pad;
    if (top + h > vh - pad) top = Math.max(pad, vh - pad - h);

    var left = ar.left;
    if (left + width > vw - pad) left = vw - pad - width;
    if (left < pad) left = pad;
    if (left + width > vw - pad) left = Math.max(pad, vw - pad - width);

    popover.style.left = Math.round(left) + "px";
    popover.style.top = Math.round(top) + "px";
  }

  function positionHzPickerPopovers() {
    var row = document.querySelector(".hz-picker-row");
    if (!row) return;
    var pops = row.querySelectorAll(".composer-popover");
    for (var i = 0; i < pops.length; i++) {
      var pop = pops[i];
      if (!hzPopoverVisible(pop)) continue;
      var menu = pop.closest(".composer-menu");
      var anchor = menu && (menu.querySelector(".composer-pill") || menu.querySelector("button"));
      clampHzPickerPopover(pop, anchor || menu);
    }
  }

  function scheduleHzPickerPopovers() {
    requestAnimationFrame(function () {
      requestAnimationFrame(positionHzPickerPopovers);
    });
  }

  function boot() {
    hookChat(chatData());
    markBarMoved();
    renderTools();
    hzStyleCopyButtons(document.getElementById("messagesContainer"));
  }

  ready(function () {
    document.addEventListener("alpine:initialized", boot);
    boot();
    setTimeout(boot, 250);
    setTimeout(boot, 1500);

    document.addEventListener("contextmenu", function (e) {
      if (e.target.closest && (
        e.target.closest(".input-container") ||
        e.target.closest(".inline-edit-textarea")
      )) return;
      if (openHzMenu(e)) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && hzMenu && !hzMenu.hidden) {
        closeHzMenu();
        e.stopPropagation();
      }
    }, true);

    document.addEventListener("mousedown", function (e) {
      if (hzMenu && !hzMenu.hidden && !(e.target.closest && e.target.closest("#hz-msg-menu"))) closeHzMenu();
    }, true);

    document.addEventListener("click", function (e) {
      onToolClick(e);
      var pill = e.target.closest && e.target.closest(".composer-pill");
      if (pill && pill.closest(".composer-menu")) setTimeout(function () { markBarMoved(); renderTools(); scheduleHzPickerPopovers(); }, 0);
      else scheduleHzPickerPopovers();
    }, true);
    window.addEventListener("resize", scheduleHzPickerPopovers);
    window.addEventListener("scroll", scheduleHzPickerPopovers, true);

    var msgs = document.getElementById("messagesContainer");
    if (msgs && typeof MutationObserver === "function") {
      var t = null;
      new MutationObserver(function () {
        if (t) return;
        t = setTimeout(function () {
          t = null;
          hzStyleCopyButtons(msgs);
        }, 80);
      }).observe(msgs, { childList: true, subtree: true });
    }


    var pickerRow = document.querySelector(".hz-picker-row");
    if (pickerRow && typeof MutationObserver === "function") {
      new MutationObserver(function () { scheduleHzPickerPopovers(); }).observe(pickerRow, { attributes: true, childList: true, subtree: true, attributeFilter: ["style", "class", "hidden"] });
    }

    var dock = document.querySelector(".composer-toolbar");
    if (dock && typeof MutationObserver === "function") {
      new MutationObserver(function () { markBarMoved(); }).observe(dock.parentElement || dock, { childList: true, subtree: true });
    }
  });

  // Test hooks used by the headless Chromium checks only.
  window.__hzChatUx = {
    lastDividerIndex: lastDividerIndex,
    isDivider: isDivider,
    insertDivider: hzInsertDivider,
    deleteOne: hzDeleteOne,
    addToInput: hzAddToInput,
    sliceForApi: sliceForApi,
    chatData: chatData,
    openAddModel: hzOpenAddModel
  };
})();
/* HD-88 BEGIN: right-click on selected text offers "Add to chat" (inserts ONLY the highlighted text at the cursor, never sends);
   labelled "copy all" code-block button style. The original message menu (Delete / Add to chat / Start from here) is untouched
   when nothing is selected. */
(function () {
  "use strict";
  if (window.__hzHd88) return;
  window.__hzHd88 = true;
  var MENU_ID = "hz-sel-menu";
  var menu = null, picked = "";

  function addStyle() {
    if (document.getElementById("hz-hd88-style")) return;
    var s = document.createElement("style");
    s.id = "hz-hd88-style";
    s.textContent =
      "#hz-sel-menu{position:fixed;z-index:100001;min-width:150px;background:#222222;color:#c2c2b0;border:2px solid #78824b;border-radius:2px;padding:2px;box-shadow:0 4px 14px rgba(0,0,0,.5);font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,Menlo,monospace;font-size:13px;line-height:1.3}" +
      "#hz-sel-menu[hidden]{display:none!important}" +
      "#hz-sel-menu .hz-sel-item{display:flex;align-items:center;gap:8px;width:100%;margin:0;background:transparent;color:#c2c2b0;border:0;border-radius:0;padding:6px 10px;font:inherit;text-align:left;cursor:pointer}" +
      "#hz-sel-menu .hz-sel-item:hover,#hz-sel-menu .hz-sel-item:focus{background:#78824b;color:#222222;outline:none}" +
      ".code-block-wrapper .code-btn-row .code-copy-btn.hz-code-copy{width:auto!important;min-width:2rem;padding:0 .55rem!important;gap:.4rem!important;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,Menlo,monospace;font-size:12px!important;line-height:1!important;letter-spacing:.02em;white-space:nowrap}" +
      ".code-block-wrapper .code-btn-row .code-copy-btn.hz-code-copy .hz-code-copy-label{font-size:12px;line-height:1}";
    document.head.appendChild(s);
  }

  function closeMenu() { if (menu) menu.hidden = true; picked = ""; }

  function ensureMenu() {
    if (menu) return menu;
    addStyle();
    menu = document.createElement("div");
    menu.id = MENU_ID;
    menu.className = "hz-sel-menu";
    menu.setAttribute("role", "menu");
    menu.hidden = true;
    menu.innerHTML = '<button type="button" class="hz-sel-item" role="menuitem" data-hz-sel="add">Add to chat</button>';
    document.body.appendChild(menu);
    menu.addEventListener("mousedown", function (e) { e.preventDefault(); });
    menu.addEventListener("contextmenu", function (e) { e.preventDefault(); e.stopPropagation(); });
    menu.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-hz-sel]");
      if (!b) return;
      e.preventDefault();
      e.stopPropagation();
      var t = picked;
      closeMenu();
      addToChat(t);
    });
    return menu;
  }

  function selectionText() {
    var s = window.getSelection && window.getSelection();
    if (!s || s.isCollapsed || !s.rangeCount) return null;
    var t = String(s.toString()).replace(/\r\n?/g, "\n").replace(/^\n+/, "").replace(/\s+$/, "");
    if (!t.trim()) return null;
    return { text: t, range: s.getRangeAt(0) };
  }

  function pointInSelection(range, x, y) {
    var rects = range.getClientRects(), slack = 6;
    for (var i = 0; i < rects.length; i++) {
      var r = rects[i];
      if (x >= r.left - slack && x <= r.right + slack && y >= r.top - slack && y <= r.bottom + slack) return true;
    }
    return false;
  }

  function inputEl() {
    return document.querySelector('textarea[x-ref="messageInput"]') || document.querySelector(".input-container textarea");
  }

  function dataFor(el) {
    var u = window.__hzChatUx;
    try { return u && u.chatData ? u.chatData(el || document.body) : null; } catch (e) { return null; }
  }

  // Insert at the input's cursor (selection end), or at the end when it never had one. Never sends.
  function addToChat(text) {
    if (!text) return false;
    var el = inputEl();
    if (!el) return false;
    var d = dataFor(el);
    var v = String(el.value || "");
    var at = typeof el.selectionEnd === "number" ? Math.min(el.selectionEnd, v.length) : v.length;
    var next = v.slice(0, at) + text + v.slice(at);
    var pos = at + text.length;
    el.value = next;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    if (d && d.inputMessage !== next) d.inputMessage = next;
    if (d && typeof d.autoResize === "function") { try { d.autoResize(el); } catch (e) {} }
    el.focus();
    try { el.setSelectionRange(pos, pos); } catch (e) {}
    setTimeout(function () { try { el.focus(); el.setSelectionRange(pos, pos); } catch (e) {} }, 0);
    return true;
  }

  function openMenu(x, y, text) {
    var m = ensureMenu();
    var old = document.getElementById("hz-msg-menu");
    if (old) old.hidden = true;
    picked = text;
    m.hidden = false;
    m.style.left = "0px";
    m.style.top = "0px";
    var w = m.offsetWidth, h = m.offsetHeight;
    var left = Math.max(8, Math.min(x, window.innerWidth - w - 8));
    var top = Math.max(8, Math.min(y, window.innerHeight - h - 8));
    m.style.left = left + "px";
    m.style.top = top + "px";
    var b = m.querySelector("[data-hz-sel]");
    if (b) { try { b.focus({ preventScroll: true }); } catch (e) { b.focus(); } }
  }

  // Window capture runs before the original document-level handler, so a selection wins over the whole-message menu.
  window.addEventListener("contextmenu", function (e) {
    var t = e.target && e.target.nodeType === 3 ? e.target.parentElement : e.target;
    if (!t || !t.closest) return;
    if (t.closest("#" + MENU_ID)) return;
    if (t.closest("textarea, input, select, [contenteditable='true'], .input-container, .inline-edit-textarea")) { closeMenu(); return; }
    var sel = selectionText();
    if (!sel || !pointInSelection(sel.range, e.clientX, e.clientY)) { closeMenu(); return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    openMenu(e.clientX, e.clientY, sel.text);
  }, true);

  window.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && menu && !menu.hidden) { closeMenu(); e.stopPropagation(); }
  }, true);
  window.addEventListener("mousedown", function (e) {
    if (menu && !menu.hidden && !(e.target.closest && e.target.closest("#" + MENU_ID))) closeMenu();
  }, true);
  window.addEventListener("resize", closeMenu);
  window.addEventListener("scroll", closeMenu, true);
  window.addEventListener("blur", closeMenu);

  addStyle();
  window.__hzHd88Api = { addToChat: addToChat, selectionText: selectionText };
})();
/* HD-88 END */
