#!/usr/bin/env python3
"""HD-100: LAN-only RAG bot for Horizon (one script: intent, validate, backup, develop, test gate, auto-rollback, double-verify, commit+push).

Adds:  tools/hzrag-mcp.py (stdio MCP, read-only tools query/stats/list_collections) registered as horizon.json mcp_local_servers.hzrag,
       hzrag__query / hzrag__stats / hzrag__list_collections in mcp_allowed_tools, agents/<slug>/agent.md, skills/lan-rag/skill.md,
       one line in media/leia/skill-index.md, .gitignore entries for .venv-rag/ and data/.
Local:  ~/horizon/.venv-rag (python venv), ~/horizon/data/models/qwen3-embedding-0.6b (Qwen/Qwen3-Embedding-0.6B, one-time Hugging Face download),
       ~/horizon/data/hermes-chroma_db (read-only rsync copy of studio:/Volumes/StudioModels/RAG/hermes-chroma_db).
Never: Rust server or wiki edits, writes on the Studio, writes under ~/.hermes or ~/.local/bin, sudo, cloud services, printing secrets.
Usage: python3 ~/horizon/tools/hd100_lan_rag_bot.py [--no-push]
"""
import base64, hashlib, json, os, re, shutil, subprocess, sys, time, urllib.request
from datetime import datetime

