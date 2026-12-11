#!/usr/bin/env python3
# HD-88 promote (ONE script): Horizon chat UI - (1) right-click on highlighted text offers "Add to chat" (only the highlight is inserted),
# (2) the existing code-block copy button becomes a labelled "copy all" / "copied" button, (3) wiki entry. Touches ONLY:
#   static/horizon/hz-chat-ux.js   (anchored edits + one appended block; served fresh from disk, no restart)
#   media/horizon-help.html        (one short entry in the "Message tools" section, written only AFTER every live check passes)
# It does NOT touch rendered/chat.html, static/css/horizon-theme.css, horizon.json, the binary, agents/, prompts/ - so hd81_promote.py and
# hd86_promote.py (which hash-guard exactly those files) still apply before or after this script, in any order.
# Safety: anchors counted exactly-once, backups <file>.bak.<YYYYMMDD-HHMMSS>-hd88-promote (byte-verified), atomic writes, live HTTP checks on both
# addresses, guard files unchanged, auto-rollback with byte-compare. Idempotent: a second run changes nothing.
# Env (tests only): HD88_SIM=<dir> HD88_SIM_BASE=<url> HD88_SIM_LOG=<log> HD88_DRY=1 (no writes) HD88_FORCE_FAIL=1 (fail after the write)
import os,sys,re,hashlib,time,json,base64,subprocess,urllib.request,urllib.error
H=os.path.expanduser("~/horizon"); SIM=os.environ.get("HD88_SIM"); DRY=bool(os.environ.get("HD88_DRY"))
if SIM: H=SIM
os.chdir(H)
S=time.strftime("%Y%m%d-%H%M%S"); TAG=S+"-hd88-promote"; LOGF="tools/hd88-promote-%s.log"%S
BASES=[os.environ.get("HD88_SIM_BASE","http://127.0.0.1:8093")] if SIM else ["http://127.0.0.1:8091","http://<DESKTOP_LAN_IP>:8091"]
SVCLOG=os.environ.get("HD88_SIM_LOG") or "horizon.log"
JS="static/horizon/hz-chat-ux.js"; WIKI="media/horizon-help.html"; HTML="rendered/chat.html"; CSS="static/css/horizon-theme.css"
A1_OLD='    btn.innerHTML = copied ? HZ_CHECK_ICON : HZ_COPY_ICON;\n'
A1_NEW='    btn.innerHTML = (copied ? HZ_CHECK_ICON : HZ_COPY_ICON) + \'<span class="hz-code-copy-label">\' + (copied ? "copied" : "copy all") + "</span>"; /* HD-88 */\n'
A2_OLD='    btn.dataset.hzCopyBound = "1";\n'
A2_NEW='    btn.dataset.hzCopyBound = "1";\n    btn.onclick = null; /* HD-88: drop the oMLX onclick so it cannot repaint the old Copy text */\n'
A3_OLD='copied ? "Copied" : "Copy code"'
A3_NEW='copied ? "Copied" : "Copy all code"'
BLOCK=base64.b64decode("LyogSEQtODggQkVHSU46IHJpZ2h0LWNsaWNrIG9uIHNlbGVjdGVkIHRleHQgb2ZmZXJzICJBZGQgdG8gY2hhdCIgKGluc2VydHMgT05MWSB0aGUgaGlnaGxpZ2h0ZWQgdGV4dCBhdCB0aGUgY3Vyc29yLCBuZXZlciBzZW5kcyk7CiAgIGxhYmVsbGVkICJjb3B5IGFsbCIgY29kZS1ibG9jayBidXR0b24gc3R5bGUuIFRoZSBvcmlnaW5hbCBtZXNzYWdlIG1lbnUgKERlbGV0ZSAvIEFkZCB0byBjaGF0IC8gU3RhcnQgZnJvbSBoZXJlKSBpcyB1bnRvdWNoZWQKICAgd2hlbiBub3RoaW5nIGlzIHNlbGVjdGVkLiAqLwooZnVuY3Rpb24gKCkgewogICJ1c2Ugc3RyaWN0IjsKICBpZiAod2luZG93Ll9faHpIZDg4KSByZXR1cm47CiAgd2luZG93Ll9faHpIZDg4ID0gdHJ1ZTsKICB2YXIgTUVOVV9JRCA9ICJoei1zZWwtbWVudSI7CiAgdmFyIG1lbnUgPSBudWxsLCBwaWNrZWQgPSAiIjsKCiAgZnVuY3Rpb24gYWRkU3R5bGUoKSB7CiAgICBpZiAoZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoImh6LWhkODgtc3R5bGUiKSkgcmV0dXJuOwogICAgdmFyIHMgPSBkb2N1bWVudC5jcmVhdGVFbGVtZW50KCJzdHlsZSIpOwogICAgcy5pZCA9ICJoei1oZDg4LXN0eWxlIjsKICAgIHMudGV4dENvbnRlbnQgPQogICAgICAiI2h6LXNlbC1tZW51e3Bvc2l0aW9uOmZpeGVkO3otaW5kZXg6MTAwMDAxO21pbi13aWR0aDoxNTBweDtiYWNrZ3JvdW5kOiMyMjIyMjI7Y29sb3I6I2MyYzJiMDtib3JkZXI6MnB4IHNvbGlkICM3ODgyNGI7Ym9yZGVyLXJhZGl1czoycHg7cGFkZGluZzoycHg7Ym94LXNoYWRvdzowIDRweCAxNHB4IHJnYmEoMCwwLDAsLjUpO2ZvbnQtZmFtaWx5OidKZXRCcmFpbnMgTW9ubycsJ0pldEJyYWluc01vbm8gTmVyZCBGb250Jyx1aS1tb25vc3BhY2UsTWVubG8sbW9ub3NwYWNlO2ZvbnQtc2l6ZToxM3B4O2xpbmUtaGVpZ2h0OjEuM30iICsKICAgICAgIiNoei1zZWwtbWVudVtoaWRkZW5de2Rpc3BsYXk6bm9uZSFpbXBvcnRhbnR9IiArCiAgICAgICIjaHotc2VsLW1lbnUgLmh6LXNlbC1pdGVte2Rpc3BsYXk6ZmxleDthbGlnbi1pdGVtczpjZW50ZXI7Z2FwOjhweDt3aWR0aDoxMDAlO21hcmdpbjowO2JhY2tncm91bmQ6dHJhbnNwYXJlbnQ7Y29sb3I6I2MyYzJiMDtib3JkZXI6MDtib3JkZXItcmFkaXVzOjA7cGFkZGluZzo2cHggMTBweDtmb250OmluaGVyaXQ7dGV4dC1hbGlnbjpsZWZ0O2N1cnNvcjpwb2ludGVyfSIgKwogICAgICAiI2h6LXNlbC1tZW51IC5oei1zZWwtaXRlbTpob3ZlciwjaHotc2VsLW1lbnUgLmh6LXNlbC1pdGVtOmZvY3Vze2JhY2tncm91bmQ6Izc4ODI0Yjtjb2xvcjojMjIyMjIyO291dGxpbmU6bm9uZX0iICsKICAgICAgIi5jb2RlLWJsb2NrLXdyYXBwZXIgLmNvZGUtYnRuLXJvdyAuY29kZS1jb3B5LWJ0bi5oei1jb2RlLWNvcHl7d2lkdGg6YXV0byFpbXBvcnRhbnQ7bWluLXdpZHRoOjJyZW07cGFkZGluZzowIC41NXJlbSFpbXBvcnRhbnQ7Z2FwOi40cmVtIWltcG9ydGFudDtmb250LWZhbWlseTonSmV0QnJhaW5zIE1vbm8nLCdKZXRCcmFpbnNNb25vIE5lcmQgRm9udCcsdWktbW9ub3NwYWNlLE1lbmxvLG1vbm9zcGFjZTtmb250LXNpemU6MTJweCFpbXBvcnRhbnQ7bGluZS1oZWlnaHQ6MSFpbXBvcnRhbnQ7bGV0dGVyLXNwYWNpbmc6LjAyZW07d2hpdGUtc3BhY2U6bm93cmFwfSIgKwogICAgICAiLmNvZGUtYmxvY2std3JhcHBlciAuY29kZS1idG4tcm93IC5jb2RlLWNvcHktYnRuLmh6LWNvZGUtY29weSAuaHotY29kZS1jb3B5LWxhYmVse2ZvbnQtc2l6ZToxMnB4O2xpbmUtaGVpZ2h0OjF9IjsKICAgIGRvY3VtZW50LmhlYWQuYXBwZW5kQ2hpbGQocyk7CiAgfQoKICBmdW5jdGlvbiBjbG9zZU1lbnUoKSB7IGlmIChtZW51KSBtZW51LmhpZGRlbiA9IHRydWU7IHBpY2tlZCA9ICIiOyB9CgogIGZ1bmN0aW9uIGVuc3VyZU1lbnUoKSB7CiAgICBpZiAobWVudSkgcmV0dXJuIG1lbnU7CiAgICBhZGRTdHlsZSgpOwogICAgbWVudSA9IGRvY3VtZW50LmNyZWF0ZUVsZW1lbnQoImRpdiIpOwogICAgbWVudS5pZCA9IE1FTlVfSUQ7CiAgICBtZW51LmNsYXNzTmFtZSA9ICJoei1zZWwtbWVudSI7CiAgICBtZW51LnNldEF0dHJpYnV0ZSgicm9sZSIsICJtZW51Iik7CiAgICBtZW51LmhpZGRlbiA9IHRydWU7CiAgICBtZW51LmlubmVySFRNTCA9ICc8YnV0dG9uIHR5cGU9ImJ1dHRvbiIgY2xhc3M9Imh6LXNlbC1pdGVtIiByb2xlPSJtZW51aXRlbSIgZGF0YS1oei1zZWw9ImFkZCI+QWRkIHRvIGNoYXQ8L2J1dHRvbj4nOwogICAgZG9jdW1lbnQuYm9keS5hcHBlbmRDaGlsZChtZW51KTsKICAgIG1lbnUuYWRkRXZlbnRMaXN0ZW5lcigibW91c2Vkb3duIiwgZnVuY3Rpb24gKGUpIHsgZS5wcmV2ZW50RGVmYXVsdCgpOyB9KTsKICAgIG1lbnUuYWRkRXZlbnRMaXN0ZW5lcigiY29udGV4dG1lbnUiLCBmdW5jdGlvbiAoZSkgeyBlLnByZXZlbnREZWZhdWx0KCk7IGUuc3RvcFByb3BhZ2F0aW9uKCk7IH0pOwogICAgbWVudS5hZGRFdmVudExpc3RlbmVyKCJjbGljayIsIGZ1bmN0aW9uIChlKSB7CiAgICAgIHZhciBiID0gZS50YXJnZXQuY2xvc2VzdCAmJiBlLnRhcmdldC5jbG9zZXN0KCJbZGF0YS1oei1zZWxdIik7CiAgICAgIGlmICghYikgcmV0dXJuOwogICAgICBlLnByZXZlbnREZWZhdWx0KCk7CiAgICAgIGUuc3RvcFByb3BhZ2F0aW9uKCk7CiAgICAgIHZhciB0ID0gcGlja2VkOwogICAgICBjbG9zZU1lbnUoKTsKICAgICAgYWRkVG9DaGF0KHQpOwogICAgfSk7CiAgICByZXR1cm4gbWVudTsKICB9CgogIGZ1bmN0aW9uIHNlbGVjdGlvblRleHQoKSB7CiAgICB2YXIgcyA9IHdpbmRvdy5nZXRTZWxlY3Rpb24gJiYgd2luZG93LmdldFNlbGVjdGlvbigpOwogICAgaWYgKCFzIHx8IHMuaXNDb2xsYXBzZWQgfHwgIXMucmFuZ2VDb3VudCkgcmV0dXJuIG51bGw7CiAgICB2YXIgdCA9IFN0cmluZyhzLnRvU3RyaW5nKCkpLnJlcGxhY2UoL1xyXG4/L2csICJcbiIpLnJlcGxhY2UoL15cbisvLCAiIikucmVwbGFjZSgvXHMrJC8sICIiKTsKICAgIGlmICghdC50cmltKCkpIHJldHVybiBudWxsOwogICAgcmV0dXJuIHsgdGV4dDogdCwgcmFuZ2U6IHMuZ2V0UmFuZ2VBdCgwKSB9OwogIH0KCiAgZnVuY3Rpb24gcG9pbnRJblNlbGVjdGlvbihyYW5nZSwgeCwgeSkgewogICAgdmFyIHJlY3RzID0gcmFuZ2UuZ2V0Q2xpZW50UmVjdHMoKSwgc2xhY2sgPSA2OwogICAgZm9yICh2YXIgaSA9IDA7IGkgPCByZWN0cy5sZW5ndGg7IGkrKykgewogICAgICB2YXIgciA9IHJlY3RzW2ldOwogICAgICBpZiAoeCA+PSByLmxlZnQgLSBzbGFjayAmJiB4IDw9IHIucmlnaHQgKyBzbGFjayAmJiB5ID49IHIudG9wIC0gc2xhY2sgJiYgeSA8PSByLmJvdHRvbSArIHNsYWNrKSByZXR1cm4gdHJ1ZTsKICAgIH0KICAgIHJldHVybiBmYWxzZTsKICB9CgogIGZ1bmN0aW9uIGlucHV0RWwoKSB7CiAgICByZXR1cm4gZG9jdW1lbnQucXVlcnlTZWxlY3RvcigndGV4dGFyZWFbeC1yZWY9Im1lc3NhZ2VJbnB1dCJdJykgfHwgZG9jdW1lbnQucXVlcnlTZWxlY3RvcigiLmlucHV0LWNvbnRhaW5lciB0ZXh0YXJlYSIpOwogIH0KCiAgZnVuY3Rpb24gZGF0YUZvcihlbCkgewogICAgdmFyIHUgPSB3aW5kb3cuX19oekNoYXRVeDsKICAgIHRyeSB7IHJldHVybiB1ICYmIHUuY2hhdERhdGEgPyB1LmNoYXREYXRhKGVsIHx8IGRvY3VtZW50LmJvZHkpIDogbnVsbDsgfSBjYXRjaCAoZSkgeyByZXR1cm4gbnVsbDsgfQogIH0KCiAgLy8gSW5zZXJ0IGF0IHRoZSBpbnB1dCdzIGN1cnNvciAoc2VsZWN0aW9uIGVuZCksIG9yIGF0IHRoZSBlbmQgd2hlbiBpdCBuZXZlciBoYWQgb25lLiBOZXZlciBzZW5kcy4KICBmdW5jdGlvbiBhZGRUb0NoYXQodGV4dCkgewogICAgaWYgKCF0ZXh0KSByZXR1cm4gZmFsc2U7CiAgICB2YXIgZWwgPSBpbnB1dEVsKCk7CiAgICBpZiAoIWVsKSByZXR1cm4gZmFsc2U7CiAgICB2YXIgZCA9IGRhdGFGb3IoZWwpOwogICAgdmFyIHYgPSBTdHJpbmcoZWwudmFsdWUgfHwgIiIpOwogICAgdmFyIGF0ID0gdHlwZW9mIGVsLnNlbGVjdGlvbkVuZCA9PT0gIm51bWJlciIgPyBNYXRoLm1pbihlbC5zZWxlY3Rpb25FbmQsIHYubGVuZ3RoKSA6IHYubGVuZ3RoOwogICAgdmFyIG5leHQgPSB2LnNsaWNlKDAsIGF0KSArIHRleHQgKyB2LnNsaWNlKGF0KTsKICAgIHZhciBwb3MgPSBhdCArIHRleHQubGVuZ3RoOwogICAgZWwudmFsdWUgPSBuZXh0OwogICAgZWwuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoImlucHV0IiwgeyBidWJibGVzOiB0cnVlIH0pKTsKICAgIGlmIChkICYmIGQuaW5wdXRNZXNzYWdlICE9PSBuZXh0KSBkLmlucHV0TWVzc2FnZSA9IG5leHQ7CiAgICBpZiAoZCAmJiB0eXBlb2YgZC5hdXRvUmVzaXplID09PSAiZnVuY3Rpb24iKSB7IHRyeSB7IGQuYXV0b1Jlc2l6ZShlbCk7IH0gY2F0Y2ggKGUpIHt9IH0KICAgIGVsLmZvY3VzKCk7CiAgICB0cnkgeyBlbC5zZXRTZWxlY3Rpb25SYW5nZShwb3MsIHBvcyk7IH0gY2F0Y2ggKGUpIHt9CiAgICBzZXRUaW1lb3V0KGZ1bmN0aW9uICgpIHsgdHJ5IHsgZWwuZm9jdXMoKTsgZWwuc2V0U2VsZWN0aW9uUmFuZ2UocG9zLCBwb3MpOyB9IGNhdGNoIChlKSB7fSB9LCAwKTsKICAgIHJldHVybiB0cnVlOwogIH0KCiAgZnVuY3Rpb24gb3Blbk1lbnUoeCwgeSwgdGV4dCkgewogICAgdmFyIG0gPSBlbnN1cmVNZW51KCk7CiAgICB2YXIgb2xkID0gZG9jdW1lbnQuZ2V0RWxlbWVudEJ5SWQoImh6LW1zZy1tZW51Iik7CiAgICBpZiAob2xkKSBvbGQuaGlkZGVuID0gdHJ1ZTsKICAgIHBpY2tlZCA9IHRleHQ7CiAgICBtLmhpZGRlbiA9IGZhbHNlOwogICAgbS5zdHlsZS5sZWZ0ID0gIjBweCI7CiAgICBtLnN0eWxlLnRvcCA9ICIwcHgiOwogICAgdmFyIHcgPSBtLm9mZnNldFdpZHRoLCBoID0gbS5vZmZzZXRIZWlnaHQ7CiAgICB2YXIgbGVmdCA9IE1hdGgubWF4KDgsIE1hdGgubWluKHgsIHdpbmRvdy5pbm5lcldpZHRoIC0gdyAtIDgpKTsKICAgIHZhciB0b3AgPSBNYXRoLm1heCg4LCBNYXRoLm1pbih5LCB3aW5kb3cuaW5uZXJIZWlnaHQgLSBoIC0gOCkpOwogICAgbS5zdHlsZS5sZWZ0ID0gbGVmdCArICJweCI7CiAgICBtLnN0eWxlLnRvcCA9IHRvcCArICJweCI7CiAgICB2YXIgYiA9IG0ucXVlcnlTZWxlY3RvcigiW2RhdGEtaHotc2VsXSIpOwogICAgaWYgKGIpIHsgdHJ5IHsgYi5mb2N1cyh7IHByZXZlbnRTY3JvbGw6IHRydWUgfSk7IH0gY2F0Y2ggKGUpIHsgYi5mb2N1cygpOyB9IH0KICB9CgogIC8vIFdpbmRvdyBjYXB0dXJlIHJ1bnMgYmVmb3JlIHRoZSBvcmlnaW5hbCBkb2N1bWVudC1sZXZlbCBoYW5kbGVyLCBzbyBhIHNlbGVjdGlvbiB3aW5zIG92ZXIgdGhlIHdob2xlLW1lc3NhZ2UgbWVudS4KICB3aW5kb3cuYWRkRXZlbnRMaXN0ZW5lcigiY29udGV4dG1lbnUiLCBmdW5jdGlvbiAoZSkgewogICAgdmFyIHQgPSBlLnRhcmdldCAmJiBlLnRhcmdldC5ub2RlVHlwZSA9PT0gMyA/IGUudGFyZ2V0LnBhcmVudEVsZW1lbnQgOiBlLnRhcmdldDsKICAgIGlmICghdCB8fCAhdC5jbG9zZXN0KSByZXR1cm47CiAgICBpZiAodC5jbG9zZXN0KCIjIiArIE1FTlVfSUQpKSByZXR1cm47CiAgICBpZiAodC5jbG9zZXN0KCJ0ZXh0YXJlYSwgaW5wdXQsIHNlbGVjdCwgW2NvbnRlbnRlZGl0YWJsZT0ndHJ1ZSddLCAuaW5wdXQtY29udGFpbmVyLCAuaW5saW5lLWVkaXQtdGV4dGFyZWEiKSkgeyBjbG9zZU1lbnUoKTsgcmV0dXJuOyB9CiAgICB2YXIgc2VsID0gc2VsZWN0aW9uVGV4dCgpOwogICAgaWYgKCFzZWwgfHwgIXBvaW50SW5TZWxlY3Rpb24oc2VsLnJhbmdlLCBlLmNsaWVudFgsIGUuY2xpZW50WSkpIHsgY2xvc2VNZW51KCk7IHJldHVybjsgfQogICAgZS5wcmV2ZW50RGVmYXVsdCgpOwogICAgZS5zdG9wSW1tZWRpYXRlUHJvcGFnYXRpb24oKTsKICAgIG9wZW5NZW51KGUuY2xpZW50WCwgZS5jbGllbnRZLCBzZWwudGV4dCk7CiAgfSwgdHJ1ZSk7CgogIHdpbmRvdy5hZGRFdmVudExpc3RlbmVyKCJrZXlkb3duIiwgZnVuY3Rpb24gKGUpIHsKICAgIGlmIChlLmtleSA9PT0gIkVzY2FwZSIgJiYgbWVudSAmJiAhbWVudS5oaWRkZW4pIHsgY2xvc2VNZW51KCk7IGUuc3RvcFByb3BhZ2F0aW9uKCk7IH0KICB9LCB0cnVlKTsKICB3aW5kb3cuYWRkRXZlbnRMaXN0ZW5lcigibW91c2Vkb3duIiwgZnVuY3Rpb24gKGUpIHsKICAgIGlmIChtZW51ICYmICFtZW51LmhpZGRlbiAmJiAhKGUudGFyZ2V0LmNsb3Nlc3QgJiYgZS50YXJnZXQuY2xvc2VzdCgiIyIgKyBNRU5VX0lEKSkpIGNsb3NlTWVudSgpOwogIH0sIHRydWUpOwogIHdpbmRvdy5hZGRFdmVudExpc3RlbmVyKCJyZXNpemUiLCBjbG9zZU1lbnUpOwogIHdpbmRvdy5hZGRFdmVudExpc3RlbmVyKCJzY3JvbGwiLCBjbG9zZU1lbnUsIHRydWUpOwogIHdpbmRvdy5hZGRFdmVudExpc3RlbmVyKCJibHVyIiwgY2xvc2VNZW51KTsKCiAgYWRkU3R5bGUoKTsKICB3aW5kb3cuX19oekhkODhBcGkgPSB7IGFkZFRvQ2hhdDogYWRkVG9DaGF0LCBzZWxlY3Rpb25UZXh0OiBzZWxlY3Rpb25UZXh0IH07Cn0pKCk7Ci8qIEhELTg4IEVORCAqLwo=").decode("utf-8")
WIKI_HTML=base64.b64decode("PGgzIGlkPSJoZDg4LW5vdGUiPkxpdmUgY2hhbmdlcyBvbiAyMDI2LTEyLTEwIChoZDg4KTwvaDM+Cjx1bD48bGk+PGI+UmlnaHQtY2xpY2sgb24gaGlnaGxpZ2h0ZWQgdGV4dCBub3cgb2ZmZXJzIEFkZCB0byBjaGF0LjwvYj4gQSBzbWFsbCBvbGl2ZSBtZW51IGFwcGVhcnMgb3ZlciB0aGUgaGlnaGxpZ2h0OyBpdCBpbnNlcnRzIG9ubHkgdGhlIGhpZ2hsaWdodGVkIHRleHQgYXQgdGhlIGN1cnNvciBpbiB0aGUgaW5wdXQgYm94IChvciBhdCB0aGUgZW5kKSwgZm9jdXNlcyB0aGUgYm94LCBhbmQgbmV2ZXIgc2VuZHMuIEVzYyBvciBhIGNsaWNrIGVsc2V3aGVyZSBjbG9zZXMgaXQuIFJpZ2h0LWNsaWNrIGluc2lkZSB0aGUgaW5wdXQgYm94IGtlZXBzIHRoZSBicm93c2VyJ3Mgb3duIG1lbnUsIGFuZCB3aXRoIG5vdGhpbmcgaGlnaGxpZ2h0ZWQgdGhlIG1lc3NhZ2UgbWVudSBhYm92ZSBpcyB1bmNoYW5nZWQuPC9saT48bGk+PGI+V2h5IHRoZSB3aG9sZSBtZXNzYWdlIHVzZWQgdG8gZ28gaW46PC9iPiB0aGUgbWVzc2FnZSBtZW51J3MgPGI+QWRkIHRvIGNoYXQ8L2I+IGFsd2F5cyBhcHBlbmRlZCB0aGUgZW50aXJlIG1lc3NhZ2UgKG9yIHRoZSBjb2RlIGJsb2NrIGNsaWNrZWQgb24pIGFuZCBpZ25vcmVkIHRoZSBoaWdobGlnaHQuIE5vcm1hbCBjb3B5IGFuZCBwYXN0ZSBvZiBhIGhpZ2hsaWdodCB3YXMgbmV2ZXIgYWZmZWN0ZWQuPC9saT48bGk+PGI+Q29kZSBibG9ja3MgaGF2ZSBhIGxhYmVsbGVkIGNvcHkgYnV0dG9uLjwvYj4gSXQgcmVhZHMgPGI+Y29weSBhbGw8L2I+LCBjaGFuZ2VzIHRvIDxiPmNvcGllZDwvYj4gZm9yIGFib3V0IDEuNSBzLCBhbmQgY29waWVzIHRoZSB3aG9sZSBibG9jaydzIGNvZGUgKG5vdCB0aGUgbGFuZ3VhZ2UgbGFiZWwpLiBJdCB1c2VzIHRoZSBicm93c2VyIGNsaXBib2FyZCBhbmQgZmFsbHMgYmFjayB0byBhIGhpZGRlbiB0ZXh0IGJveCBvbiBhIHBsYWluLWh0dHAgcGFnZS48L2xpPjxsaT5GaWxlIGNoYW5nZWQ6IDxjb2RlPnN0YXRpYy9ob3Jpem9uL2h6LWNoYXQtdXguanM8L2NvZGU+IG9ubHkgKG5vIHJlc3RhcnQgbmVlZGVkKS4gVGVzdGVkIGluIHRoZSBzYW5kYm94IHdpdGggYSBoZWFkbGVzcyBicm93c2VyOyBvbiB0aGUgRGVza3RvcCB0aGUgc2VydmVkIGZpbGUgd2FzIGNoZWNrZWQsIGFuZCB0aGUgY2xpY2tzIHRoZW1zZWx2ZXMgc3RpbGwgbmVlZCBhIGxvb2sgaW4gYSByZWFsIGJyb3dzZXIuPC9saT48L3VsPgo=").decode("utf-8")
PRE_JS="f21d04679f496d0353ca6c74fd6c2699ab6f3590cc9c425da0ff84cd389c94f7"; POST_JS="1e7edc91012a52f63768d26f1f1dd6160fd3483a91cdc43b4301c993a29bcbe4"
CHAT_STATES={"10e2e40bcaee28221ed39dfda68d2426514626ee67706d03b69fd1b092bc2c8b":"hd80 page (hd81/hd86 not run yet)","e77485c7e62475414e861238fb87cd4857211a32e62fa40e00d4ee8d37562f60":"page after hd81","58466f5579602656fc0d84d6be536ad838c70e641d86fded350de2cbe0efe129":"hd80 page + hd86","1b2f232bbf8ac9f64b769d65ee86fa1d3c4848f1050e4f4f29b56d8c2c4bb32c":"page after hd81 + hd86"}
HD81_MARK="var backend = null, nb = false; /* HD-81:"
GUARD=[HTML,CSS,"horizon.json","bin/horizon-server","server/src/agents.rs","server/src/skills.rs","server/src/main.rs","agents/horizon/agent.md","agents/zenith/agent.md","prompts/horizon-system.txt","prompts/grok-system.txt","media/leia/skill-index.md"]
def sha(b): return hashlib.sha256(b if isinstance(b,bytes) else b.encode("utf-8")).hexdigest()
def norm(t): return sha(re.sub(r"horizon-theme\.css\?v=[0-9-]+","horizon-theme.css?v=X",t))
def rdb(p): return open(p,"rb").read()
def log(*a):
    m=time.strftime("%H:%M:%S ")+" ".join(str(x) for x in a); print(m,flush=True)
    if DRY: return
    try:
        os.makedirs("tools",exist_ok=True); open(LOGF,"a",encoding="utf-8").write(m+"\n")
    except Exception: pass
