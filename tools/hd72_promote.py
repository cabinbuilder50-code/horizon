
import os,re,sys,json,subprocess,time,hashlib,shutil,base64,urllib.request,urllib.error
H=os.path.expanduser("~/horizon")
SIM=os.environ.get("HD72_SIM")
if SIM: H=SIM
os.chdir(H)
S=time.strftime("%Y%m%d-%H%M%S"); TAG=S+"-hd72-promote"
os.makedirs("tools",exist_ok=True)
LOG="tools/hd72-promote-%s.log"%S
E='</'+'script>'; BAD='<'+chr(92)+'/script>'
def log(*a):
    l=" ".join(str(x) for x in a); print(l,flush=True)
    with open(LOG,"a",encoding="utf-8") as f: f.write(l+"\n")
def sh(cmd,timeout=900):
    p=subprocess.run(cmd,shell=True,capture_output=True,text=True,timeout=timeout); return p.returncode,(p.stdout+p.stderr)
def rd(p): return open(p,encoding="utf-8").read()
def wr(p,t): open(p,"w",encoding="utf-8").write(t)
def http(url,timeout=20):
    try:
        r=urllib.request.urlopen(urllib.request.Request(url),timeout=timeout); return r.status,r.read()
    except urllib.error.HTTPError as e: return e.code,e.read()
    except Exception as e: return 0,str(e).encode()