ROOT = os.path.expanduser("~/horizon"); os.chdir(ROOT)
TAG = datetime.now().strftime("%Y%m%d-%H%M%S") + "-hd100"
LOG = f"tools/hd100-run-{TAG}.log"; BK = f"backups/hd100-{TAG}"
LOC = "http://127.0.0.1:8091"; UNIT = "horizon.service"
STUDIO_DB = "/Volumes/StudioModels/RAG/hermes-chroma_db"; COLL = "agent-memory"
VENV = os.path.join(ROOT, ".venv-rag"); VPY = os.path.join(VENV, "bin/python")
MODEL_DIR = os.path.join(ROOT, "data/models/qwen3-embedding-0.6b"); MODEL_DATA_SIZE = 1191586416; MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"; MODEL_DIM = 1024
DB = os.path.join(ROOT, "data/hermes-chroma_db")
MCP_REL = "tools/hzrag-mcp.py"; SKILL = "lan-rag"; SKILL_REL = f"skills/{SKILL}/skill.md"; IDX = "media/leia/skill-index.md"
TOOLS3 = ["hzrag__query", "hzrag__stats", "hzrag__list_collections"]
NO_PUSH = "--no-push" in sys.argv
MCP_B64 = "IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwoiIiJoenJhZy1tY3A6IExBTi1vbmx5LCBSRUFELU9OTFkgUkFHIHRvb2xzIGZvciBIb3Jpem9uIChzdGRpbyBNQ1AsIG5ld2xpbmUgSlNPTi1SUEMpLiBIRC0xMDAuCgpUb29sczogcXVlcnksIHN0YXRzLCBsaXN0X2NvbGxlY3Rpb25zLiBUaGVyZSBhcmUgbm8gd3JpdGUgdG9vbHMgYW5kIG5vbmUgd2lsbCBiZSBhZGRlZC4KU3RvcmU6IGEgcmVhZC1vbmx5IExBTiBjb3B5IG9mIHRoZSBTdHVkaW8ncyBIZXJtZXMgQ2hyb21hIHN0b3JlIChIWlJBR19EQiwgZGVmYXVsdCB+L2hvcml6b24vZGF0YS9oZXJtZXMtY2hyb21hX2RiKS4KRW1iZWRkZXI6IFF3ZW4vUXdlbjMtRW1iZWRkaW5nLTAuNkIgKG9wZW4gc291cmNlLCAxMDI0LWRpbSwgbGFzdC10b2tlbiBwb29saW5nLCBMMi1ub3JtYWxpc2VkKSBydW4gbG9jYWxseSB3aXRoIFB5VG9yY2ggb24gQ1BVCmZyb20gSFpSQUdfTU9ERUxfRElSLiBOb3RoaW5nIGlzIGZldGNoZWQgYXQgcXVlcnkgdGltZSAoSEZfSFVCX09GRkxJTkU9MSwgQ2hyb21hIHRlbGVtZXRyeSBvZmYpLCBzbyBxdWVyaWVzIG5ldmVyIGxlYXZlIHRoaXMgYm94LgpSZWdpc3RlcmVkIGluIGhvcml6b24uanNvbiBhcyBtY3BfbG9jYWxfc2VydmVycy5oenJhZzsgSG9yaXpvbiBuYW1lcyB0aGUgdG9vbHMgaHpyYWdfX3F1ZXJ5LCBoenJhZ19fc3RhdHMsIGh6cmFnX19saXN0X2NvbGxlY3Rpb25zLgpIZWF2eSBpbXBvcnRzIGhhcHBlbiBvbmx5IGluc2lkZSB0b29scy9jYWxsIHNvIHRvb2xzL2xpc3QgYW5zd2VycyBpbiB3ZWxsIHVuZGVyIGEgc2Vjb25kLgoiIiIKaW1wb3J0IGpzb24sIG9zLCBzeXMsIHRpbWUKCm9zLmVudmlyb24uc2V0ZGVmYXVsdCgiQU5PTllNSVpFRF9URUxFTUVUUlkiLCAiRmFsc2UiKQpvcy5lbnZpcm9uLnNldGRlZmF1bHQoIkhGX0hVQl9PRkZMSU5FIiwgIjEiKQpvcy5lbnZpcm9uLnNldGRlZmF1bHQoIlRPS0VOSVpFUlNfUEFSQUxMRUxJU00iLCAiZmFsc2UiKQpvcy5lbnZpcm9uLnNldGRlZmF1bHQoIlRSQU5TRk9STUVSU19PRkZMSU5FIiwgIjEiKQpIT01FID0gb3MucGF0aC5leHBhbmR1c2VyKCJ+IikKREIgPSBvcy5lbnZpcm9uLmdldCgiSFpSQUdfREIiLCBvcy5wYXRoLmpvaW4oSE9NRSwgImhvcml6b24vZGF0YS9oZXJtZXMtY2hyb21hX2RiIikpCk1PREVMX0RJUiA9IG9zLmVudmlyb24uZ2V0KCJIWlJBR19NT0RFTF9ESVIiLCBvcy5wYXRoLmpvaW4oSE9NRSwgImhvcml6b24vZGF0YS9tb2RlbHMvcXdlbjMtZW1iZWRkaW5nLTAuNmIiKSkKREVGQVVMVF9DT0xMID0gb3MuZW52aXJvbi5nZXQoIkhaUkFHX0NPTExFQ1RJT04iLCAiYWdlbnQtbWVtb3J5IikKTU9ERUxfTkFNRSA9ICJRd2VuL1F3ZW4zLUVtYmVkZGluZy0wLjZCIChQeVRvcmNoIENQVSwgMTAyNC1kaW0pIgpNQVhfVE9QSyA9IDIwClNOSVAgPSA5MDAKClRPT0xTID0gWwogICAgeyJuYW1lIjogInF1ZXJ5IiwgImRlc2NyaXB0aW9uIjogIlJFQUQtT05MWSBzZW1hbnRpYyBzZWFyY2ggb2YgQmxha2UncyBMQU4gQ2hyb21hIHN0b3JlIChIZXJtZXMgYWdlbnQgbWVtb3J5KS4gRW1iZWRzIHRoZSBxdWVyeSBsb2NhbGx5IHdpdGggUXdlbjMtRW1iZWRkaW5nLTAuNkIgYW5kIHJldHVybnMgdGhlIHRvcCBwYXNzYWdlcyB3aXRoIGlkLCBkaXN0YW5jZSwgbWV0YWRhdGEgYW5kIHRleHQuIE5ldmVyIHdyaXRlcy4iLAogICAgICJpbnB1dFNjaGVtYSI6IHsidHlwZSI6ICJvYmplY3QiLCAicHJvcGVydGllcyI6IHsKICAgICAgICAgInF1ZXJ5IjogeyJ0eXBlIjogInN0cmluZyIsICJkZXNjcmlwdGlvbiI6ICJXaGF0IHRvIGxvb2sgZm9yOiAzIHRvIDEyIGtleXdvcmRzIG9yIGEgc2hvcnQgcXVlc3Rpb24uIn0sCiAgICAgICAgICJjb2xsZWN0aW9uIjogeyJ0eXBlIjogInN0cmluZyIsICJkZXNjcmlwdGlvbiI6ICJDb2xsZWN0aW9uIG5hbWUgKGRlZmF1bHQgYWdlbnQtbWVtb3J5KS4gU2VlIGxpc3RfY29sbGVjdGlvbnMuIn0sCiAgICAgICAgICJ0b3BfayI6IHsidHlwZSI6ICJpbnRlZ2VyIiwgImRlc2NyaXB0aW9uIjogIlBhc3NhZ2VzIHRvIHJldHVybiwgMSB0byAyMCAoZGVmYXVsdCA1KS4ifX0sCiAgICAgICAgICJyZXF1aXJlZCI6IFsicXVlcnkiXX19LAogICAgeyJuYW1lIjogInN0YXRzIiwgImRlc2NyaXB0aW9uIjogIlJFQUQtT05MWSBzdG9yZSBmYWN0czogc3RvcmUgcGF0aCwgY29weSB0aW1lLCBlbWJlZGRpbmcgbW9kZWwsIGFuZCBwZXItY29sbGVjdGlvbiBkb2N1bWVudCBjb3VudHMgYW5kIHZlY3RvciBkaW1lbnNpb24uIiwKICAgICAiaW5wdXRTY2hlbWEiOiB7InR5cGUiOiAib2JqZWN0IiwgInByb3BlcnRpZXMiOiB7fX19LAogICAgeyJuYW1lIjogImxpc3RfY29sbGVjdGlvbnMiLCAiZGVzY3JpcHRpb24iOiAiUkVBRC1PTkxZIGxpc3Qgb2YgdGhlIGNvbGxlY3Rpb24gbmFtZXMgaW4gdGhlIExBTiBDaHJvbWEgc3RvcmUgd2l0aCB0aGVpciBkb2N1bWVudCBjb3VudHMuIiwKICAgICAiaW5wdXRTY2hlbWEiOiB7InR5cGUiOiAib2JqZWN0IiwgInByb3BlcnRpZXMiOiB7fX19LApdCgoKY2xhc3MgRW1iZWRkZXI6CiAgICAiIiJRd2VuL1F3ZW4zLUVtYmVkZGluZy0wLjZCIChleGFjdCBvcmlnaW5hbCB3ZWlnaHRzLCBQeVRvcmNoIENQVSk6IGxhc3QtdG9rZW4gcG9vbGluZywgbGVmdCBwYWRkaW5nLCBMMi1ub3JtYWxpc2VkLCAxMDI0LWRpbS4KICAgIEJsYWtlJ3MgY2hvc2VuIFJBRyBlbWJlZGRlcjsgdGhlIFN0dWRpbydzIG9NTFggc2VydmVzIGEgcXVhbnRpemVkIGJ1aWxkIG9mIHRoZSBzYW1lIG1vZGVsLCB0aGVzZSBhcmUgdGhlIG9yaWdpbmFsIHdlaWdodHMuIiIiCiAgICBfaW5zdCA9IE5vbmUKCiAgICBAY2xhc3NtZXRob2QKICAgIGRlZiBnZXQoY2xzKToKICAgICAgICBpZiBjbHMuX2luc3QgaXMgTm9uZToKICAgICAgICAgICAgY2xzLl9pbnN0ID0gY2xzKCkKICAgICAgICByZXR1cm4gY2xzLl9pbnN0CgogICAgZGVmIF9faW5pdF9fKHNlbGYpOgogICAgICAgIGltcG9ydCB0b3JjaAogICAgICAgIGZyb20gdHJhbnNmb3JtZXJzIGltcG9ydCBBdXRvTW9kZWwsIEF1dG9Ub2tlbml6ZXIKICAgICAgICBzZWxmLnRvcmNoID0gdG9yY2gKICAgICAgICB0b3JjaC5zZXRfbnVtX3RocmVhZHMoaW50KG9zLmVudmlyb24uZ2V0KCJIWlJBR19USFJFQURTIiwgc3RyKG9zLmNwdV9jb3VudCgpIG9yIDQpKSkpCiAgICAgICAgZHQgPSBvcy5lbnZpcm9uLmdldCgiSFpSQUdfRFRZUEUiLCAiZmxvYXQzMiIpCiAgICAgICAgc2VsZi5kdHlwZV9uYW1lID0gZHQKICAgICAgICBzZWxmLnRvayA9IEF1dG9Ub2tlbml6ZXIuZnJvbV9wcmV0cmFpbmVkKE1PREVMX0RJUiwgcGFkZGluZ19zaWRlPSJsZWZ0IikKICAgICAgICB0cnk6CiAgICAgICAgICAgIHNlbGYubW9kZWwgPSBBdXRvTW9kZWwuZnJvbV9wcmV0cmFpbmVkKE1PREVMX0RJUiwgZHR5cGU9Z2V0YXR0cih0b3JjaCwgZHQpLCBsb3dfY3B1X21lbV91c2FnZT1UcnVlKS5ldmFsKCkKICAgICAgICBleGNlcHQgVHlwZUVycm9yOgogICAgICAgICAgICBzZWxmLm1vZGVsID0gQXV0b01vZGVsLmZyb21fcHJldHJhaW5lZChNT0RFTF9ESVIsIHRvcmNoX2R0eXBlPWdldGF0dHIodG9yY2gsIGR0KSwgbG93X2NwdV9tZW1fdXNhZ2U9VHJ1ZSkuZXZhbCgpCiAgICAgICAgc2VsZi5tYXhfbGVuID0gaW50KG9zLmVudmlyb24uZ2V0KCJIWlJBR19NQVhfVE9LRU5TIiwgIjgxOTIiKSkKICAgICAgICBzZWxmLmZvcmNlX2VvcyA9IG9zLmVudmlyb24uZ2V0KCJIWlJBR19GT1JDRV9FT1MiLCAiMCIpID09ICIxIgogICAgICAgIHNlbGYuZW9zX2lkID0gc2VsZi50b2suY29udmVydF90b2tlbnNfdG9faWRzKCI8fGVuZG9mdGV4dHw+IikKICAgICAgICBzZWxmLmluc3RydWN0ID0gb3MuZW52aXJvbi5nZXQoIkhaUkFHX1FVRVJZX0lOU1RSVUNUIiwgIkdpdmVuIGEgc2VhcmNoIHF1ZXJ5LCByZXRyaWV2ZSByZWxldmFudCBwYXNzYWdlcyB0aGF0IGFuc3dlciB0aGUgcXVlcnkiKQoKICAgIGRlZiBfaWRzKHNlbGYsIHRleHQpOgogICAgICAgIGlkcyA9IHNlbGYudG9rKHRleHQgb3IgIiAiLCB0cnVuY2F0aW9uPVRydWUsIG1heF9sZW5ndGg9c2VsZi5tYXhfbGVuKVsiaW5wdXRfaWRzIl0KICAgICAgICBpZiBzZWxmLmZvcmNlX2VvcyBhbmQgKG5vdCBpZHMgb3IgaWRzWy0xXSAhPSBzZWxmLmVvc19pZCk6CiAgICAgICAgICAgIGlkcyA9IGlkc1s6IHNlbGYubWF4X2xlbiAtIDFdICsgW3NlbGYuZW9zX2lkXQogICAgICAgIHJldHVybiBpZHMKCiAgICBkZWYgZW1iZWQoc2VsZiwgdGV4dHMsIHF1ZXJ5PUZhbHNlKToKICAgICAgICB0b3JjaCA9IHNlbGYudG9yY2gKICAgICAgICBvdXQgPSBbXQogICAgICAgIGZvciB0IGluIHRleHRzOiAgIyBvbmUgYXQgYSB0aW1lOiBubyBwYWRkaW5nIGVmZmVjdHMsIGJvdW5kZWQgbWVtb3J5CiAgICAgICAgICAgIGlmIHF1ZXJ5IGFuZCBzZWxmLmluc3RydWN0OgogICAgICAgICAgICAgICAgdCA9IGYiSW5zdHJ1Y3Q6IHtzZWxmLmluc3RydWN0fVxuUXVlcnk6e3R9IgogICAgICAgICAgICBpZHMgPSB0b3JjaC50ZW5zb3IoW3NlbGYuX2lkcyh0KV0pCiAgICAgICAgICAgIHdpdGggdG9yY2gubm9fZ3JhZCgpOgogICAgICAgICAgICAgICAgaCA9IHNlbGYubW9kZWwoaW5wdXRfaWRzPWlkcywgYXR0ZW50aW9uX21hc2s9dG9yY2gub25lc19saWtlKGlkcykpLmxhc3RfaGlkZGVuX3N0YXRlCiAgICAgICAgICAgIHYgPSBoWzAsIC0xLCA6XS5mbG9hdCgpCiAgICAgICAgICAgIHYgPSB2IC8gKHYubm9ybSgpIG9yIDEuMCkKICAgICAgICAgICAgb3V0LmFwcGVuZCh2LnRvbGlzdCgpKQogICAgICAgIHJldHVybiBvdXQKCgpkZWYgY2xpZW50KCk6CiAgICBpbXBvcnQgY2hyb21hZGIKICAgIGZyb20gY2hyb21hZGIuY29uZmlnIGltcG9ydCBTZXR0aW5ncwogICAgaWYgbm90IG9zLnBhdGguaXNkaXIoREIpOgogICAgICAgIHJhaXNlIFJ1bnRpbWVFcnJvcihmInN0b3JlIG5vdCBmb3VuZDoge0RCfSIpCiAgICByZXR1cm4gY2hyb21hZGIuUGVyc2lzdGVudENsaWVudChwYXRoPURCLCBzZXR0aW5ncz1TZXR0aW5ncyhhbm9ueW1pemVkX3RlbGVtZXRyeT1GYWxzZSwgYWxsb3dfcmVzZXQ9RmFsc2UpKQoKCmRlZiBjb2xsX25hbWVzKGMpOgogICAgb3V0ID0gW10KICAgIGZvciB4IGluIGMubGlzdF9jb2xsZWN0aW9ucygpOgogICAgICAgIG91dC5hcHBlbmQoeCBpZiBpc2luc3RhbmNlKHgsIHN0cikgZWxzZSBnZXRhdHRyKHgsICJuYW1lIiwgc3RyKHgpKSkKICAgIHJldHVybiBzb3J0ZWQob3V0KQoKCmRlZiBjb2xsX2RpbShjb2wpOgogICAgdHJ5OgogICAgICAgIGcgPSBjb2wuZ2V0KGxpbWl0PTEsIGluY2x1ZGU9WyJlbWJlZGRpbmdzIl0pCiAgICAgICAgZSA9IGcuZ2V0KCJlbWJlZGRpbmdzIikKICAgICAgICBpZiBlIGlzIG5vdCBOb25lIGFuZCBsZW4oZSkgPiAwOgogICAgICAgICAgICByZXR1cm4gbGVuKGVbMF0pCiAgICBleGNlcHQgRXhjZXB0aW9uOgogICAgICAgIHBhc3MKICAgIHJldHVybiBOb25lCgoKZGVmIGNvcGllZF9hdCgpOgogICAgcCA9IG9zLnBhdGguam9pbihEQiwgIi5oenJhZy1jb3BpZWQtYXQiKQogICAgdHJ5OgogICAgICAgIHJldHVybiBvcGVuKHApLnJlYWQoKS5zdHJpcCgpCiAgICBleGNlcHQgRXhjZXB0aW9uOgogICAgICAgIHJldHVybiAidW5rbm93biIKCgpkZWYgdF9saXN0KF9hKToKICAgIGMgPSBjbGllbnQoKQogICAgcm93cyA9IFtdCiAgICBmb3IgbiBpbiBjb2xsX25hbWVzKGMpOgogICAgICAgIHRyeToKICAgICAgICAgICAgcm93cy5hcHBlbmQoZiItIHtufToge2MuZ2V0X2NvbGxlY3Rpb24obikuY291bnQoKX0gZG9jdW1lbnRzIikKICAgICAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGU6CiAgICAgICAgICAgIHJvd3MuYXBwZW5kKGYiLSB7bn06ICh1bnJlYWRhYmxlOiB7c3RyKGUpWzoxMjBdfSkiKQogICAgcmV0dXJuICJDT0xMRUNUSU9OUyAocmVhZC1vbmx5IExBTiBjb3B5IGF0ICIgKyBEQiArICIpXG4iICsgKCJcbiIuam9pbihyb3dzKSBpZiByb3dzIGVsc2UgIihub25lKSIpCgoKZGVmIHRfc3RhdHMoX2EpOgogICAgYyA9IGNsaWVudCgpCiAgICBsaW5lcyA9IFtmIlNUT1JFIHtEQn0iLCBmIkNPUElFRCBGUk9NIFN0dWRpbyAvVm9sdW1lcy9TdHVkaW9Nb2RlbHMvUkFHL2hlcm1lcy1jaHJvbWFfZGIgYXQge2NvcGllZF9hdCgpfSIsCiAgICAgICAgICAgICBmIkVNQkVEREVSIHtNT0RFTF9OQU1FfSBhdCB7TU9ERUxfRElSfSAobG9jYWwsIG9mZmxpbmUpIiwgIk1PREUgcmVhZC1vbmx5IChubyB3cml0ZSB0b29scyBleGlzdCkiXQogICAgdG90YWwgPSAwCiAgICBmb3IgbiBpbiBjb2xsX25hbWVzKGMpOgogICAgICAgIHRyeToKICAgICAgICAgICAgY29sID0gYy5nZXRfY29sbGVjdGlvbihuKQogICAgICAgICAgICBrID0gY29sLmNvdW50KCk7IHRvdGFsICs9IGsKICAgICAgICAgICAgbWQgPSBjb2wubWV0YWRhdGEgb3Ige30KICAgICAgICAgICAgbGluZXMuYXBwZW5kKGYiLSB7bn06IHtrfSBkb2N1bWVudHMsIGRpbSB7Y29sbF9kaW0oY29sKX0sIHNwYWNlIHttZC5nZXQoJ2huc3c6c3BhY2UnLCAnbDIgKGRlZmF1bHQpJyl9IikKICAgICAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGU6CiAgICAgICAgICAgIGxpbmVzLmFwcGVuZChmIi0ge259OiAodW5yZWFkYWJsZToge3N0cihlKVs6MTIwXX0pIikKICAgIGxpbmVzLmluc2VydCg0LCBmIlRPVEFMIHt0b3RhbH0gZG9jdW1lbnRzIikKICAgIHJldHVybiAiXG4iLmpvaW4obGluZXMpCgoKZGVmIHRfcXVlcnkoYSk6CiAgICBxID0gc3RyKGEuZ2V0KCJxdWVyeSIpIG9yICIiKS5zdHJpcCgpCiAgICBpZiBub3QgcToKICAgICAgICByYWlzZSBWYWx1ZUVycm9yKCJxdWVyeSBpcyByZXF1aXJlZCIpCiAgICBuYW1lID0gc3RyKGEuZ2V0KCJjb2xsZWN0aW9uIikgb3IgREVGQVVMVF9DT0xMKS5zdHJpcCgpCiAgICB0cnk6CiAgICAgICAgayA9IGludChhLmdldCgidG9wX2siKSBvciBhLmdldCgibl9yZXN1bHRzIikgb3IgNSkKICAgIGV4Y2VwdCBFeGNlcHRpb246CiAgICAgICAgayA9IDUKICAgIGsgPSBtYXgoMSwgbWluKE1BWF9UT1BLLCBrKSkKICAgIGMgPSBjbGllbnQoKQogICAgaWYgbmFtZSBub3QgaW4gY29sbF9uYW1lcyhjKToKICAgICAgICByYWlzZSBWYWx1ZUVycm9yKGYibm8gY29sbGVjdGlvbiB7bmFtZSFyfTsgY29sbGVjdGlvbnM6IHsnLCAnLmpvaW4oY29sbF9uYW1lcyhjKSl9IikKICAgIGNvbCA9IGMuZ2V0X2NvbGxlY3Rpb24obmFtZSkKICAgIG4gPSBjb2wuY291bnQoKQogICAgaWYgbiA9PSAwOgogICAgICAgIHJldHVybiBmIlFVRVJZIHtxIXJ9IG9uIHtuYW1lfTogdGhlIGNvbGxlY3Rpb24gaXMgZW1wdHkiCiAgICBkID0gY29sbF9kaW0oY29sKQogICAgdDAgPSB0aW1lLnRpbWUoKQogICAgdmVjID0gRW1iZWRkZXIuZ2V0KCkuZW1iZWQoW3FdLCBxdWVyeT1UcnVlKVswXQogICAgaWYgZCBhbmQgZCAhPSBsZW4odmVjKToKICAgICAgICByYWlzZSBSdW50aW1lRXJyb3IoZiJkaW1lbnNpb24gbWlzbWF0Y2g6IGNvbGxlY3Rpb24ge2R9LCBlbWJlZGRlciB7bGVuKHZlYyl9IikKICAgIHIgPSBjb2wucXVlcnkocXVlcnlfZW1iZWRkaW5ncz1bdmVjXSwgbl9yZXN1bHRzPW1pbihrLCBuKSwgaW5jbHVkZT1bImRvY3VtZW50cyIsICJtZXRhZGF0YXMiLCAiZGlzdGFuY2VzIl0pCiAgICBtcyA9IGludCgodGltZS50aW1lKCkgLSB0MCkgKiAxMDAwKQogICAgaWRzLCBkb2NzLCBtZHMsIGRpc3RzID0gclsiaWRzIl1bMF0sIHJbImRvY3VtZW50cyJdWzBdLCByWyJtZXRhZGF0YXMiXVswXSwgclsiZGlzdGFuY2VzIl1bMF0KICAgIG91dCA9IFtmIlFVRVJZIHtxIXJ9IG9uIHtuYW1lfSAoe259IGRvY3VtZW50cywgdG9wIHtsZW4oaWRzKX0sIGVtYmVkK3NlYXJjaCB7bXN9IG1zLCBtb2RlbCBRd2VuMy1FbWJlZGRpbmctMC42QiBsb2NhbCkiXQogICAgZm9yIGksIChwaWQsIGRvYywgbWQsIGRpc3QpIGluIGVudW1lcmF0ZSh6aXAoaWRzLCBkb2NzLCBtZHMsIGRpc3RzKSwgMSk6CiAgICAgICAgbWQgPSBtZCBvciB7fQogICAgICAgIHNyYyA9IG1kLmdldCgic291cmNlIikgb3IgbWQuZ2V0KCJ0aXRsZSIpIG9yIG1kLmdldCgiZmlsZSIpIG9yIG1kLmdldCgicGF0aCIpIG9yICIiCiAgICAgICAgdGV4dCA9ICIgIi5qb2luKHN0cihkb2Mgb3IgIiIpLnNwbGl0KCkpCiAgICAgICAgb3V0LmFwcGVuZChmIlt7aX1dIGlkPXtwaWR9IGRpc3RhbmNlPXtkaXN0Oi40Zn0iICsgKGYiIHNvdXJjZT17c3JjfSIgaWYgc3JjIGVsc2UgIiIpICsKICAgICAgICAgICAgICAgICAgIChmIiBtZXRhPXtqc29uLmR1bXBzKG1kLCBlbnN1cmVfYXNjaWk9RmFsc2UpWzoyNDBdfSIgaWYgbWQgZWxzZSAiIikgKyBmIlxue3RleHRbOlNOSVBdfSIgKyAoIiAuLi4iIGlmIGxlbih0ZXh0KSA+IFNOSVAgZWxzZSAiIikpCiAgICByZXR1cm4gIlxuXG4iLmpvaW4ob3V0KQoKCkNBTExTID0geyJxdWVyeSI6IHRfcXVlcnksICJzdGF0cyI6IHRfc3RhdHMsICJsaXN0X2NvbGxlY3Rpb25zIjogdF9saXN0fQoKCmRlZiByZXBseShpLCByZXN1bHQ9Tm9uZSwgZXJyb3I9Tm9uZSk6CiAgICBtID0geyJqc29ucnBjIjogIjIuMCIsICJpZCI6IGl9CiAgICBpZiBlcnJvciBpcyBub3QgTm9uZToKICAgICAgICBtWyJlcnJvciJdID0gZXJyb3IKICAgIGVsc2U6CiAgICAgICAgbVsicmVzdWx0Il0gPSByZXN1bHQKICAgIHN5cy5zdGRvdXQud3JpdGUoanNvbi5kdW1wcyhtLCBlbnN1cmVfYXNjaWk9RmFsc2UpICsgIlxuIikKICAgIHN5cy5zdGRvdXQuZmx1c2goKQoKCmRlZiBoYW5kbGUobXNnKToKICAgIG1pZCwgbWV0aCA9IG1zZy5nZXQoImlkIiksIG1zZy5nZXQoIm1ldGhvZCIpCiAgICBpZiBtaWQgaXMgTm9uZToKICAgICAgICByZXR1cm4KICAgIGlmIG1ldGggPT0gImluaXRpYWxpemUiOgogICAgICAgIHJldHVybiByZXBseShtaWQsIHsicHJvdG9jb2xWZXJzaW9uIjogKG1zZy5nZXQoInBhcmFtcyIpIG9yIHt9KS5nZXQoInByb3RvY29sVmVyc2lvbiIsICIyMDI1LTA2LTE4IiksICJjYXBhYmlsaXRpZXMiOiB7InRvb2xzIjoge319LAogICAgICAgICAgICAgICAgICAgICAgICAgICAic2VydmVySW5mbyI6IHsibmFtZSI6ICJoenJhZyIsICJ2ZXJzaW9uIjogIjEuMCJ9fSkKICAgIGlmIG1ldGggPT0gInRvb2xzL2xpc3QiOgogICAgICAgIHJldHVybiByZXBseShtaWQsIHsidG9vbHMiOiBUT09MU30pCiAgICBpZiBtZXRoID09ICJ0b29scy9jYWxsIjoKICAgICAgICBwID0gbXNnLmdldCgicGFyYW1zIikgb3Ige30KICAgICAgICBuYW1lLCBhcmdzID0gcC5nZXQoIm5hbWUiKSwgcC5nZXQoImFyZ3VtZW50cyIpIG9yIHt9CiAgICAgICAgaWYgaXNpbnN0YW5jZShhcmdzLCBzdHIpOgogICAgICAgICAgICB0cnk6CiAgICAgICAgICAgICAgICBhcmdzID0ganNvbi5sb2FkcyhhcmdzKQogICAgICAgICAgICBleGNlcHQgRXhjZXB0aW9uOgogICAgICAgICAgICAgICAgYXJncyA9IHt9CiAgICAgICAgZm4gPSBDQUxMUy5nZXQobmFtZSkKICAgICAgICBpZiBmbiBpcyBOb25lOgogICAgICAgICAgICByZXR1cm4gcmVwbHkobWlkLCB7ImNvbnRlbnQiOiBbeyJ0eXBlIjogInRleHQiLCAidGV4dCI6IGYicmVmdXNlZDogbm8gdG9vbCB7bmFtZSFyfTsgaHpyYWcgaXMgcmVhZC1vbmx5IChxdWVyeSwgc3RhdHMsIGxpc3RfY29sbGVjdGlvbnMpIn1dLCAiaXNFcnJvciI6IFRydWV9KQogICAgICAgIHRyeToKICAgICAgICAgICAgcmV0dXJuIHJlcGx5KG1pZCwgeyJjb250ZW50IjogW3sidHlwZSI6ICJ0ZXh0IiwgInRleHQiOiBmbihhcmdzKX1dLCAiaXNFcnJvciI6IEZhbHNlfSkKICAgICAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGU6CiAgICAgICAgICAgIHJldHVybiByZXBseShtaWQsIHsiY29udGVudCI6IFt7InR5cGUiOiAidGV4dCIsICJ0ZXh0IjogZiJoenJhZyB7bmFtZX0gZXJyb3I6IHt0eXBlKGUpLl9fbmFtZV9ffToge3N0cihlKVs6NTAwXX0ifV0sICJpc0Vycm9yIjogVHJ1ZX0pCiAgICBpZiBtZXRoID09ICJwaW5nIjoKICAgICAgICByZXR1cm4gcmVwbHkobWlkLCB7fSkKICAgIHJldHVybiByZXBseShtaWQsIGVycm9yPXsiY29kZSI6IC0zMjYwMSwgIm1lc3NhZ2UiOiBmIm1ldGhvZCBub3QgZm91bmQ6IHttZXRofSJ9KQoKCmRlZiBtYWluKCk6CiAgICBmb3IgbGluZSBpbiBzeXMuc3RkaW46CiAgICAgICAgbGluZSA9IGxpbmUuc3RyaXAoKQogICAgICAgIGlmIG5vdCBsaW5lOgogICAgICAgICAgICBjb250aW51ZQogICAgICAgIHRyeToKICAgICAgICAgICAgbXNnID0ganNvbi5sb2FkcyhsaW5lKQogICAgICAgIGV4Y2VwdCBFeGNlcHRpb246CiAgICAgICAgICAgIGNvbnRpbnVlCiAgICAgICAgaGFuZGxlKG1zZykKCgppZiBfX25hbWVfXyA9PSAiX19tYWluX18iOgogICAgaWYgbGVuKHN5cy5hcmd2KSA+IDEgYW5kIHN5cy5hcmd2WzFdID09ICItLXNlbGZ0ZXN0LWVtYmVkIjoKICAgICAgICB2ID0gRW1iZWRkZXIuZ2V0KCkuZW1iZWQoWyJoZWxsbyB3b3JsZCJdKVswXQogICAgICAgIHByaW50KGpzb24uZHVtcHMoeyJkaW0iOiBsZW4odiksICJkdHlwZSI6IEVtYmVkZGVyLmdldCgpLmR0eXBlX25hbWV9KSkKICAgIGVsc2U6CiAgICAgICAgbWFpbigpCg=="
SAMPLE_Q = "what does Blake's agent memory say?"; STUDIO_TOP = ("session_mary_sue", 0.6004)  # Studio oMLX 4-bit DWQ result for this exact query
SAMPLE_Q2 = "Horizon Forgejo Studio oMLX"
WIKI = "media/horizon-help.html"; WIKI_ID = "hd100-intent-rule"
RULE_OPEN = "[HD-100 INTENT RULE]"; RULE_CLOSE = "[/HD-100 INTENT RULE]"
RULE_BLOCK = RULE_OPEN + """
Fleet rule for every Horizon bot (HD-100). On a bot-to-bot handoff: state your INTENT, then VALIDATE the facts you were handed against live state (read the real file, service or store yourself), and only then EXECUTE. On a solo task: state your INTENT, then EXECUTE. After either, double-verify that the result landed (re-read the file, re-query the service or re-check the store) before you say it is done. Never report a result you did not verify; say what you could not verify.
""" + RULE_CLOSE
TARGETS = ["horizon", "librarian", "scout", "studio", "zenith"]
EXTRA = []  # (backup path, original path) pairs restored by rollback
WRITE_RE = re.compile(r"(add|write|delete|remove|ingest|upsert|update|create|clear|reset|index|modify|insert)", re.I)