def get(url):
    try:
        r=urllib.request.urlopen(urllib.request.Request(url,headers={"Cache-Control":"no-cache"}),timeout=30); return r.status,r.read()
    except urllib.error.HTTPError as e: return e.code,b""
    except Exception as e: return 0,str(e).encode()
def sh(cmd,t=60):
    p=subprocess.run(cmd,shell=True,capture_output=True,text=True,timeout=t); return p.returncode,(p.stdout+p.stderr).strip()
def guard():
    g={f:sha(rdb(f)) for f in GUARD if os.path.exists(f)}
    for f in sorted(os.listdir("static/horizon")) if os.path.isdir("static/horizon") else []:
        p="static/horizon/"+f
        if p!=JS and os.path.isfile(p) and ".bak." not in f: g[p]=sha(rdb(p))
    return g
def apply_js(t):
    if "HD-88 BEGIN" in t or "/* HD-88 */" in t: raise ValueError("already patched")
    for n,o,w in (("A1 paint innerHTML",A1_OLD,1),("A2 bind dataset",A2_OLD,1),("A3 title/aria strings",A3_OLD,2)):
        if t.count(o)!=w: raise ValueError("anchor %s found %d times (want %d)"%(n,t.count(o),w))
    if not t.rstrip().endswith("})();"): raise ValueError("file does not end with the IIFE close")
    return t.replace(A1_OLD,A1_NEW).replace(A2_OLD,A2_NEW).replace(A3_OLD,A3_NEW).rstrip("\n")+"\n"+BLOCK