BASES=["http://127.0.0.1:8091","http://<DESKTOP_LAN_IP>:8091"]
if SIM: BASES=["http://127.0.0.1:8092"]
d64=lambda s: base64.b64decode(s).decode("utf-8")
BOTNAME=d64("PHNjcmlwdCBpZD0iaHotYm90bmFtZSI+CihmdW5jdGlvbigpewogIHZhciBOQU1FUz17fSxNT0RFTFM9e30sREVGUz17bG9jYWw6Imhvcml6b24tc3lzdGVtLnR4dCIseGFpOiJncm9rLXN5c3RlbS50eHQifSxETT0iIixMQVNUPXt9LFJFQURZPWZhbHNlLE5BTUVNQVA9e30scGVuZGluZz1bXSx0aW1lcj1udWxsOwogIGZ1bmN0aW9uIG56KHMpe3JldHVybiAoc3x8IiIpLnJlcGxhY2UoL1x1RkUwRi9nLCIiKS5yZXBsYWNlKC9ccysvZywiICIpLnRyaW0oKTt9CiAgZnVuY3Rpb24gaXNYYWkobSl7cmV0dXJuIC9eeGFpXC8vaS50ZXN0KG18fCIiKXx8L2dyb2svaS50ZXN0KG18fCIiKTt9CiAgZnVuY3Rpb24gcGlsbEVsKCl7cmV0dXJuIGRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoIi5oei1waWNrZXItcm93IC5jb21wb3Nlci1waWxsIHNwYW4udHJ1bmNhdGUiKTt9CiAgZnVuY3Rpb24gYW5jaG9yRWwoKXtyZXR1cm4gZG9jdW1lbnQucXVlcnlTZWxlY3RvcigiLmh6LXBpY2tlci1yb3cgLmNvbXBvc2VyLW1lbnUiKTt9CiAgZnVuY3Rpb24gZGF0YSgpe3RyeXt2YXIgZT1waWxsRWwoKTtyZXR1cm4gKHdpbmRvdy5BbHBpbmUmJmUpP3dpbmRvdy5BbHBpbmUuJGRhdGEoZSk6bnVsbDt9Y2F0Y2goeCl7cmV0dXJuIG51bGw7fX0KICBmdW5jdGlvbiBjdXJNb2RlbCgpe3ZhciBkPWRhdGEoKTtpZihkJiZ0eXBlb2YgZC5jdXJyZW50TW9kZWw9PT0ic3RyaW5nIilyZXR1cm4gZC5jdXJyZW50TW9kZWw7dmFyIGU9cGlsbEVsKCk7cmV0dXJuIGU/KGUudGV4dENvbnRlbnR8fCIiKToiIjt9CiAgZnVuY3Rpb24gYmFja2VuZCgpe3JldHVybiBpc1hhaShjdXJNb2RlbCgpKT8ieGFpIjoibG9jYWwiO30KICBmdW5jdGlvbiBva0ZvcihmLGIpe2lmKCFOQU1FU1tmXSlyZXR1cm4gZmFsc2U7dmFyIG1tPU1PREVMU1tmXTtpZihtbSlyZXR1cm4gKG1tPT09Imdyb2siKT09PShiPT09InhhaSIpO3JldHVybiBmPT09REVGU1tiXTt9CiAgZnVuY3Rpb24gc2VsZWN0ZWRGaWxlKCl7CiAgICB2YXIgYj1iYWNrZW5kKCksZD1kYXRhKCksaSxrLGtzOwogICAgaWYoZCl7dHJ5e2tzPU9iamVjdC5rZXlzKGQpO2ZvcihpPTA7aTxrcy5sZW5ndGg7aSsrKXt2YXIgdj1kW2tzW2ldXTtpZih0eXBlb2Ygdj09PSJzdHJpbmciJiYvcHJvbXB0L2kudGVzdChrc1tpXSkmJm9rRm9yKHYsYikpcmV0dXJuIHY7fX1jYXRjaChlKXt9fQogICAgdHJ5e2ZvcihpPTA7aTxsb2NhbFN0b3JhZ2UubGVuZ3RoO2krKyl7az1sb2NhbFN0b3JhZ2Uua2V5KGkpO2lmKCEvcHJvbXB0L2kudGVzdChrKSljb250aW51ZTt2YXIgcmF3PWxvY2FsU3RvcmFnZS5nZXRJdGVtKGspLGM9W3Jhd10saj1udWxsO3RyeXtqPUpTT04ucGFyc2UocmF3KTt9Y2F0Y2goZSl7fQogICAgICBpZih0eXBlb2Ygaj09PSJzdHJpbmciKWMucHVzaChqKTtlbHNlIGlmKGomJnR5cGVvZiBqPT09Im9iamVjdCIpe2MucHVzaChqW2JdKTtjLnB1c2goai5zZWxlY3RlZCk7Yy5wdXNoKGouZmlsZSk7fQogICAgICBmb3IodmFyIG49MDtuPGMubGVuZ3RoO24rKyl7aWYodHlwZW9mIGNbbl09PT0ic3RyaW5nIiYmb2tGb3IoY1tuXSxiKSlyZXR1cm4gY1tuXTt9fX1jYXRjaChlKXt9CiAgICBpZihMQVNUW2JdJiZva0ZvcihMQVNUW2JdLGIpKXJldHVybiBMQVNUW2JdOwogICAgcmV0dXJuIERFRlNbYl07CiAgfQogIGZ1bmN0aW9uIHVwZGF0ZSgpewogICAgaWYoIVJFQURZKXJldHVybjt2YXIgYT1hbmNob3JFbCgpO2lmKCFhfHwhYS5wYXJlbnROb2RlfHwhcGlsbEVsKCkpcmV0dXJuOwogICAgdmFyIHNwPWRvY3VtZW50LmdldEVsZW1lbnRCeUlkKCJoei1ib3RuYW1lLWluIik7CiAgICBpZighc3Ape3NwPWRvY3VtZW50LmNyZWF0ZUVsZW1lbnQoInNwYW4iKTtzcC5pZD0iaHotYm90bmFtZS1pbiI7c3AuY2xhc3NOYW1lPSJoei1ib3QgaHotYm90LWluIjthLnBhcmVudE5vZGUuaW5zZXJ0QmVmb3JlKHNwLGEubmV4dFNpYmxpbmcpO30KICAgIHZhciBmPXNlbGVjdGVkRmlsZSgpLGluZm89TkFNRVNbZl18fHtuYW1lOmYsc2x1ZzoiY3VzdG9tIn07CiAgICBpZihzcC50ZXh0Q29udGVudCE9PWluZm8ubmFtZSlzcC50ZXh0Q29udGVudD1pbmZvLm5hbWU7CiAgICBzcC5zZXRBdHRyaWJ1dGUoImRhdGEtYm90IixpbmZvLnNsdWcpOwogICAgc3AudGl0bGU9aW5mby5zbHVnPT09ImN1c3RvbSI/IkFjdGl2ZSBib3QiOiJDbGljayB0byB1c2UgIitpbmZvLm5hbWUrIiBmb3IgdGhlIG5leHQgbWVzc2FnZSI7CiAgfQogIGZ1bmN0aW9uIG1vZGVsSWRzKCl7CiAgICB2YXIgaWRzPVtdLGQ9ZGF0YSgpLGk7CiAgICBpZihkJiZkLmF2YWlsYWJsZU1vZGVscyYmZC5hdmFpbGFibGVNb2RlbHMubGVuZ3RoKXtmb3IoaT0wO2k8ZC5hdmFpbGFibGVNb2RlbHMubGVuZ3RoO2krKyl7dmFyIGE9ZC5hdmFpbGFibGVNb2RlbHNbaV07aWRzLnB1c2godHlwZW9mIGE9PT0ic3RyaW5nIj9hOihhJiZhLmlkKSk7fX0KICAgIHJldHVybiBpZHMuZmlsdGVyKGZ1bmN0aW9uKHgpe3JldHVybiB0eXBlb2YgeD09PSJzdHJpbmciJiZ4O30pOwogIH0KICBmdW5jdGlvbiBzZXRNb2RlbChzbHVnKXsKICAgIHZhciBpZHM9bW9kZWxJZHMoKSx3YW50PShzbHVnPT09Inplbml0aCIpLGlkPW51bGwsaTsKICAgIGlmKGlzWGFpKGN1ck1vZGVsKCkpPT09d2FudClyZXR1cm47CiAgICBpZih3YW50KXtpZihETSYmaXNYYWkoRE0pJiZpZHMuaW5kZXhPZihETSk+PTApaWQ9RE07aWYoIWlkKXtmb3IoaT0wO2k8aWRzLmxlbmd0aDtpKyspe2lmKC9eeGFpXC8vaS50ZXN0KGlkc1tpXSkpe2lkPWlkc1tpXTticmVhazt9fX1pZighaWQpe2ZvcihpPTA7aTxpZHMubGVuZ3RoO2krKyl7aWYoL2dyb2svaS50ZXN0KGlkc1tpXSkpe2lkPWlkc1tpXTticmVhazt9fX19CiAgICBlbHNle2lmKERNJiYhaXNYYWkoRE0pJiZpZHMuaW5kZXhPZihETSk+PTApaWQ9RE07ZWxzZXtmb3IoaT0wO2k8aWRzLmxlbmd0aDtpKyspe2lmKCFpc1hhaShpZHNbaV0pKXtpZD1pZHNbaV07YnJlYWs7fX19fQogICAgaWYoIWlkKXJldHVybjsKICAgIHZhciBkPWRhdGEoKTtpZighZClyZXR1cm47CiAgICBpZih0eXBlb2YgZC5zZWxlY3RNb2RlbD09PSJmdW5jdGlvbiIpe2Quc2VsZWN0TW9kZWwoaWQpO31lbHNle2QuY3VycmVudE1vZGVsPWlkO30KICAgIHNldFRpbWVvdXQodXBkYXRlLDUwKTtzZXRUaW1lb3V0KHVwZGF0ZSw1MDApOwogIH0KICBmdW5jdGlvbiBkZWNvcmF0ZShyb290KXsKICAgIGlmKCFyb290fHxyb290Lm5vZGVUeXBlIT09MXx8IXJvb3QucXVlcnlTZWxlY3RvckFsbClyZXR1cm47CiAgICB2YXIgYWxsPXJvb3QucXVlcnlTZWxlY3RvckFsbCgic3BhbixiLHN0cm9uZyxkaXYsaSxlbSxzbWFsbCxhLHAiKSxpOwogICAgZm9yKGk9MDtpPGFsbC5sZW5ndGg7aSsrKXt2YXIgZWw9YWxsW2ldO2lmKGVsLmNoaWxkcmVuLmxlbmd0aHx8ZWwuY2xhc3NMaXN0LmNvbnRhaW5zKCJoei1ib3QiKSljb250aW51ZTsKICAgICAgdmFyIHNsPU5BTUVNQVBbbnooZWwudGV4dENvbnRlbnQpXTtpZihzbCl7ZWwuY2xhc3NMaXN0LmFkZCgiaHotYm90Iik7ZWwuc2V0QXR0cmlidXRlKCJkYXRhLWJvdCIsc2wpO2VsLnRpdGxlPSJDbGljayB0byB1c2UgdGhpcyBib3QgZm9yIHRoZSBuZXh0IG1lc3NhZ2UiO319CiAgfQogIGZ1bmN0aW9uIGZsdXNoKCl7dGltZXI9bnVsbDt2YXIgcD1wZW5kaW5nLnNwbGljZSgwLDIwMCksaTtmb3IoaT0wO2k8cC5sZW5ndGg7aSsrKWRlY29yYXRlKHBbaV0pO2RvY3VtZW50LmRpc3BhdGNoRXZlbnQobmV3IEN1c3RvbUV2ZW50KCJoei1sYWJlbHMiKSk7fQogIGZ1bmN0aW9uIG9ic2VydmUoKXsKICAgIG5ldyBNdXRhdGlvbk9ic2VydmVyKGZ1bmN0aW9uKG1zKXtmb3IodmFyIGk9MDtpPG1zLmxlbmd0aDtpKyspe3ZhciBhPW1zW2ldLmFkZGVkTm9kZXM7Zm9yKHZhciBqPTA7ajxhLmxlbmd0aDtqKyspe2lmKGFbal0ubm9kZVR5cGU9PT0xKXBlbmRpbmcucHVzaChhW2pdKTt9fQogICAgICBpZihwZW5kaW5nLmxlbmd0aCYmIXRpbWVyKXRpbWVyPXNldFRpbWVvdXQoZmx1c2gsMzAwKTt9KS5vYnNlcnZlKGRvY3VtZW50LmJvZHkse2NoaWxkTGlzdDp0cnVlLHN1YnRyZWU6dHJ1ZX0pOwogICAgZGVjb3JhdGUoZG9jdW1lbnQuYm9keSk7ZG9jdW1lbnQuZGlzcGF0Y2hFdmVudChuZXcgQ3VzdG9tRXZlbnQoImh6LWxhYmVscyIpKTsKICB9CiAgZG9jdW1lbnQuYWRkRXZlbnRMaXN0ZW5lcigiY2xpY2siLGZ1bmN0aW9uKGV2KXsKICAgIHZhciB0PWV2LnRhcmdldCxlbD10JiZ0LmNsb3Nlc3Q/dC5jbG9zZXN0KCIuaHotYm90Iik6bnVsbCxzbD1lbD9lbC5nZXRBdHRyaWJ1dGUoImRhdGEtYm90Iik6bnVsbDsKICAgIGlmKCFlbCYmdCYmdC5ub2RlVHlwZT09PTEmJiF0LmNoaWxkcmVuLmxlbmd0aCl7c2w9TkFNRU1BUFtueih0LnRleHRDb250ZW50KV18fG51bGw7fQogICAgaWYoc2w9PT0iaG9yaXpvbiJ8fHNsPT09Inplbml0aCIpe2V2LnByZXZlbnREZWZhdWx0KCk7ZXYuc3RvcFByb3BhZ2F0aW9uKCk7c2V0TW9kZWwoc2wpO30KICB9LHRydWUpOwogIHZhciBvZj13aW5kb3cuZmV0Y2g7CiAgaWYob2Ype3dpbmRvdy5mZXRjaD1mdW5jdGlvbigpe3ZhciBhPWFyZ3VtZW50cyxwPW9mLmFwcGx5KHRoaXMsYSk7dHJ5e3ZhciB1PSh0eXBlb2YgYVswXT09PSJzdHJpbmciKT9hWzBdOigoYVswXSYmYVswXS51cmwpfHwiIik7CiAgICBpZih1LmluZGV4T2YoIi92MS9jaGF0L2NvbXBsZXRpb25zIik+PTApe3AudGhlbihmdW5jdGlvbihyKXt0cnl7dmFyIGg9ci5oZWFkZXJzLmdldCgiWC1Ib3Jpem9uLVByb21wdCIpO2lmKGgpe0xBU1RbaXNYYWkoY3VyTW9kZWwoKSk/InhhaSI6ImxvY2FsIl09aDt1cGRhdGUoKTt9fWNhdGNoKGUpe319KTt9fWNhdGNoKGUpe31yZXR1cm4gcDt9O30KICBmdW5jdGlvbiBpbml0KCl7CiAgICBmZXRjaCgiL2hvcml6b24vcHJvbXB0cyIpLnRoZW4oZnVuY3Rpb24ocil7cmV0dXJuIHIuanNvbigpO30pLnRoZW4oZnVuY3Rpb24oail7CiAgICAgIHZhciBuPWoubmFtZXN8fHt9O05BTUVTPW47TU9ERUxTPWoubW9kZWxzfHx7fTtETT1qLmRlZmF1bHRfbW9kZWx8fCIiO2lmKGouZGVmYXVsdHMpe0RFRlM9ai5kZWZhdWx0czt9CiAgICAgIE5BTUVNQVA9e307Zm9yKHZhciBmIGluIG4pe2lmKG5bZl0uc2x1ZyE9PSJjdXN0b20iKU5BTUVNQVBbbnoobltmXS5uYW1lKV09bltmXS5zbHVnO30KICAgICAgTkFNRU1BUFtueigiXHVEODNDXHVERjA1IEhvcml6b24iKV09Imhvcml6b24iO05BTUVNQVBbbnooIlx1MjYwMVx1RkUwRiBaZW5pdGgiKV09Inplbml0aCI7CiAgICAgIFJFQURZPXRydWU7dXBkYXRlKCk7c2V0SW50ZXJ2YWwodXBkYXRlLDEwMDApO29ic2VydmUoKTsKICAgIH0pLmNhdGNoKGZ1bmN0aW9uKCl7fSk7CiAgfQogIGlmKGRvY3VtZW50LnJlYWR5U3RhdGU9PT0ibG9hZGluZyIpZG9jdW1lbnQuYWRkRXZlbnRMaXN0ZW5lcigiRE9NQ29udGVudExvYWRlZCIsaW5pdCk7ZWxzZSBpbml0KCk7Cn0pKCk7Cjwvc2NyaXB0Pg=="); ADMIN=d64("PHNjcmlwdCBpZD0iaHotYWRtaW4iPgooZnVuY3Rpb24oKXsKICB2YXIgVVJMXz0iaHR0cDovLzE3Mi4yNi4yMzQuMTk5OjgwMDAvYWRtaW4iLE1PREU9Im92ZXJsYXkiLG92PW51bGw7CiAgZnVuY3Rpb24gb3Blbk92KCl7CiAgICBpZighb3Ype292PWRvY3VtZW50LmNyZWF0ZUVsZW1lbnQoImRpdiIpO292LmlkPSJoei1hZG1pbi1vdiI7CiAgICAgIHZhciBiYXI9ZG9jdW1lbnQuY3JlYXRlRWxlbWVudCgiZGl2Iik7YmFyLmNsYXNzTmFtZT0iYmFyIjt2YXIgYnQ9ZG9jdW1lbnQuY3JlYXRlRWxlbWVudCgiYnV0dG9uIik7YnQudHlwZT0iYnV0dG9uIjtidC50ZXh0Q29udGVudD0iXHUyMTkwIEJhY2sgdG8gSG9yaXpvbiI7YnQub25jbGljaz1mdW5jdGlvbigpe292LmNsYXNzTGlzdC5yZW1vdmUoIm9uIik7fTsKICAgICAgYmFyLmFwcGVuZENoaWxkKGJ0KTt2YXIgZnI9ZG9jdW1lbnQuY3JlYXRlRWxlbWVudCgiaWZyYW1lIik7ZnIuc3JjPVVSTF87b3YuYXBwZW5kQ2hpbGQoYmFyKTtvdi5hcHBlbmRDaGlsZChmcik7ZG9jdW1lbnQuYm9keS5hcHBlbmRDaGlsZChvdik7fQogICAgb3YuY2xhc3NMaXN0LmFkZCgib24iKTsKICB9CiAgZnVuY3Rpb24gYWRkKCl7CiAgICB2YXIgbD1kb2N1bWVudC5xdWVyeVNlbGVjdG9yQWxsKCIuaHotYm90IiksaTsKICAgIGZvcihpPTA7aTxsLmxlbmd0aDtpKyspe3ZhciBlbD1sW2ldO2lmKGVsLmlkPT09Imh6LWJvdG5hbWUtaW4ifHxlbC5jbGFzc0xpc3QuY29udGFpbnMoImh6LWJvdC1pbiIpKWNvbnRpbnVlOwogICAgICB2YXIgbj1lbC5uZXh0U2libGluZztpZihuJiZuLm5vZGVUeXBlPT09MSYmbi5jbGFzc0xpc3QuY29udGFpbnMoImh6LWFkbWluIikpY29udGludWU7CiAgICAgIHZhciBhPWRvY3VtZW50LmNyZWF0ZUVsZW1lbnQoImEiKTthLmNsYXNzTmFtZT0iaHotYWRtaW4iO2EudGV4dENvbnRlbnQ9ImFkbWluIjthLmhyZWY9VVJMXzthLnRpdGxlPSJPcGVuIFN0dWRpbyBvTUxYIGFkbWluIjsKICAgICAgaWYoTU9ERSE9PSJvdmVybGF5Iil7YS50YXJnZXQ9Il9ibGFuayI7YS5yZWw9Im5vb3BlbmVyIjt9CiAgICAgIGVsLnBhcmVudE5vZGUuaW5zZXJ0QmVmb3JlKGEsZWwubmV4dFNpYmxpbmcpO30KICB9CiAgZG9jdW1lbnQuYWRkRXZlbnRMaXN0ZW5lcigiY2xpY2siLGZ1bmN0aW9uKGV2KXt2YXIgdD1ldi50YXJnZXQ7aWYoTU9ERT09PSJvdmVybGF5IiYmdCYmdC5jbGFzc0xpc3QmJnQuY2xhc3NMaXN0LmNvbnRhaW5zKCJoei1hZG1pbiIpKXtldi5wcmV2ZW50RGVmYXVsdCgpO2V2LnN0b3BQcm9wYWdhdGlvbigpO29wZW5PdigpO319LHRydWUpOwogIGRvY3VtZW50LmFkZEV2ZW50TGlzdGVuZXIoImh6LWxhYmVscyIsYWRkKTsKfSkoKTsKPC9zY3JpcHQ+"); CSSBOT=d64("LyogaGQ3MiBib3QgbmFtZXMgKi8KLmh6LWJvdFtkYXRhLWJvdD0iaG9yaXpvbiJdLC5oei1ib3RbZGF0YS1ib3Q9Inplbml0aCJde2N1cnNvcjpwb2ludGVyfQouaHotYm90W2RhdGEtYm90PSJob3Jpem9uIl06aG92ZXIsLmh6LWJvdFtkYXRhLWJvdD0iemVuaXRoIl06aG92ZXJ7dGV4dC1kZWNvcmF0aW9uOnVuZGVybGluZX0KLmh6LWJvdC1pbnttYXJnaW4tbGVmdDouNWVtO3BhZGRpbmc6MCAuNWVtO2JvcmRlcjoxcHggc29saWQgIzc4ODI0Yjtib3JkZXItcmFkaXVzOjk5OXB4O2NvbG9yOiM3ODgyNGI7Zm9udC1zaXplOi44NWVtO3doaXRlLXNwYWNlOm5vd3JhcH0K"); CSSADMIN=d64("LyogaGQ3MiBhZG1pbiBsaW5rICovCi5oei1hZG1pbnttYXJnaW4tbGVmdDouNmVtO2ZvbnQtc2l6ZTouOGVtO2NvbG9yOiNjMmMyYjAgIWltcG9ydGFudDtib3JkZXI6MXB4IHNvbGlkICM3ODgyNGI7Ym9yZGVyLXJhZGl1czo0cHg7cGFkZGluZzowIC40ZW07dGV4dC1kZWNvcmF0aW9uOm5vbmU7Y3Vyc29yOnBvaW50ZXJ9Ci5oei1hZG1pbjpob3ZlcntiYWNrZ3JvdW5kOiM3ODgyNGI7Y29sb3I6IzIyMjIyMiAhaW1wb3J0YW50fQojaHotYWRtaW4tb3Z7cG9zaXRpb246Zml4ZWQ7dG9wOjA7cmlnaHQ6MDtib3R0b206MDtsZWZ0OjA7ei1pbmRleDoyMTQ3NDgzMDAwO2JhY2tncm91bmQ6IzIyMjIyMjtkaXNwbGF5Om5vbmU7ZmxleC1kaXJlY3Rpb246Y29sdW1ufQojaHotYWRtaW4tb3Yub257ZGlzcGxheTpmbGV4fQojaHotYWRtaW4tb3YgLmJhcntwYWRkaW5nOi41ZW0gLjc1ZW07YmFja2dyb3VuZDojMjIyMjIyO2JvcmRlci1ib3R0b206MXB4IHNvbGlkICM3ODgyNGJ9CiNoei1hZG1pbi1vdiBidXR0b257YmFja2dyb3VuZDojNzg4MjRiO2NvbG9yOiMyMjIyMjI7Ym9yZGVyOjA7Ym9yZGVyLXJhZGl1czo2cHg7cGFkZGluZzouNWVtIDFlbTtmb250LXdlaWdodDo2MDA7Y3Vyc29yOnBvaW50ZXJ9CiNoei1hZG1pbi1vdiBpZnJhbWV7ZmxleDoxO2JvcmRlcjowO3dpZHRoOjEwMCU7YmFja2dyb3VuZDojZmZmfQo=")
HTML="rendered/chat.html"; CSS="static/css/horizon-theme.css"; HELP="media/horizon-help.html"
FILES=[HTML,CSS,HELP]
log("HD-72 promote start",S,"tag",TAG)
for f in FILES:
    shutil.copy2(f,f+".bak."+TAG); log("backup",f+".bak."+TAG)