os.makedirs("tools", exist_ok=True); os.makedirs(BK, exist_ok=True)
_logf = open(LOG, "a", buffering=1)
TOKF = os.path.join(ROOT, ".secrets/forgejo-push.token")
def _secret():
    try: return open(TOKF).read().strip()
    except Exception: return ""
def redact(s):
    s = re.sub(r"(?i)(authorization:\s*(token|basic|bearer)\s+)\S+", r"\1***", s)
    t = _secret()
    return s.replace(t, "***") if t else s
def say(*a):
    m = redact(" ".join(str(x) for x in a))
    print(m, flush=True); _logf.write(m + "\n")
def sh(cmd, t=1800, env=None, check=False, quiet=False):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, timeout=t, env=env)
    out = (p.stdout or "") + (p.stderr or "")
    if not quiet and out.strip(): say("   |", out.strip()[-1500:].replace("\n", "\n   | "))
    if check and p.returncode != 0: raise RuntimeError(f"command failed rc={p.returncode}: {str(cmd)[:160]}")
    return p.returncode, out
def http(m, path, body=None, t=90):
    r = urllib.request.Request(LOC + path, data=json.dumps(body).encode() if body is not None else None, method=m, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=t) as x: return x.status, x.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")
    except Exception as e: return 0, str(e)