def apply_wiki(t):
    if 'id="hd88-note"' in t: raise ValueError("already patched")
    s=t.find('<section id="msgtools">')
    if s<0 or t.count('<section id="msgtools">')!=1: raise ValueError("msgtools section anchor not found exactly once")
    e=t.find("</section>",s)
    k=t.rfind('<p class="top">',s,e)
    if e<0 or k<0: raise ValueError("msgtools section end anchor not found")
    return t[:k]+WIKI_HTML+t[k:]
ERRRE=re.compile(r"\b(error|panic(ked)?|fatal|traceback)\b",re.I)
def log_offset(): return os.path.getsize(SVCLOG) if os.path.exists(SVCLOG) else None
def log_new_errors(off):
    if off is None or not os.path.exists(SVCLOG): return None
    with open(SVCLOG,"rb") as f:
        f.seek(off); new=f.read().decode("utf-8","replace").splitlines()
    return [l[:160] for l in new if ERRRE.search(l)]
def svc_active():
    if SIM: return True,"sim (no systemd)"
    rc,o=sh("systemctl --user is-active horizon.service"); return o.strip()=="active",o.strip()
def served_checks(want_new,js_bytes):
    out=[]; ok=True
    css_disk=sha(rdb(CSS))
    for b in BASES:
        st,body=get(b+"/admin/chat")
        if st!=200: return False,["%s/admin/chat -> %s"%(b,st)]
        page=body.decode("utf-8","replace")
        m=re.search(r"(/admin/static/horizon/hz-chat-ux\.js[^\"'<> ]*)",page)
        if not m: return False,["%s page has no hz-chat-ux.js tag"%b]
        st,jb=get(b+m.group(1))
        if st!=200 or sha(jb)!=sha(js_bytes): return False,["%s served hz-chat-ux.js (%s, %d B) does not equal the file on disk (%d B)"%(b,st,len(jb),len(js_bytes))]
        jt=jb.decode("utf-8","replace")
        marks=["HD-88 BEGIN","hz-sel-menu","Add to chat","copy all","hz-code-copy-label"]
        have=[x for x in marks if x in jt]
        if want_new and len(have)!=len(marks): return False,["%s served JS lacks markers: %s"%(b,",".join(x for x in marks if x not in have))]
        if not want_new and "HD-88 BEGIN" in jt: return False,["%s still serves the HD-88 code after rollback"%b]
        if HD81_MARK not in page: return False,["%s served page lacks hd81's wizard markup (%s)"%(b,HD81_MARK)]
        mc=re.search(r"(/admin/static/css/horizon-theme\.css\?v=[0-9A-Za-z-]+)",page)
        if not mc: return False,["%s page has no horizon-theme.css link"%b]
        st,cb=get(b+mc.group(1))
        if st!=200 or sha(cb)!=css_disk: return False,["%s served CSS (%s) does not match the file on disk"%(b,st)]
        out.append("%s: page 200, JS served == disk (%d B, HD-88 markers %d/%d), hd81 wizard markup present, CSS %s served == disk"%(b,len(jb),len(have),len(marks),mc.group(1).split("v=")[1]))
    return ok,out