SNAP={f:rd(f) for f in FILES}
def rollback(why):
    for f,t in SNAP.items(): wr(f,t)
    log("ROLLBACK all files:",why); return False
def tags(t): return len(re.findall(r"<script\b",t)),len(re.findall(r"<\/script>",t))
def main():
    # gate 0: server side 1a must already be live
    if "pub fn apply_label" not in rd("server/src/promptpick.rs"): return rollback("1a not applied in promptpick.rs")
    # gate 1: server tests with the one known pre-existing failure skipped (no binary is installed)
    rc,o=sh("cd server && cargo test --release --offline -- --skip chat::tests::injects_when_missing_and_defaults 2>&1 | tail -8",1500); log(o)
    if rc!=0 or "test result: ok" not in o: return rollback("cargo test failed")
    # gate 2: payload JS syntax (node if present)
    if sh("which node")[0]==0:
        for nm,blk in (("botname",BOTNAME),("admin",ADMIN)):
            js=blk.replace('<script id="hz-botname">',"").replace('<script id="hz-admin">',"").replace(E,"")
            wr("/tmp/hd72p.js",js); rc,o=sh("node --check /tmp/hd72p.js")
            if rc!=0: return rollback("payload syntax "+nm+": "+o[:200])
        log("payload syntax OK (node --check)")
    h=rd(HTML); o_open,o_close=tags(h); log("chat.html script tags before: open",o_open,"close",o_close,"| literal <\\/script> count:",h.count(BAD))
    a=h.find('<script id="hz-botname">')
    if a<0: return rollback("hz-botname block not found")
    z=h.rfind("</body>")
    if z<a: return rollback("no </body> after the block")
    h2=h[:a]+BOTNAME+"\n"+ADMIN+"\n"+h[z:]
    h2=h2.replace(BAD,E)
    n_open,n_close=tags(h2)
    if n_open!=n_close: return rollback("unbalanced script tags after patch %d/%d"%(n_open,n_close))
    wr(HTML,h2); log("chat.html patched: script tags",n_open,"/",n_close,"; hz blocks replaced, literal bad closers:",h2.count(BAD))
    c=rd(CSS)
    if "/* hd72 bot names */" not in c: c=c.rstrip()+"\n"+CSSBOT
    if "/* hd72 admin link */" not in c: c=c.rstrip()+"\n"+CSSADMIN
    wr(CSS,c)
    # live checks on both addresses
    for b in BASES:
        st,body=http(b+"/admin/chat"); t=body.decode("utf-8","replace")
        if st!=200: return rollback("page status %d on %s"%(st,b))
        if "function pillEl" not in t or 'id="hz-admin"' not in t or "openOv" not in t: return rollback("served page lacks new blocks on "+b)
        if BAD in t: return rollback("served page still has bad closers on "+b)
        so,sc=tags(t)
        if so!=sc: return rollback("served page script tags unbalanced %d/%d on %s"%(so,sc,b))
        log("verify served page",b,"script tags",so,"/",sc,"OK; has pillEl + admin overlay code")
        st2,cb=http(b+"/admin/static/css/horizon-theme.css")
        if st2!=200 or b"html{font-size:105% !important}" not in cb or b"hz-admin" not in cb or b"hz-bot-in" not in cb: return rollback("served css lacks rules on "+b)
        if hashlib.sha256(cb).hexdigest()!=hashlib.sha256(open(CSS,"rb").read()).hexdigest(): return rollback("served css sha differs from file on "+b)
        log("verify served css sha matches file + root/bot/admin rules",b)
        st3,pb=http(b+"/horizon/prompts")
        try: j=json.loads(pb.decode())
        except Exception: return rollback("prompts not json on "+b)
        nm=j.get("names",{})
        if nm.get("grok-system.txt",{}).get("name")!="\u2601\ufe0f Zenith" or nm.get("horizon-system.txt",{}).get("name")!="\U0001F305 Horizon": return rollback("names wrong on "+b)
        log("verify /horizon/prompts names OK",b)
    rc,o=sh("systemctl --user is-active horizon")
    if not SIM and o.strip()!="active": return rollback("service not active: "+o.strip())
    # optional real-browser smoke test (non-fatal): needs python playwright + a chrome/chromium binary
    try:
        chrome=next((x for x in ("google-chrome","google-chrome-stable","chromium","chromium-browser") if shutil.which(x)),None)
        rc,_=sh("python3 -c 'import playwright'")
        if chrome and rc==0 and not SIM:
            code=("from playwright.sync_api import sync_playwright\n"
                  "with sync_playwright() as p:\n"
                  " b=p.chromium.launch(executable_path='%s',headless=True,args=['--no-sandbox'])\n"
                  " pg=b.new_context(viewport={'width':1024,'height':1366}).new_page()\n"
                  " er=[]; pg.on('pageerror',lambda e:er.append(str(e)[:100]))\n"
                  " pg.goto('http://127.0.0.1:8091/admin/chat',wait_until='networkidle'); pg.wait_for_timeout(3000)\n"
                  " print('pill',pg.evaluate(\"()=>{const e=document.getElementById('hz-botname-in');return e&&e.textContent}\"),'rootfont',pg.evaluate(\"()=>getComputedStyle(document.documentElement).fontSize\"),'errors',er)\n"
                  " b.close()\n")%shutil.which(chrome)
            wr("/tmp/hd72_smoke.py",code); rc,o=sh("python3 /tmp/hd72_smoke.py",120); log("browser smoke (non-fatal):",o.strip()[-300:])
        else: log("browser smoke skipped (no playwright/chrome on Desktop)")
    except Exception as e: log("browser smoke not completed:",repr(e)[:150])
    # help page: wording only after live checks passed
    hp=rd(HELP)
    new=hp.replace("Served; browser test pending.","Tested in headless Chromium at desktop and iPad sizes on the sandbox copy of this page; Desktop page checked by fetch.")
    new=new.replace("(Qwen label served, not yet chat-tested)","(Qwen label served and unit-tested; a real Qwen reply was not available to test)")
    if new!=hp: wr(HELP,new); log("help page wording updated")
    else: log("help page wording unchanged (markers not found)")
    return True
ok=False
try: ok=main()
except Exception as e: rollback("exception "+repr(e))
log("RESULT:","PASS" if ok else "FAILED (rolled back)","| backups tag",TAG,"| log",LOG)