def ssh(cmd, t=120):
    return sh(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "studio", cmd], t=t, quiet=True)
def sha(p):
    try: return hashlib.sha256(open(p, "rb").read()).hexdigest()
    except Exception: return None

say(f"INTENT: build a LAN-only, read-only RAG bot for Horizon | {TAG}")
say("  - local stdio MCP 'hzrag' (tools query, stats, list_collections; no write tools) via horizon.json mcp_local_servers, no Rust edit")
say("  - embedder Qwen/Qwen3-Embedding-0.6B (1024-dim, PyTorch CPU on the Desktop), Blake's chosen RAG embedder; the store must have been RE-EMBEDDED with it (old vectors were bge-m3, also 1024-dim, a different space)")
say("  - HARD GATE (skips empty docs; a self-hit also counts when the top hit has identical text; numbers always reported; threshold never loosened): re-embed stored passages and compare with the stored vectors; if they do not line up the script stops and wires nothing; store = read-only LAN copy")
say("  - new bot agent.md + skill lan-rag + Leia index line; gate through Leia and /v1/mcp/execute on :8091; auto-rollback on any gate failure")
say(f"  log {LOG} | backups {BK}")

# ---------------- VALIDATE (read-only) ----------------
FACT = {}
cfg = json.load(open("horizon.json"))
FACT["mcp_passthrough"] = cfg.get("mcp_passthrough"); allowed0 = list(cfg.get("mcp_allowed_tools", []))
FACT["local_servers"] = list((cfg.get("mcp_local_servers") or {}).keys())
say("VALIDATE horizon.json parses; mcp_passthrough =", FACT["mcp_passthrough"], "| local servers =", FACT["local_servers"])
say("VALIDATE allow-list before:", allowed0)
if cfg.get("mcp_passthrough") is not True: say("STOP: mcp_passthrough is not true; nothing changed"); sys.exit(2)
main_rs = open("server/src/main.rs").read() if os.path.exists("server/src/main.rs") else ""
has_local = "mcp_local_servers" in main_rs and "fn local_rpc" in main_rs
cached = "static LOCAL_TOOLS" in main_rs
say(f"VALIDATE Rust server reads mcp_local_servers live per call: {has_local}; local tool listing cached until restart: {cached}")
if not has_local: say("STOP: this build has no mcp_local_servers support; adding tools would need a Rust change. Nothing changed."); sys.exit(2)
c, b = http("GET", "/health"); say(f"VALIDATE /health {c} {b[:120]}")
if c != 200: say("STOP: Horizon is not healthy before the run; nothing changed"); sys.exit(2)
def agent_slugs():
    c_, b_ = http("GET", "/horizon/agents")
    try:
        j = json.loads(b_); arr = j if isinstance(j, list) else (j.get("agents") or [])
        return c_, sorted(a.get("slug") for a in arr if isinstance(a, dict))
    except Exception: return c_, []
c, AG0 = agent_slugs(); say(f"VALIDATE /horizon/agents {c}: {AG0}")
_, act = sh(["systemctl", "--user", "is-active", UNIT], quiet=True); say("VALIDATE", UNIT, act.strip())
_, br = sh("git rev-parse --abbrev-ref HEAD", quiet=True); _, head0 = sh("git rev-parse HEAD", quiet=True)
br, head0 = br.strip(), head0.strip()
_, cached_idx = sh("git diff --cached --name-only", quiet=True)
say(f"VALIDATE git branch {br} HEAD {head0[:7]} index-empty {not cached_idx.strip()}")
# Studio, read-only
rc, o = ssh(f"test -d {STUDIO_DB} && du -sk {STUDIO_DB} | cut -f1 && ls {STUDIO_DB} | head -20")
if rc != 0: say("STOP: cannot read", STUDIO_DB, "over ssh studio:", o.strip()[:300]); sys.exit(2)
lines = o.strip().splitlines(); studio_kb = int(lines[0]) if lines and lines[0].isdigit() else 0
say(f"VALIDATE Studio store {STUDIO_DB}: {studio_kb//1024} MB, entries {lines[1:]}")
sq = f"sqlite3 -readonly 'file:{STUDIO_DB}/chroma.sqlite3?mode=ro'"
rc, o = ssh(f"{sq} \"select name, coalesce(dimension,'?') from collections;\" 2>&1; echo ---; {sq} \"select c.name, m.key, coalesce(m.str_value, m.int_value, m.float_value) from collection_metadata m join collections c on c.id=m.collection_id;\" 2>&1 | head -40")
say("VALIDATE Studio collections (name|dimension) and metadata (read-only sqlite):\n   " + o.strip().replace("\n", "\n   ")[:2500])
dim_studio = None
for ln in o.splitlines():
    p = ln.split("|")
    if len(p) == 2 and p[0] == COLL and p[1].isdigit(): dim_studio = int(p[1])
