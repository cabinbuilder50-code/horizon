// Horizon: clear-all chats icon next to the composer send button.
// Uses the same composer-icon-btn class as the native toolbar icons.
// Calls the same Alpine clearAllHistory() as the Settings panel button
// (that function already shows chat.confirm_clear_all).
(function () {
  var ID = "hz-clear-all-chats";

  function chatData(el) {
    if (window.Alpine && typeof Alpine.$data === "function") {
      try {
        var d = Alpine.$data(el);
        if (d && typeof d.clearAllHistory === "function") return d;
      } catch (e) {}
    }
    var n = el;
    while (n) {
      var stack = n._x_dataStack;
      if (stack) {
        for (var i = 0; i < stack.length; i++) {
          if (stack[i] && typeof stack[i].clearAllHistory === "function") return stack[i];
        }
      }
      n = n.parentElement;
    }
    var all = document.querySelectorAll("[x-data]");
    for (var j = 0; j < all.length; j++) {
      stack = all[j]._x_dataStack;
      if (!stack) continue;
      for (var k = 0; k < stack.length; k++) {
        if (stack[k] && typeof stack[k].clearAllHistory === "function") return stack[k];
      }
    }
    return null;
  }

  function findSendWrap() {
    var toolbar = document.querySelector(".composer-toolbar");
    if (!toolbar) return null;
    var rels = toolbar.querySelectorAll(":scope > .relative.flex-shrink-0");
    if (rels.length) return rels[rels.length - 1];
    var sized = toolbar.querySelectorAll("button.w-9.h-9.ml-1");
    if (sized.length) return sized[0].parentElement;
    return null;
  }

  function mount() {
    if (document.getElementById(ID)) return true;
    var wrap = findSendWrap();
    if (!wrap || !wrap.parentNode) return false;

    var btn = document.createElement("button");
    btn.type = "button";
    btn.id = ID;
    btn.className = "composer-icon-btn";
    btn.title = "Clear all chats";
    btn.setAttribute("aria-label", "Clear all chats");
    btn.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3 6h18"></path>' +
      '<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path>' +
      '<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path>' +
      '<line x1="10" x2="10" y1="11" y2="17"></line>' +
      '<line x1="14" x2="14" y1="11" y2="17"></line>' +
      "</svg>";
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      var data = chatData(btn);
      if (data && typeof data.clearAllHistory === "function") {
        data.clearAllHistory();
      }
    });
    wrap.parentNode.insertBefore(btn, wrap);
    return true;
  }

  function ready(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  ready(function () {
    mount();
    setTimeout(mount, 250);
    setTimeout(mount, 1500);
    var dock = document.querySelector(".composer-toolbar");
    var root = dock ? dock.parentElement : document.body;
    if (root && typeof MutationObserver === "function") {
      new MutationObserver(function () { mount(); }).observe(root, { childList: true, subtree: true });
    }
  });
})();