def restart():
    if SIM: return sh(os.environ["HD88_SIM_RESTART"],120) if os.environ.get("HD88_SIM_RESTART") else (0,"sim: no restart")
    return sh("systemctl --user restart horizon.service && sleep 3 && systemctl --user is-active horizon.service",120)
def atomic(path,data):
    tmp=path+".new."+TAG; open(tmp,"wb").write(data); os.replace(tmp,path)
def main():
    log("INTENT: HD-88 (1) right-click on highlighted text -> 'Add to chat' inserts only the highlight, (2) labelled 'copy all'/'copied' code-block button, (3) wiki entry after live checks | files:",JS,"+",WIKI,"| home",H,"| tag",TAG,"| dry-run" if DRY else "")
    log("FACTS: root cause of the 'whole text pasted' bug = the message right-click 'Add to chat' appended the whole message/code block and ignored the highlight; no copy/paste handler is involved. rendered/chat.html, theme CSS, binary are NOT touched (hd81/hd86 stay applicable).")
    for f in (JS,WIKI,HTML,CSS):
        if not os.path.isfile(f): log("ABORT: missing",f,"- nothing changed"); return 2
    raw=rdb(HTML); n=norm(raw.decode("utf-8")); G0=guard()
    log("chat.html raw sha",sha(raw)[:16],"normalized",n[:16],"=",CHAT_STATES.get(n,"UNKNOWN state (hd88 does not touch it; continuing)"))
    jraw=rdb(JS); jt=jraw.decode("utf-8"); wraw=rdb(WIKI); wt=wraw.decode("utf-8")
    log("hz-chat-ux.js sha",sha(jraw)[:16],"(%d B)"%len(jraw),"| media/horizon-help.html sha",sha(wraw)[:16])
    installed=("HD-88 BEGIN" in jt)
    if installed:
        log("hz-chat-ux.js already has the HD-88 block - no code change needed"); ok,m=served_checks(True,jraw)
        for x in m: log("served:",x)
        if not ok: log("FAIL: already installed but the served page disagrees"); return 1
        if 'id="hd88-note"' not in wt and not DRY:
            try: newwiki=apply_wiki(wt)
            except ValueError as e: log("wiki: skipped -",e); newwiki=None
            if newwiki:
                bk=WIKI+".bak."+TAG; open(bk,"wb").write(wraw)
                if rdb(bk)!=wraw: log("wiki backup mismatch - skipped"); return 1
                atomic(WIKI,newwiki.encode("utf-8")); log("wiki entry added, backup",bk)
        log("RESULT: PASS (already installed)"); return 0
    if sha(jraw)==PRE_JS: log("hz-chat-ux.js is the known tested baseline")
    else: log("WARN: hz-chat-ux.js is not the exact tested baseline (",sha(jraw)[:12],"vs",PRE_JS[:12],") - continuing only because every anchor matches exactly")
    try: newjs=apply_js(jt)
    except ValueError as e: log("ABORT:",e,"- nothing changed"); return 2
    njb=newjs.encode("utf-8")
    if sha(jraw)==PRE_JS and sha(njb)!=POST_JS: log("ABORT: patched file hash",sha(njb)[:16],"is not the tested result",POST_JS[:16],"- nothing changed"); return 2
    try: neww=apply_wiki(wt)
    except ValueError as e: log("ABORT (wiki anchor, checked up front):",e,"- nothing changed"); return 2
    ok,sa=svc_active(); log("service horizon.service:",sa)
    if not ok: log("ABORT: service is not active - nothing changed"); return 2
    ok,m=served_checks(False,jraw)
    for x in m: log("pre-check served:",x)
    if not ok: log("ABORT: live page is not serving the files on disk / not reachable - nothing changed"); return 2
    off=log_offset(); log("log baseline:",SVCLOG,"at byte",off if off is not None else "(no such file)")
    log("PRECONDITIONS OK | patched hz-chat-ux.js sha",sha(njb)[:16],"(%d -> %d B)"%(len(jraw),len(njb)))
    if DRY: log("DRY-RUN: no files written. RESULT: PASS (dry-run)"); return 0
    bkj=JS+".bak."+TAG; bkw=WIKI+".bak."+TAG
    open(bkj,"wb").write(jraw)
    if rdb(bkj)!=jraw: log("ABORT: backup does not match - nothing changed"); os.remove(bkj); return 2
    log("backup written and byte-verified:",bkj)
    restarted=False
    def rollback(why):
        log("ROLLBACK:",why); atomic(JS,rdb(bkj)); same=rdb(JS)==jraw
        ok2,m2=served_checks(False,jraw); log("hz-chat-ux.js restored, identical to backup:","yes" if same else "NO","| served:",("ok" if ok2 else m2))
        log("RESULT: FAIL (rolled back)"); return 1
    try:
        atomic(JS,njb); log("wrote",JS)
        if os.environ.get("HD88_FORCE_FAIL"): raise RuntimeError("forced failure (HD88_FORCE_FAIL) after the write")
        if sha(rdb(JS))!=sha(njb): raise RuntimeError("disk sha after write is not the patched result")
        ok,m=served_checks(True,njb)
        if not ok:
            log("served JS differs from disk (",m[0],") - the server may cache it; restarting the service once")
            rc,o=restart(); restarted=True; log("restart:",rc,o[-80:])
            ok,m=served_checks(True,njb)
            if not ok: raise RuntimeError("served check after restart: "+m[0])
        for x in m: log("live check:",x)
        ok,sa=svc_active(); log("live check: service horizon.service:",sa)
        if not ok: raise RuntimeError("service not active")
        G1=guard()
        if G1!=G0: raise RuntimeError("guard files changed: "+",".join(k for k in G0 if G0[k]!=G1.get(k)))
        log("live check: guard files unchanged:",len(G0),"(incl. rendered/chat.html raw hash, theme CSS, horizon.json, binary, sources)")
        errs=log_new_errors(off)
        if errs is None: log("live check: log",SVCLOG,"not found - skipped (warning)")
        elif errs: raise RuntimeError("horizon.log has new error lines: "+" | ".join(errs[:3]))
        else: log("live check: no new error lines in",SVCLOG,"since the baseline")
    except Exception as e: return rollback(str(e))
    wiki_state="added"
    try:
        open(bkw,"wb").write(wraw)
        if rdb(bkw)!=wraw: raise RuntimeError("wiki backup mismatch")
        atomic(WIKI,neww.encode("utf-8"))
        if 'id="hd88-note"' not in rdb(WIKI).decode("utf-8"): raise RuntimeError("wiki entry not found after write")
        log("wiki: entry added to media/horizon-help.html (Message tools section); backup",bkw)
        wok=True
        for b in BASES:
            st,hb=get(b+"/horizon/help"); ht=hb.decode("utf-8","replace"); c=ht.count('id="hd88-note"')
            log("wiki check",b,": /horizon/help status",st,"hd88 entry count",c,"| hd81 wiki section count",ht.count('id="hd81-newbot-agents"'))
            if st!=200 or c!=1: wok=False
        if not wok: raise RuntimeError("served /horizon/help does not show the hd88 entry exactly once")
    except Exception as e:
        atomic(WIKI,wraw); wiki_state="FAILED and restored ("+str(e)+")"; log("wiki:",wiki_state)
    log("RESULT: PASS | code live on",", ".join(BASES),"| restart:","YES" if restarted else "no (static file is read per request)","| wiki:",wiki_state)
    log("BACKUPS:",bkj,"|",bkw if wiki_state=="added" else "(wiki unchanged)","| log:",LOGF)
    log("MANUAL CHECK (needs a real browser; clipboard and right-click cannot be clicked from here, live confirmed by served markup only):")
    log("  1) Hard-refresh Horizon (Ctrl+Shift+R). In a reply with a code block the button now reads 'copy all'; click it, it shows 'copied', paste elsewhere: only the code.")
    log("  2) Highlight a few words in a reply, right-click them: a small olive menu 'Add to chat' appears. Click it: only those words land in the input, no send.")
    log("  3) Right-click with nothing highlighted: the usual Delete / Add to chat / Start from here menu; right-click inside the input: the browser's own menu. Esc closes the olive menu.")
    return 0
if __name__=="__main__": sys.exit(main())