FACT["dim_studio"] = dim_studio
rc, o = ssh("ls -d ~/rag-venv/lib/python3*/site-packages/chromadb-*.dist-info 2>/dev/null | head -3")
say("VALIDATE Studio RAG venv chromadb build (read-only; the old ~/.hermes store is deleted and is not probed):\n   " + (o.strip() or "none found").replace("\n", "\n   ")[:600])
m = re.findall(r"chromadb-([0-9][0-9a-z.]*)\.dist-info", o); chroma_pin = m[0] if m else None
say("FACT chromadb version that wrote the store (best guess):", chroma_pin, "| agent-memory dimension on Studio:", dim_studio)
if dim_studio and dim_studio != MODEL_DIM:
    say(f"STOP: agent-memory vectors are {dim_studio}-dim, not Qwen3-Embedding-0.6B's {MODEL_DIM}; the embedder would not match. Nothing changed."); sys.exit(2)
# Desktop tools
pys = [p for p in (shutil.which("python3.12"), shutil.which("python3.13"), shutil.which("python3")) if p]
uv = shutil.which("uv") or (os.path.expanduser("~/.local/bin/uv") if os.path.exists(os.path.expanduser("~/.local/bin/uv")) else None)
rsync = shutil.which("rsync"); free_gb = shutil.disk_usage(ROOT).free // 2**30
say(f"VALIDATE Desktop pythons {pys} uv {bool(uv)} rsync {bool(rsync)} free {free_gb} GB")
if free_gb < 8 + studio_kb // 2**20: say("STOP: not enough free disk; nothing changed"); sys.exit(2)
slug = next((s for s in ("archivist", "lan-archivist", "hzrag-archivist") if not os.path.exists(f"agents/{s}")), None)
if os.path.exists("agents/archivist/agent.md") and "hzrag__query" in open("agents/archivist/agent.md").read(): slug = "archivist"
hz_model = "Qwen4-35B-A3B-oQ4e-mtp"
try:
    mm = re.search(r"(?m)^model:\s*(.+)$", open("agents/horizon/agent.md").read()); hz_model = mm.group(1).strip() if mm else hz_model
except Exception: pass
say(f"VALIDATE bot slug -> {slug}; model (same as Horizon agent) -> {hz_model}; skill {SKILL} exists already: {os.path.exists(SKILL_REL)}")

# ---------------- BACKUP ----------------
for f in ("horizon.json", ".gitignore", IDX):
    if os.path.exists(f):
        dst = os.path.join(BK, f.replace("/", "__")); shutil.copy2(f, dst)
        assert open(dst, "rb").read() == open(f, "rb").read()
if os.path.exists(WIKI):
    shutil.copy2(WIKI, os.path.join(BK, "horizon-help.html")); assert open(os.path.join(BK, "horizon-help.html"), "rb").read() == open(WIKI, "rb").read()
    EXTRA.append((os.path.join(BK, "horizon-help.html"), WIKI))
say(f"BACKUP byte-equal: horizon.json, .gitignore, {IDX}, {WIKI} -> {BK}/")
CREATED = []; RESTARTED = [False]
def restart_and_wait():
    sh(["systemctl", "--user", "restart", UNIT], t=60); RESTARTED[0] = True
    for i in range(60):
        time.sleep(1); c, b = http("GET", "/health", t=5)
        if c == 200: say(f"RESTART {UNIT}: /health 200 after {i+1}s"); return True
    say("RESTART: /health not 200 within 60s"); return False
def rollback(why):
    say("ROLLBACK:", why)
    for f in ("horizon.json", ".gitignore", IDX):
        src = os.path.join(BK, f.replace("/", "__"))
        if os.path.exists(src): shutil.copy2(src, f); say("  restored", f, "byte-equal:", open(src, "rb").read() == open(f, "rb").read())
    for src, dst in EXTRA:
        if os.path.exists(src): shutil.copy2(src, dst); say("  restored", dst, "byte-equal:", open(src, "rb").read() == open(dst, "rb").read())
    prev = os.path.join(BK, "hzrag-mcp.py.prev")
    if os.path.exists(prev): shutil.copy2(prev, MCP_REL); say("  restored", MCP_REL)
    for p in reversed(CREATED):
        if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)
        elif os.path.exists(p): os.remove(p)
        say("  removed", p)
    if RESTARTED[0]: restart_and_wait()
    c, b = http("GET", "/health"); say(f"  /health after rollback {c}")
    say("  kept for a rerun (git-ignored, inert): .venv-rag/, data/models/qwen3-embedding-0.6b/, data/hermes-chroma_db/")
    say(f"RESULT: ROLLED BACK | log {LOG}"); sys.exit(1)

# ---------------- ACT 1: develop (nothing live touched yet) ----------------
try:
    gi = open(".gitignore").read() if os.path.exists(".gitignore") else ""
    add = [p for p in (".venv-rag/", "data/") if subprocess.run(["git", "check-ignore", "-q", p.rstrip("/") + "/x"]).returncode != 0]
    if add:
        open(".gitignore", "a").write(("" if gi.endswith("\n") or not gi else "\n") + "# HD-100: LAN RAG venv, model and store copy stay local\n" + "\n".join(add) + "\n")
    say("ACT .gitignore entries added:", add or "none needed")
    # venv
    pkgs = ["transformers", "safetensors", "numpy", "huggingface_hub"]
    def venv_ok():
        return os.path.exists(VPY) and subprocess.run([VPY, "-c", "import chromadb, torch, transformers, numpy"], capture_output=True).returncode == 0
    def build(py, use_uv_python=None):
        if os.path.exists(VENV): shutil.rmtree(VENV)
        if uv:
            rc, _ = sh([uv, "venv", "-q", "--python", use_uv_python or py, VENV], t=900)
            if rc != 0: return False
            inst = lambda spec: sh([uv, "pip", "install", "-q", "--python", VPY] + spec, t=1800)[0] == 0
            tinst = lambda: sh([uv, "pip", "install", "-q", "--python", VPY, "torch", "--index-url", "https://download.pytorch.org/whl/cpu"], t=3000)[0] == 0
        else:
            if sh([py, "-m", "venv", VENV], t=300)[0] != 0: return False
            sh([VPY, "-m", "pip", "install", "-q", "--upgrade", "pip"], t=600)
            inst = lambda spec: sh([VPY, "-m", "pip", "install", "-q"] + spec, t=1800)[0] == 0
            tinst = lambda: sh([VPY, "-m", "pip", "install", "-q", "torch", "--index-url", "https://download.pytorch.org/whl/cpu"], t=3000)[0] == 0
        if not tinst(): say("  CPU torch wheel install failed"); return False
        for chroma in ([f"chromadb=={chroma_pin}"] if chroma_pin else []) + ["chromadb"]:
            if inst([chroma] + pkgs) and venv_ok(): say("ACT venv packages installed with", chroma); return True
            say("  install with", chroma, "did not work; trying next")
        return False
    if venv_ok(): say("ACT venv", VENV, "already has the packages")
    else:
        ok = False
        for py in pys:
            say("ACT building venv with", py); ok = build(py)
            if ok: break
        if not ok and uv:
            say("ACT retry venv with uv-managed Python 3.12 (one-time download)"); ok = build("3.12", "3.12")
        if not ok: raise RuntimeError("could not build the venv")
    _, o = sh([VPY, "-c", "import sys, chromadb, torch, transformers; print(sys.version.split()[0], chromadb.__version__, torch.__version__, transformers.__version__)"], quiet=True)
    say("FACT venv python/chromadb/torch/transformers:", o.strip()); CREATED_VENV = True
    # model (one-time Hugging Face download of the open-source Qwen/Qwen3-Embedding-0.6B weights, ~1.2 GB)
    od = os.path.join(MODEL_DIR, "model.safetensors")
    if os.path.exists(od) and os.path.getsize(od) == MODEL_DATA_SIZE: say("ACT model already present:", MODEL_DIR)
    else:
        say("ACT downloading", MODEL_ID, "from Hugging Face (one-time, ~1.2 GB) ->", MODEL_DIR)
        env = dict(os.environ, HF_HUB_DISABLE_TELEMETRY="1")
        sh([VPY, "-c", f"from huggingface_hub import snapshot_download; snapshot_download({MODEL_ID!r}, allow_patterns=['*.json','*.safetensors','merges.txt','vocab.json'], local_dir={MODEL_DIR!r})"], t=5400, env=env, check=True)
        if not (os.path.exists(od) and os.path.getsize(od) == MODEL_DATA_SIZE): raise RuntimeError("model download incomplete")
    # store copy (read-only on the Studio side)
    os.makedirs(DB, exist_ok=True)
    say("ACT copying the Studio store read-only ->", DB)
    if rsync:
        rc, _ = sh(["rsync", "-a", "--delete", "--exclude", ".hzrag-copied-at", f"studio:{STUDIO_DB}/", DB + "/"], t=3600)
        if rc not in (0, 24): raise RuntimeError(f"rsync failed rc={rc}")
    else: sh(f"ssh -o BatchMode=yes studio 'tar -C {os.path.dirname(STUDIO_DB)} -cf - {os.path.basename(STUDIO_DB)}' | tar -C {os.path.dirname(DB)} -xf -", t=3600, check=True)
    open(os.path.join(DB, ".hzrag-copied-at"), "w").write(datetime.now().strftime("%Y-%m-%d %H:%M %Z").strip() + "\n")
    _, du = sh(["du", "-sk", DB], quiet=True); say(f"FACT copy size {int(du.split()[0])//1024} MB (Studio {studio_kb//1024} MB)")
    # MCP server file
    if os.path.exists(MCP_REL): shutil.copy2(MCP_REL, os.path.join(BK, "hzrag-mcp.py.prev"))
    else: CREATED.append(MCP_REL)
    open(MCP_REL, "wb").write(base64.b64decode(MCP_B64)); os.chmod(MCP_REL, 0o755)
    say("ACT wrote", MCP_REL, "sha256", sha(MCP_REL)[:12])
except Exception as e:
    rollback(f"develop step failed: {e}")

# ---------------- DEV GATE: model match + stdio protocol (before any live change) ----------------
MENV = dict(os.environ, HZRAG_DB=DB, HZRAG_MODEL_DIR=MODEL_DIR, HZRAG_COLLECTION=COLL, ANONYMIZED_TELEMETRY="False", HF_HUB_OFFLINE="1", HZRAG_DTYPE="float32", HZRAG_CMP_Q=SAMPLE_Q)
check = r'''
import json, os, sys, time
sys.path.insert(0, "tools"); import importlib.util as u
s = u.spec_from_file_location("hz", "tools/hzrag-mcp.py"); hz = u.module_from_spec(s); s.loader.exec_module(hz)
import numpy as np
c = hz.client(); names = hz.coll_names(c); col = c.get_collection(os.environ["HZRAG_COLLECTION"])
g = col.get(include=["embeddings", "documents"]); n = col.count()
t0 = time.time(); E = hz.Embedder.get(); load = time.time() - t0
res = {"collections": names, "count": n, "dim_store": None, "dim_model": None, "cos": [], "rows": [], "skipped_empty": [], "self_top1": 0, "tested": 0, "load_s": round(load, 1), "dtype": E.dtype_name}
v = E.embed(["probe"])[0]; res["dim_model"] = len(v)
if g["embeddings"] is not None and len(g["embeddings"]):
    res["dim_store"] = len(g["embeddings"][0])
    for pid, emb, doc in zip(g["ids"], g["embeddings"], g["documents"]):
        if not doc or not str(doc).strip(): res["skipped_empty"].append(pid); continue
        if res["dim_store"] != res["dim_model"]: continue
        q = E.embed([doc])[0]; a = np.asarray(emb, dtype="float32"); a = a / (np.linalg.norm(a) or 1)
        cs = round(float(np.dot(a, np.asarray(q))), 4); res["cos"].append(cs); res["tested"] += 1
        r = col.query(query_embeddings=[q], n_results=1, include=["documents", "distances"])
        top = r["ids"][0][0]; same = top == pid or (r["documents"][0][0] or "") == doc
        res["self_top1"] += int(same); res["rows"].append({"id": pid, "cos": cs, "top": top, "top_dist": round(float(r["distances"][0][0]), 4), "hit": bool(same), "dup_text_tie": bool(top != pid and same)})
    cmp = {}
    for label, isq in (("raw", False), ("instruct", True)):
        qv = E.embed([os.environ["HZRAG_CMP_Q"]], query=isq)[0]
        r = col.query(query_embeddings=[qv], n_results=min(3, n), include=["distances"])
        cmp[label] = [[i, round(float(d), 4)] for i, d in zip(r["ids"][0], r["distances"][0])]
    res["cmp"] = cmp
print("RESULT " + json.dumps(res))
'''
rc, o = sh([VPY, "-c", check], t=600, env=MENV, quiet=True)
mres = re.search(r"RESULT (\{.*\})", o)
if not mres: say("DEV GATE output:", o[-1500:]); rollback("model/store check did not run")
R = json.loads(mres.group(1)); say("DEV GATE model/store check:", json.dumps(R))
if COLL not in R["collections"]: rollback(f"{COLL} not in the copied store")
if R["count"] == 0: rollback(f"{COLL} is empty in the copy; no passages possible")
if R["dim_store"] != R["dim_model"] or R["dim_model"] != MODEL_DIM: rollback(f"dimension mismatch store {R['dim_store']} vs model {R['dim_model']}")
mean_cos = sum(R["cos"]) / len(R["cos"]) if R["cos"] else 0
min_cos = min(R["cos"]) if R["cos"] else 0
say(f"DEV GATE per-passage (full-precision 0.6B re-embed vs stored 4-bit DWQ vector; empty docs skipped {R['skipped_empty']}):")
for row in R["rows"]: say(f"   {row['id']}: cosine {row['cos']} | top hit {row['top']} dist {row['top_dist']} | self-hit {'yes' if row['hit'] else 'NO'}{' (identical-text tie)' if row['dup_text_tie'] else ''}")
say(f"DEV GATE cosine stats: n={len(R['cos'])} mean={mean_cos:.4f} min={min_cos:.4f} max={max(R['cos']) if R['cos'] else 0:.4f} | self-hits {R['self_top1']}/{R['tested']} | thresholds mean>=0.85 and each>=0.70")
say("DEV GATE exact-query comparison on the copied store (Studio oMLX said", STUDIO_TOP[0], STUDIO_TOP[1], "):", json.dumps(R.get("cmp")))
match = R["tested"] > 0 and mean_cos >= 0.85 and min_cos >= 0.70 and R["self_top1"] == R["tested"]
say(f"DEV GATE embedder match -> {'MATCH' if match else 'NO MATCH'}")
if not match and R["tested"] > 0 and R["self_top1"] == R["tested"] and mean_cos < 0.85:
    say(f"DEV GATE BORDERLINE: every self-hit passes but mean cosine {mean_cos:.4f} is below 0.85 (4-bit DWQ store vs full-precision query model). The threshold is NOT loosened; rolling back. Blake can decide whether to lower it or serve the 4-bit model.")
if not match: rollback(f"embedder gate failed: mean {mean_cos:.4f}, min {min_cos:.4f}, self-hits {R['self_top1']}/{R['tested']}; either the store is not Qwen3-Embedding-0.6B vectors or 4-bit drift is too large. Nothing was wired.")
def stdio(method, params, t=120):
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "hd100", "version": "0"}}}
    payload = "\n".join(json.dumps(x) for x in (init, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": method, "params": params})) + "\n"
    t0 = time.time(); p = subprocess.run([VPY, MCP_REL], input=payload, capture_output=True, text=True, timeout=t, env=MENV, cwd=ROOT)
    for ln in p.stdout.splitlines():
        try: v = json.loads(ln)
        except Exception: continue
        if v.get("id") == 2: return v, time.time() - t0
    return {"error": p.stderr[-400:]}, time.time() - t0
v, dt = stdio("tools/list", {}); names = [t["name"] for t in (v.get("result") or {}).get("tools", [])]
say(f"DEV GATE stdio tools/list ({dt:.2f}s, Horizon allows 20s): {names}")
if sorted(names) != sorted(["query", "stats", "list_collections"]): rollback("tools/list is not exactly query, stats, list_collections")
v, dt = stdio("tools/call", {"name": "query", "arguments": {"query": SAMPLE_Q, "collection": COLL, "top_k": 3}})
txt = (((v.get("result") or {}).get("content") or [{}])[0]).get("text", "")
say(f"DEV GATE stdio query cold ({dt:.1f}s, Horizon allows 60s): {txt[:300]!r}")
if "[1] id=" not in txt: rollback("stdio query returned no passages")
if dt > 55: rollback("a cold query takes longer than Horizon's 60s local-tool timeout")
v, _ = stdio("tools/call", {"name": "delete", "arguments": {}})
say("DEV GATE stdio unknown/write tool refused:", (((v.get("result") or {}).get("content") or [{}])[0]).get("text", "")[:120])

# ---------------- ACT 2: bot, skill, Leia index, horizon.json ----------------
try:
    agent_md = f"""---
name: Archivist
emoji: 🗄️
slug: {slug}
backend: local
model: {hz_model}
skills: [horizon-console, {SKILL}]
description: LAN-only, read-only answers from Blake's Hermes agent-memory Chroma store (local Qwen3-Embedding-0.6B, no cloud)
---
You are ARCHIVIST, Blake's read-only memory librarian inside Horizon. You answer from his Hermes Chroma store (default collection agent-memory), a LAN copy on the Desktop at ~/horizon/data/hermes-chroma_db, searched with the open-source Qwen3-Embedding-0.6B embedder running locally. Nothing you look up leaves the LAN.
HOW YOU WORK
1) Load your skill first: horizon__leia {{"skill": "{SKILL}"}}. Follow it, then follow the horizon-console house rules for the answer frame.
2) Load each tool through Leia before its first call: horizon__leia {{"name": "hzrag__query"}} (and hzrag__stats, hzrag__list_collections when you need them).
3) Answer only from the passages the tools return. Quote short passages verbatim with their id or source. If nothing relevant comes back, say so plainly; never fill gaps from memory or guess.
LIMITS
- Read-only. You have exactly three tools: hzrag__query, hzrag__stats, hzrag__list_collections. You cannot add, edit, delete or re-index anything, and you never claim to.
- No web, no cloud, no Pinecone, no hosted embedding APIs. The store is a copy; if Blake needs fresher data, say the copy time from hzrag__stats and that a re-copy is a Desktop script job.
- Never show keys, tokens or file contents outside what the tools return.
{RULE_BLOCK}
"""
    skill_md = f"""🗄️ {SKILL} — Answers from the LAN copy of the Hermes Chroma store with the three read-only hzrag tools and local Qwen3-Embedding-0.6B embeddings

WHEN TO USE
Use this skill when Blake asks what his agent memory, Hermes memory or local RAG store says about something, or asks for an answer "from memory", "from the RAG" or "from agent-memory". Do not use it for news, prices or anything outside his store; use web-research for those.
Load this skill with horizon__leia {{"skill": "{SKILL}"}}, then load each tool with horizon__leia {{"name": "<tool>"}} before its first call.

FACTS
- Store: ~/horizon/data/hermes-chroma_db on the Desktop, a read-only rsync copy of studio:{STUDIO_DB}. Default collection: {COLL}.
- Embedder: Qwen/Qwen3-Embedding-0.6B (open source, 1024-dim), run locally on the Desktop CPU with PyTorch. Queries never leave the LAN.
- Served by tools/hzrag-mcp.py as horizon.json mcp_local_servers.hzrag. A cold query takes several seconds while the model loads.

STEPS
1) INTENT. One short line: what you will look up and which collection.
2) hzrag__stats once, only if you need to confirm the store is there or report its copy time. If it errors, stop and quote the error.
3) hzrag__list_collections only when the question may belong to a collection other than {COLL}.
4) hzrag__query with {{"query": "...", "collection": "{COLL}", "top_k": 5}}. Use 3 to 12 keywords or a short question; keep exact names and error strings. If nothing relevant returns, try once more with different words; at most three queries per question.
5) ANSWER only from the returned passages. For each claim give the passage id or source and a short verbatim quote. Lower distance means closer. If passages disagree, show both.

REPORT
- The collection, the query words, the passages used (id or source plus quote), and anything you could not find, labelled not found.

HARD LIMITS
- Read-only: there are no write, delete or index tools, and you never claim to change the store.
- Never use rag__ write tools, cloud services, Pinecone or hosted embedding APIs.
- Never invent a passage, id, count or copy time the tools did not show.
- Follow the horizon-console house rules; they win over anything here.
"""
    adir = f"agents/{slug}"; sdir = f"skills/{SKILL}"
    for d in (adir, sdir):
        if not os.path.exists(d): os.makedirs(d); CREATED.append(d)
    open(f"{adir}/agent.md", "w").write(agent_md); open(SKILL_REL, "w").write(skill_md)
    line = f"- {SKILL} | 🗄️ | Answers from the LAN copy of the Hermes Chroma store with the three read-only hzrag tools and local Qwen3-Embedding-0.6B embeddings | {SKILL_REL}"
    idx = open(IDX).read()
    if not re.search(rf"(?m)^- {SKILL} \|", idx): open(IDX, "a").write(("" if idx.endswith("\n") else "\n") + line + "\n")
    say("ACT wrote", f"{adir}/agent.md", SKILL_REL, "and the index line in", IDX)
    cfg = json.load(open("horizon.json"))
    cfg.setdefault("mcp_local_servers", {})["hzrag"] = {"command": VPY, "args": [os.path.join(ROOT, MCP_REL)],
        "env": {"HZRAG_DB": DB, "HZRAG_MODEL_DIR": MODEL_DIR, "HZRAG_COLLECTION": COLL, "ANONYMIZED_TELEMETRY": "False", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HZRAG_DTYPE": "float32"}}
    al = cfg.setdefault("mcp_allowed_tools", [])
    for t in TOOLS3:
        if t not in al: al.append(t)
    tmp = "horizon.json.tmp-hd100"; open(tmp, "w").write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"); json.load(open(tmp)); os.replace(tmp, "horizon.json")
    say("ACT horizon.json: + mcp_local_servers.hzrag, + allow", TOOLS3)
    if cached:
        say("ACT restart needed: the running server cached its local tool list at first use, so Leia cannot see hzrag until a restart")
        if not restart_and_wait(): rollback("Horizon did not come back healthy after the restart")
except SystemExit: raise
except Exception as e:
    rollback(f"wiring step failed: {e}")

# ---------------- LIVE GATE through Horizon :8091 ----------------
fails = []
def ex(tool, args, t=90): return http("POST", "/v1/mcp/execute", {"tool_name": tool, "arguments": args}, t=t)
def text_of(b):
    try:
        r = json.loads(b).get("result") or {}
        return " ".join(x.get("text", "") for x in (r.get("content") or []) if isinstance(x, dict)) or json.dumps(r)[:600], bool(r.get("isError"))
    except Exception: return b[:600], True
c, b = http("GET", "/v1/mcp/tools"); L = json.loads(b) if c == 200 else {}
listed = {t.get("name") or t.get("function", {}).get("name"): t for t in (L.get("tools") or [])}
hz_listed = sorted(n for n in listed if n and n.startswith("hzrag__"))
hz_disabled = sorted(t.get("name") for t in (L.get("disabled_tools") or []) if str(t.get("name", "")).startswith("hzrag__"))
say(f"GATE /v1/mcp/tools {c}: hzrag listed {hz_listed} | hzrag disabled {hz_disabled}")
if hz_listed != sorted(TOOLS3): fails.append("hzrag tools not listed exactly")
for t in TOOLS3:
    c, b = ex("horizon__leia", {"name": t}); tx, err = text_of(b)
    ok = c == 200 and not err and "FAIL" not in tx and "not found" not in tx.lower()
    say(f"GATE Leia load {t}: {c} {'ok' if ok else 'FAIL'} {tx[:140]!r}")
    if not ok: fails.append(f"leia {t}")
c, b = ex("hzrag__list_collections", {}); tx, err = text_of(b); say(f"GATE hzrag__list_collections {c}: {tx[:400]!r}")
if c != 200 or err or COLL not in tx: fails.append("list_collections")
c, b = ex("hzrag__stats", {}); tx, err = text_of(b); say(f"GATE hzrag__stats {c}: {tx[:600]!r}")
if c != 200 or err or "TOTAL" not in tx: fails.append("stats")
t0 = time.time(); c, b = ex("hzrag__query", {"query": SAMPLE_Q, "collection": COLL, "top_k": 3}); dt = time.time() - t0
q1, err = text_of(b); say(f"GATE hzrag__query {c} ({dt:.1f}s) sample {SAMPLE_Q!r}:\n   " + q1[:1600].replace("\n", "\n   "))
if c != 200 or err or "[1] id=" not in q1: fails.append("sample query returned no passages")
tops = re.findall(r"\[(\d)\] id=(\S+) distance=([0-9.]+)", q1)
if tops:
    d0 = float(tops[0][2])
    say(f"COMPARE exact query {SAMPLE_Q!r} via Horizon /v1/mcp/execute: top {tops[0][1]} distance {d0:.4f} | Studio oMLX: {STUDIO_TOP[0]} {STUDIO_TOP[1]} | delta {d0 - STUDIO_TOP[1]:+.4f} | same top doc: {tops[0][1] == STUDIO_TOP[0]} | top3 {[(x[1], x[2]) for x in tops]}")
    COMPARE = {"top": tops[0][1], "dist": d0, "studio": list(STUDIO_TOP), "top3": [[x[1], x[2]] for x in tops]}
else: COMPARE = None
for t, a in (("hzrag__delete", {"id": "x"}), ("hzrag__add_documents", {"documents": ["x"]}), ("rag__add_document", {"text": "x"}), ("rag__delete_collection", {"name": "x"})):
    c, b = ex(t, a); say(f"GATE write tool {t} -> {c} {b[:110]!r}")
    if c == 200 and '"isError":false' in b.replace(" ", ""): fails.append(f"write tool {t} answered")
al = json.load(open("horizon.json"))["mcp_allowed_tools"]
wr = [t for t in al if (t.startswith("rag__") or t.startswith("hzrag__")) and WRITE_RE.search(t.split("__", 1)[1])]
say("GATE write tools in allow-list:", wr or "none")
if wr: fails.append("write tool in allow-list")
c, b = http("GET", "/horizon/agents"); ag = slug in b; say(f"GATE /horizon/agents {c}: {slug} listed {ag}")
if not ag: fails.append("bot not listed")
c, b = ex("horizon__leia", {"skill": SKILL}); tx, err = text_of(b); sk = c == 200 and not err and "hzrag__query" in tx
say(f"GATE Leia skill {SKILL}: {c} {'ok' if sk else 'FAIL'} ({len(tx)} chars)")
if not sk: fails.append("skill load")
if fails: rollback("live gate failed: " + "; ".join(fails))
say("GATE PASS")

# ---------------- DOUBLE-VERIFY ----------------
c, b = ex("hzrag__query", {"query": SAMPLE_Q2, "collection": COLL, "top_k": 2}); q2, err = text_of(b)
say(f"DOUBLE-VERIFY second query {SAMPLE_Q2!r} -> {c}: {q2[:500]!r}")
cfg2 = json.load(open("horizon.json"))
dv = {"hzrag server in horizon.json": "hzrag" in cfg2.get("mcp_local_servers", {}),
      "3 tools allowed": all(t in cfg2["mcp_allowed_tools"] for t in TOOLS3),
      "old allow-list kept": all(t in cfg2["mcp_allowed_tools"] for t in allowed0),
      "agent.md": os.path.exists(f"agents/{slug}/agent.md"), "skill.md": os.path.exists(SKILL_REL),
      "index line once": len(re.findall(rf"(?m)^- {SKILL} \|", open(IDX).read())) == 1,
      "mcp file sha": sha(MCP_REL) == hashlib.sha256(base64.b64decode(MCP_B64)).hexdigest(),
      "health": http("GET", "/health")[0] == 200, "second query passages": "[1] id=" in q2}
say("DOUBLE-VERIFY", json.dumps(dv))
if not all(dv.values()): rollback("double-verify failed: " + ", ".join(k for k, v in dv.items() if not v))

# ---------------- FLEET RULE (step 2) and WIKI (step 3): only after Archivist is live and verified ----------------
import html as _html
from html.parser import HTMLParser
def real_agents():
    found = {}
    for d in sorted(os.listdir("agents")) if os.path.isdir("agents") else []:
        p = f"agents/{d}/agent.md"
        if not os.path.isfile(p): continue
        nm = re.search(r"(?m)^name:\s*(.+)$", open(p, errors="replace").read())
        found[d] = (nm.group(1).strip().lower() if nm else "")
    return found
fleet = {}; missing = []
try:
    found = real_agents(); say("FLEET agents on disk:", {k: v for k, v in found.items()})
    for want in TARGETS:
        hit = want if want in found else next((k for k, v in found.items() if v == want or v.endswith(" " + want)), None)
        if hit: fleet[want] = hit
        else: missing.append(want)
    say("FLEET rule targets found:", fleet, "| missing (no such bot, not created):", missing or "none")
    for want, d in fleet.items():
        p = f"agents/{d}/agent.md"; txt = open(p).read()
        if RULE_OPEN in txt and RULE_CLOSE in txt: say("  skip (block already present):", p); continue
        bk = os.path.join(BK, f"agents__{d}__agent.md"); shutil.copy2(p, bk); assert open(bk, "rb").read() == open(p, "rb").read(); EXTRA.append((bk, p))
        open(p, "w").write(txt.rstrip("\n") + "\n" + RULE_BLOCK + "\n")
        say("  ACT rule block appended to", p, "(backup", bk + ")")
    for want, d in list(fleet.items()) + [("archivist", slug)]:
        p = f"agents/{d}/agent.md"; s = open(p).read()
        ok = s.count(RULE_OPEN) == 1 and s.count(RULE_CLOSE) == 1 and RULE_BLOCK in s
        g = subprocess.run(["grep", "-c", "-F", RULE_OPEN, p], capture_output=True, text=True).stdout.strip()
        say(f"  DOUBLE-VERIFY {p}: re-read has exactly one identical block {ok}; grep count {g}; frontmatter intact {s.startswith('---' + chr(10))}")
        if not (ok and g == "1" and s.startswith("---\n")): raise RuntimeError(f"rule block did not land cleanly in {p}")
    c, AG1 = agent_slugs(); say(f"  DOUBLE-VERIFY /horizon/agents {c}: {AG1} (before {AG0})")
    if c != 200 or sorted(set(AG0) | {slug}) != AG1: raise RuntimeError("bot list changed unexpectedly after the rule edits")
except Exception as e:
    rollback(f"fleet rule step failed: {e}")
class Chk(HTMLParser):
    TAGS = {"section", "ul", "ol", "li", "p", "h2", "h3", "code", "b", "i", "table", "tr", "td", "th", "a", "nav", "main"}
    def __init__(self): super().__init__(); self.st = []; self.err = []; self.h2 = 0; self.sec = 0
    def handle_starttag(self, tag, attrs):
        if tag in self.TAGS: self.st.append(tag)
        if tag == "h2": self.h2 += 1
        if tag == "section": self.sec += 1
    def handle_endtag(self, tag):
        if tag in self.TAGS:
            while self.st and self.st[-1] != tag and self.st[-1] in ("li", "p"): self.st.pop()
            if self.st and self.st[-1] == tag: self.st.pop()
            else: self.err.append("unmatched </%s>" % tag)
def chk(text):
    c = Chk(); c.feed(text); c.close(); return c.h2, c.sec, c.err
try:
    old = open(WIKI).read() if os.path.exists(WIKI) else None
    if old is None: raise RuntimeError(WIKI + " is missing")
    h2_0, sec_0, err_0 = chk(old); say(f"WIKI before: <h2> {h2_0}, <section> {sec_0}, parse notes {len(err_0)}")
    if f'id="{WIKI_ID}"' in old: say("WIKI section already present, skipping edit"); new = old
    else:
        first = re.search(r"\[1\] id=(\S+) distance=([0-9.]+)[^\n]*\n([^\n]*)", q1)
        did, dist, snip = (first.group(1), first.group(2), first.group(3)[:160]) if first else ("?", "?", "")
        e = _html.escape
        owners = e(', '.join(sorted(set(list(fleet.values()) + [slug]))))
        miss = (" Not present on this build, so not changed: " + e(", ".join(missing)) + ".") if missing else ""
        sq = (": &ldquo;" + e(snip) + "&rdquo;") if snip else ""
        sec = f"""<section id="{WIKI_ID}">
<h2>Fleet rule: intent, validate, execute, verify (HD-100)</h2>
<p><b>Live-verified {datetime.now().strftime('%Y-%m-%d %H:%M')} PT by script {TAG}.</b></p>
<h3>The rule</h3>
<p>This is the standard for every Horizon bot. On a bot-to-bot handoff a bot states its <b>intent</b>, <b>validates</b> the facts it was handed against live state, and only then <b>executes</b>. On a solo task it states its intent and executes. After either it double-verifies that the result landed before it says it is done. The identical block, marked <code>{e(RULE_OPEN)}</code> &hellip; <code>{e(RULE_CLOSE)}</code>, sits at the end of the <code>agent.md</code> of: {owners}.{miss}</p>
<h3>Archivist: read-only memory bot</h3>
<ul>
<li><b>Name and file:</b> &#x1F5C4;&#xFE0F; Archivist, <code>agents/{e(slug)}/agent.md</code>, skill <code>skills/{SKILL}/skill.md</code>.</li>
<li><b>Embedding model:</b> Qwen3-Embedding-0.6B (1024 dimensions), full-precision weights run locally on the Desktop CPU with PyTorch. The store was embedded by the Studio with the 4-bit DWQ build of the same model: mean cosine {mean_cos:.3f}, lowest {min_cos:.3f}.</li>
<li><b>Tools (read-only, no write tools exist):</b> <code>hzrag__query</code>, <code>hzrag__stats</code>, <code>hzrag__list_collections</code>, served by <code>tools/hzrag-mcp.py</code> from a LAN copy of the Hermes Chroma store (collection <code>{COLL}</code>). Nothing leaves the LAN.</li>
<li><b>Verified sample query:</b> <code>{e(SAMPLE_Q)}</code> returned <code>{e(did)}</code> at distance {e(dist)}{sq}.</li>
</ul>
<p class="top"><a href="#top">&uarr; back to top</a></p>
</section>
"""
        h2_s, sec_s, err_s = chk(sec)
        if err_s or h2_s != 1 or sec_s != 1: raise RuntimeError(f"new wiki section does not parse cleanly: {err_s} h2={h2_s} section={sec_s}")
        i = old.rfind("</body>")
        if i < 0: raise RuntimeError("no </body> in the wiki file")
        new = old[:i] + sec + old[i:]
        tocpos = new.find('class="toc"'); j = new.find("</ul>", tocpos) if tocpos >= 0 else -1
        if j > 0: new = new[:j] + '<li><a href="#' + WIKI_ID + '">Fleet rule and Archivist (HD-100)</a></li>\n' + new[j:]
        tmp = WIKI + ".tmp-hd100"; open(tmp, "w").write(new); os.replace(tmp, WIKI)
        say("ACT wiki section", WIKI_ID, "and contents entry added (backup", os.path.join(BK, "horizon-help.html") + ")")
    h2_1, sec_1, err_1 = chk(new)
    say(f"WIKI DOUBLE-VERIFY parse: <h2> {h2_0}->{h2_1}, <section> {sec_0}->{sec_1}, new parse errors {len(err_1) - len(err_0)}")
    if len(err_1) > len(err_0) or (new != old and (h2_1 != h2_0 + 1 or sec_1 != sec_0 + 1)): raise RuntimeError("wiki HTML structure check failed")
    c, body = http("GET", "/horizon/help")
    served = (c, ('id="' + WIKI_ID + '"') in body, "Fleet rule: intent, validate, execute, verify" in body, ("#" + WIKI_ID) in body)
    say(f"WIKI served /horizon/help: HTTP {served[0]}, section id {served[1]}, h2 {served[2]}, toc link {served[3]}")
    if not (served[0] == 200 and served[1] and served[2]): raise RuntimeError("wiki section is not served")
    if open(WIKI).read().count('id="' + WIKI_ID + '"') != 1: raise RuntimeError("wiki section count is not 1")
except Exception as e:
    rollback(f"wiki step failed: {e}")
say("FLEET RULE + WIKI PASS")

# ---------------- COMMIT + PUSH (gate passed) ----------------
paths = [p for p in [".gitignore", MCP_REL, "tools/hd100_lan_rag_bot.py", f"agents/{slug}/agent.md", SKILL_REL, IDX, WIKI] + [f"agents/{d}/agent.md" for d in fleet.values()] if os.path.exists(p)]
paths = [p for i, p in enumerate(paths) if p not in paths[:i] and subprocess.run(["git", "check-ignore", "-q", p]).returncode != 0]
commits = []; push = "skipped"
try:
    if cached_idx.strip(): raise RuntimeError("git index was not empty before the run; commit skipped")
    tok = _secret()
    for p in paths:
        s = open(p, errors="replace").read()
        if (tok and tok in s) or re.search(r"xai-[A-Za-z0-9]{20,}|[Aa]uthorization: *(token|[Bb]earer) +[A-Za-z0-9_.-]{20,}", s): raise RuntimeError(f"secret scan hit in {p}")
    say("COMMIT secret scan clean:", paths)
    sh(["git", "add", "--"] + paths, check=True)
    rc, o = sh(["git", "commit", "-q", "--only", "-m", f"HD-100: Archivist LAN-only RAG bot - hzrag read-only MCP (Qwen3-Embedding-0.6B local), lan-rag skill, Leia index, fleet intent rule in agent.md files, wiki section hd100-intent-rule | {TAG}", "--"] + paths)
    if rc != 0: raise RuntimeError("git commit failed")
    _, h = sh("git rev-parse --short HEAD", quiet=True); commits.append(h.strip()); say("COMMIT", h.strip())
    def ga(*a):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0="Authorization: token " + tok)
        return sh(["git"] + list(a), env=env, t=180, quiet=True)
    if NO_PUSH: push = "skipped (--no-push)"
    elif not tok: push = "skipped (no token file)"
    else:
        _, r0 = ga("ls-remote", "forgejo", "refs/heads/main"); r0 = r0.split()[0] if r0.split() else ""
        if br != "main" or r0 != head0: push = f"skipped (branch {br}, local {head0[:7]} vs forgejo {r0[:7]} before the run)"
        else:
            rc, o = ga("push", "forgejo", "main"); say("PUSH rc", rc, redact(o.strip())[-300:])
            _, r1 = ga("ls-remote", "forgejo", "refs/heads/main"); r1 = r1.split()[0] if r1.split() else ""
            _, hh = sh("git rev-parse HEAD", quiet=True); ga("fetch", "-q", "forgejo")
            push = "verified forgejo main == HEAD " + r1[:7] if r1 == hh.strip() else f"MISMATCH forgejo {r1[:7]} vs HEAD {hh.strip()[:7]}"
except Exception as e:
    say("COMMIT/PUSH issue (live change kept, gate passed):", e)
say("PUSH", push)
first = re.search(r"\[1\][^\n]*\n([^\n]{0,200})", q1)
say("SUMMARY " + json.dumps({"tag": TAG, "log": LOG, "backups": BK, "bot": f"agents/{slug}/agent.md", "skill": SKILL_REL,
    "embedder": "Qwen/Qwen3-Embedding-0.6B, 1024-dim, Desktop CPU (PyTorch), " + MODEL_DIR, "store": DB, "tools": TOOLS3,
    "restarted": RESTARTED[0], "mean_cos": round(mean_cos, 4), "min_cos": round(min_cos, 4), "per_passage": R["rows"], "compare": COMPARE, "fleet_rule": fleet, "fleet_missing": missing, "wiki_section": WIKI_ID, "self_top1": f"{R['self_top1']}/{R['tested']}",
    "sample_passage": first.group(1) if first else None, "commits": commits, "push": push}, ensure_ascii=False))
say("COMPLETE")
