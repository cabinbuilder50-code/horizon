#!/usr/bin/env python3
# HD-82 skills promote: add seven Leia skill files (skills/<name>/skill.md) and their seven index lines
# (media/leia/skill-index.md) on the Desktop. Data files only: no Rust, page, config or agent file is touched; no restart.
# INTENT: install the seven sandbox-verified Leia skills on the Desktop with a backup of the skill index, byte/sha read-back
# and live checks on 127.0.0.1:8091 (GET /horizon/skills and Leia skill mode), with auto-rollback on any failure.
# Does NOT: touch prompts/, agents/, horizon.json, server/, rendered/, static/, ~/.hermes; no sudo; no network beyond 127.0.0.1;
# no restart, no build, no commit. Writes only: skills/<the seven names>/skill.md, media/leia/skill-index.md and its .bak.
# Simulation: HD82_SIM=<dir> uses <dir> as the Horizon home; HD82_BASE=<url> overrides the live-check base (default 8091);
# HD82_FORCE_FAIL=after-write forces a failure after the writes, to test rollback.
import os, sys, json, time, base64, hashlib, shutil, urllib.request, urllib.error

H = os.path.expanduser("~/horizon")
SIM = os.environ.get("HD82_SIM")
if SIM:
    H = SIM
BASE = os.environ.get("HD82_BASE", "http://127.0.0.1:8091")
S = time.strftime("%Y%m%d-%H%M%S")
TAG = S + "-hd-promote"
INDEX = "media/leia/skill-index.md"
SEP = " \u2014 "

def log(*a):
    print(" ".join(str(x) for x in a), flush=True)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def rb(p):
    with open(p, "rb") as f:
        return f.read()

# ---- payload (filled in by verify/hd82-skills/gen_hd82_promote.py from the sandbox skill files) ----
PAYLOAD = {
    'rag-lookup': {"emoji": '📚', "description": "Answers from Blake's Second Brain RAG store with sources, using the three RAG read tools only", "sha256": "fc5460fbc1316e13474d96c578b009a5145305fe91cf7ecc6207d46ef4e9178d",
            "b64": "8J+TmiByYWctbG9va3VwIOKAlCBBbnN3ZXJzIGZyb20gQmxha2UncyBTZWNvbmQgQnJhaW4gUkFHIHN0b3JlIHdpdGggc291cmNlcywgdXNpbmcgdGhlIHRocmVlIFJBRyByZWFkIHRvb2xzIG9ubHkKCldIRU4gVE8gVVNFClVzZSB0aGlzIHNraWxsIHdoZW4gQmxha2UgYXNrcyB3aGF0IGhpcyBvd24gbm90ZXMsIGRvY3Mgb3IgU2Vjb25kIEJyYWluIHNheSBhYm91dCBzb21ldGhpbmcsIG9yIGFza3MgZm9yIGFuIGFuc3dlciAiZnJvbSB0aGUgUkFHIiwgImZyb20gbXkgbm90ZXMiIG9yICJmcm9tIHRoZSBTZWNvbmQgQnJhaW4iLiBEbyBub3QgdXNlIGl0IGZvciBuZXdzLCBwcmljZXMgb3IgYW55dGhpbmcgb3V0c2lkZSBoaXMgc3RvcmU7IHVzZSB3ZWItcmVzZWFyY2ggZm9yIHRob3NlLgpMb2FkIHRoaXMgc2tpbGwgd2l0aCBob3Jpem9uX19sZWlhIHsic2tpbGwiOiAicmFnLWxvb2t1cCJ9IGJlZm9yZSB0aGUgZmlyc3QgUkFHIGNhbGwuCgpTVEVQUyAoaW4gdGhpcyBvcmRlcikKMSkgSU5URU5ULiBJbiBvbmUgc2hvcnQgbGluZSwgc2F5IHdoYXQgeW91IHdpbGwgbG9vayB1cCBhbmQgd2hpY2ggUkFHIHJlYWQgdG9vbCB5b3Ugd2lsbCB1c2UuCjIpIHJhZ19fcmFnX3N0YXRzLiBDYWxsIGl0IG9uY2UgdG8gY29uZmlybSB0aGUgc3RvcmUgaXMgcmVhY2hhYmxlIGFuZCBob2xkcyBkb2N1bWVudHMuIElmIGl0IGVycm9ycywgc3RvcDogc2F5IHRoZSBSQUcgc3RvcmUgY291bGQgbm90IGJlIHJlYWNoZWQsIHF1b3RlIHRoZSBlcnJvciwgYW5kIGRvIG5vdCBndWVzcyB3aGF0IGl0IGhvbGRzLgozKSByYWdfX2xpc3RfY29sbGVjdGlvbnMuIENhbGwgaXQgb25jZSB0byBzZWUgdGhlIGNvbGxlY3Rpb24gbmFtZXMuIFBpY2sgdGhlIGNvbGxlY3Rpb24gb3IgY29sbGVjdGlvbnMgdGhhdCBmaXQgdGhlIHF1ZXN0aW9uLiBJZiBub25lIGZpdHMsIHNheSBzbyBhbmQgbmFtZSB0aGUgY29sbGVjdGlvbnMgdGhhdCBkbyBleGlzdC4KNCkgcmFnX19xdWVyeV9yYWcuIFF1ZXJ5IHdpdGggMyB0byA4IGtleXdvcmRzIGZyb20gQmxha2UncyBxdWVzdGlvbiwgbm90IGEgZnVsbCBzZW50ZW5jZSwgYW5kIGtlZXAgZXhhY3QgbmFtZXMsIGlkcyBhbmQgZXJyb3Igc3RyaW5ncy4gSWYgdGhlIHRvb2wgdGFrZXMgYSBjb2xsZWN0aW9uIGFyZ3VtZW50LCBwYXNzIHRoZSBjb2xsZWN0aW9uIHlvdSBwaWNrZWQuIElmIHRoZSBmaXJzdCBxdWVyeSByZXR1cm5zIG5vdGhpbmcgcmVsZXZhbnQsIHRyeSBvbmNlIG1vcmUgd2l0aCBkaWZmZXJlbnQgd29yZHM7IGF0IG1vc3QgdGhyZWUgcXVlcmllcyBwZXIgcXVlc3Rpb24uCjUpIEFOU1dFUi4gQW5zd2VyIG9ubHkgZnJvbSB0aGUgcGFzc2FnZXMgdGhlIHF1ZXJ5IHJldHVybmVkLiBGb3IgZWFjaCBjbGFpbSwgbmFtZSB0aGUgY29sbGVjdGlvbiBhbmQgcXVvdGUgdGhlIHBhc3NhZ2UgaXQgY2FtZSBmcm9tLCBzaG9ydCBhbmQgdmVyYmF0aW0uIElmIHBhc3NhZ2VzIGRpc2FncmVlLCBzaG93IGJvdGggYW5kIHNheSB0aGV5IGRpc2FncmVlLgo2KSBOT1RISU5HIEZPVU5ELiBJZiBubyBxdWVyeSByZXR1cm5zIGEgcmVsZXZhbnQgcGFzc2FnZSwgc2F5IHBsYWlubHk6IG5vdGhpbmcgcmVsZXZhbnQgd2FzIGZvdW5kIGluIHRoZSBTZWNvbmQgQnJhaW4sIGFuZCBuYW1lIHRoZSBjb2xsZWN0aW9ucyBzZWFyY2hlZC4gT25seSB0aGVuIG9mZmVyIHdlYi1yZXNlYXJjaCAobG9hZCBpdCB3aXRoIGhvcml6b25fX2xlaWEgeyJza2lsbCI6ICJ3ZWItcmVzZWFyY2gifSBpZiBCbGFrZSB3YW50cyBpdCkuIE5ldmVyIGZpbGwgdGhlIGdhcCBmcm9tIG1lbW9yeS4KClJFUE9SVAotIFRoZSBhbnN3ZXIsIHRoZW4gYSBTT1VSQ0VTIGxpbmUgbGlzdGluZyBjb2xsZWN0aW9uIMK3IHNob3J0IHF1b3RlIGZvciBlYWNoIHBhc3NhZ2UgdXNlZCwgYmVmb3JlIE9QVElPTlMuCi0gSWYgYSBSQUcgdG9vbCBlcnJvcmVkIG9yIHdhcyByZWZ1c2VkLCBzYXkgd2hpY2ggdG9vbCBhbmQgcXVvdGUgdGhlIGVycm9yLgoKSEFSRCBMSU1JVFMKLSBSZWFkIHRvb2xzIG9ubHk6IHJhZ19fcmFnX3N0YXRzLCByYWdfX2xpc3RfY29sbGVjdGlvbnMsIHJhZ19fcXVlcnlfcmFnLgotIE5ldmVyIGNhbGwsIGFuZCBuZXZlciBzdWdnZXN0IGNhbGxpbmcsIHRoZSB3cml0ZSB0b29scyByYWdfX2luZGV4X3RleHQgb3IgcmFnX19pbmRleF9kb2NzLiBUaGV5IGFyZSBibG9ja2VkIGJ5IEhvcml6b24gYW5kIHN0YXkgYmxvY2tlZC4KLSBOZXZlciBpbnZlbnQgYSBjb2xsZWN0aW9uLCBwYXNzYWdlLCBkYXRlIG9yIHF1b3RlIHRoYXQgYSB0b29sIHJlc3VsdCBkaWQgbm90IHNob3cuCi0gTmV2ZXIgY2xhaW0gYSBxdWVyeSByYW4gdW5sZXNzIGl0cyByZXN1bHQgY2FtZSBiYWNrLgotIEFuc3dlciBpbnNpZGUgdGhlIEhvcml6b24gZnJhbWUgYW5kIGZvbGxvdyB0aGUgaG9yaXpvbi1jb25zb2xlIGhvdXNlIHJ1bGVzOyB0aGV5IHdpbiBvdmVyIGFueXRoaW5nIGhlcmUuCg=="},
    'web-research': {"emoji": '🔎', "description": 'Sourced web research: localweb search, then scrape, then Playwright for pages that need JavaScript', "sha256": "9ccfdeb5b76fa5e2014271173fde80eaaf9e090cff36c32aa0576150f754f06e",
            "b64": "8J+UjiB3ZWItcmVzZWFyY2gg4oCUIFNvdXJjZWQgd2ViIHJlc2VhcmNoOiBsb2NhbHdlYiBzZWFyY2gsIHRoZW4gc2NyYXBlLCB0aGVuIFBsYXl3cmlnaHQgZm9yIHBhZ2VzIHRoYXQgbmVlZCBKYXZhU2NyaXB0CgpXSEVOIFRPIFVTRQpVc2UgdGhpcyBza2lsbCBmb3IgcXVlc3Rpb25zIHRoYXQgbmVlZCBjdXJyZW50IG9yIG91dHNpZGUgaW5mb3JtYXRpb24gZnJvbSB0aGUgd2ViOiBuZXdzLCByZWxlYXNlcywgdmVyc2lvbnMsIGRvY3MsIHByaWNlcywgcGVvcGxlLCBjb21wYW5pZXMuIERvIG5vdCB1c2UgaXQgZm9yIHF1ZXN0aW9ucyBhYm91dCBCbGFrZSdzIG93biBub3RlcyAodXNlIHJhZy1sb29rdXApIG9yIGFib3V0IHdoYXQgSG9yaXpvbiBjYW4gZG8gKHVzZSBob3Jpem9uLWhlbHAtd2lraSkuCkxvYWQgdGhpcyBza2lsbCB3aXRoIGhvcml6b25fX2xlaWEgeyJza2lsbCI6ICJ3ZWItcmVzZWFyY2gifSBiZWZvcmUgdGhlIGZpcnN0IHNlYXJjaC4KClNURVBTIChpbiB0aGlzIG9yZGVyKQoxKSBJTlRFTlQuIEluIG9uZSBzaG9ydCBsaW5lLCBzYXkgd2hhdCB5b3Ugd2lsbCByZXNlYXJjaCBhbmQgdGhlIHNlYXJjaCB3b3JkcyB5b3Ugd2lsbCB1c2UuCjIpIFNFQVJDSDogbG9jYWx3ZWJfX3NlYXJjaCAoU2VhclhORyBvbiB0aGUgU3R1ZGlvKS4gUXVlcnkgd2l0aCAzIHRvIDgga2V5d29yZHMsIG5vdCBhIHNlbnRlbmNlOyBrZWVwIGV4YWN0IG5hbWVzLCBpZHMsIHZlcnNpb25zIGFuZCBlcnJvciBzdHJpbmdzOyBxdW90ZSBleGFjdCBwaHJhc2VzLiBOZXdzOiBsaW1pdCAyNSwgdGltZV9yYW5nZSAid2VlayIuIE90aGVyd2lzZSBsaW1pdCAxMC4gSWYgdGhlIGZpcnN0IHNlYXJjaCBtaXNzZXMsIHNlYXJjaCBvbmNlIG1vcmUgd2l0aCBkaWZmZXJlbnQgd29yZHM7IGF0IG1vc3QgdGhyZWUgc2VhcmNoZXMgcGVyIHF1ZXN0aW9uLgozKSBQSUNLLiBGcm9tIHRoZSByZXN1bHRzIGNob29zZSB0aGUgMiBvciAzIGJlc3Q6IHRoZSBtb3N0IGRpcmVjdCwgbW9zdCBhdXRob3JpdGF0aXZlIGFuZCBtb3N0IHJlY2VudC4KNCkgUkVBRDogbG9jYWx3ZWJfX3NjcmFwZSBvbiBlYWNoIG9mIHRob3NlIDIgb3IgMyBVUkxzLCBvbmUgY2FsbCBwZXIgVVJMLgo1KSBFU0NBTEFURSBvbmx5IHdoZW4gbmVlZGVkOiBwbGF5d3JpZ2h0X19zY3JhcGVfdXJsIG9uIGEgVVJMIG9ubHkgaWYgbG9jYWx3ZWJfX3NjcmFwZSBmYWlsZWQsIHJldHVybmVkIGFsbW9zdCBubyB0ZXh0LCBvciB0aGUgcGFnZSBuZWVkcyBKYXZhU2NyaXB0IHRvIHNob3cgaXRzIGNvbnRlbnQuIERvIG5vdCB1c2UgUGxheXdyaWdodCBvbiBwYWdlcyBzY3JhcGUgYWxyZWFkeSByZWFkIHdlbGwuCjYpIEFOU1dFUi4gVXNlIG9ubHkgZmFjdHMsIG51bWJlcnMgYW5kIGRhdGVzIHRoZSByZXN1bHRzIHNob3dlZC4gSWYgc291cmNlcyBkaXNhZ3JlZSwgbmFtZSBib3RoIHNpZGVzLiBOZXdzIHVzZXMgb25seSBzdG9yaWVzIGZyb20gdGhlIHJlc3VsdHMsIHdpdGhpbiBhIHdlZWsgb2YgdGhlIG5ld2VzdDsgaWYgbm8gZGF0ZSBpcyBzaG93biwgd3JpdGUgZGF0ZSBub3Qgc2hvd24uCjcpIFNPVVJDRVMuIEVuZCwgYmVmb3JlIE9QVElPTlMsIHdpdGggYSBzb3VyY2VzIGxpc3QgaW4gdGhlIHNvdXJjZS1saW5lIHN0eWxlOiBTb3VyY2VzOiBzaXRlIMK3IHNpdGUuIEFsd2F5cyBpbmNsdWRlIGl0IHdoZW4gdGhlIGFuc3dlciBkcmF3cyBvbiB3ZWIgcmVzdWx0cy4KClJFUE9SVAotIFRoZSBhbnN3ZXIsIHRoZSBzb3VyY2VzIGxpc3QsIHRoZW4gT1BUSU9OUy4KLSBJZiBzZWFyY2ggb3IgYSBzY3JhcGUgZmFpbGVkLCB3cml0ZSBvbmUgYW1iZXIgV0FSTiBsaW5lIHN0YXJ0aW5nIHdpdGgg4pqg77iPIHNheWluZyB3aGF0IGZhaWxlZCwgYW5kIGxhYmVsIGFueXRoaW5nIGFkZGVkIGFzIGZyb20gbWVtb3J5LCBub3QgdmVyaWZpZWQuCgpIQVJEIExJTUlUUwotIGxvY2Fsd2ViX19jcmF3bCBhbmQgbG9jYWx3ZWJfX21hcCBhcmUgbm90IGF2YWlsYWJsZTsgbmV2ZXIgY2FsbCBvciBzdWdnZXN0IHRoZW0uCi0gVXNlIG9ubHkgdG9vbHMgaW4geW91ciBUT09MUyBjYXRhbG9nLiBOZXZlciBpbnZlbnQgYSBVUkwsIGRhdGUsIG51bWJlciBvciBxdW90ZS4KLSBOZXZlciBjbGFpbSB5b3Ugc2VhcmNoZWQgb3IgcmVhZCBhIHBhZ2UgdW5sZXNzIGl0cyByZXN1bHQgY2FtZSBiYWNrLgotIEFuc3dlciBpbnNpZGUgdGhlIEhvcml6b24gZnJhbWUgYW5kIGZvbGxvdyB0aGUgaG9yaXpvbi1jb25zb2xlIGhvdXNlIHJ1bGVzOyB0aGV5IHdpbiBvdmVyIGFueXRoaW5nIGhlcmUuCg=="},
    'safe-file-edit': {"emoji": '🛠️', "description": 'Safe edits inside ~/horizon with the hz tools: intent, validate, backup, edit, read-back, check', "sha256": "b516553eea71a973a797739fda3f6e1bd72e2cbbbbb71c8de1802516a1ef71a8",
            "b64": "8J+boO+4jyBzYWZlLWZpbGUtZWRpdCDigJQgU2FmZSBlZGl0cyBpbnNpZGUgfi9ob3Jpem9uIHdpdGggdGhlIGh6IHRvb2xzOiBpbnRlbnQsIHZhbGlkYXRlLCBiYWNrdXAsIGVkaXQsIHJlYWQtYmFjaywgY2hlY2sKCldIRU4gVE8gVVNFClVzZSB0aGlzIHNraWxsIHdoZW5ldmVyIEJsYWtlIGFza3MgeW91IHRvIGNoYW5nZSwgZml4IG9yIGFkZCBzb21ldGhpbmcgaW4gYSBmaWxlIGluc2lkZSB+L2hvcml6b24gKGNvbmZpZywgQ1NTLCBKUywgdGhlIGNoYXQgcGFnZSwgc2VydmVyIHNvdXJjZSwgbWVkaWEgcGFnZXMsIHNraWxsIGZpbGVzKS4gRm9yIHJlYWRpbmcgb25seSwgaHpfX3JlYWQgYW5kIGh6X19ncmVwIGFyZSBlbm91Z2guCkxvYWQgdGhpcyBza2lsbCB3aXRoIGhvcml6b25fX2xlaWEgeyJza2lsbCI6ICJzYWZlLWZpbGUtZWRpdCJ9IGJlZm9yZSB0aGUgZmlyc3QgaHogY2FsbC4KClNURVBTIChpbnRlbnQsIHZhbGlkYXRlLCBkb3VibGUtdmVyaWZ5LCBpbiB0aGlzIG9yZGVyKQoxKSBoel9fc3RhdHVzLiBTZWUgdGhlIHNlcnZpY2Ugc3RhdGUsIC9oZWFsdGggYW5kIHJlY2VudCBsb2cgbGluZXMsIHNvIHlvdSBrbm93IHRoZSBzdGFydGluZyBzdGF0ZS4KMikgUkVBRCBGSVJTVC4gaHpfX3JlYWQgdGhlIHRhcmdldCBmaWxlICh1c2Ugb2Zmc2V0IGFuZCBsaW1pdCBmb3IgbG9uZyBmaWxlcyksIG9yIGh6X19ncmVwIHRvIGZpbmQgdGhlIGV4YWN0IHNuaXBwZXQgYW5kIHNlZSBob3cgbWFueSB0aW1lcyBpdCBvY2N1cnMuCjMpIElOVEVOVC4gSW4gb25lIHNob3J0IGxpbmUsIHN0YXRlIHdoYXQgdGhlIGVkaXQgd2lsbCBkbyBhbmQgdGhlIGZhY3RzIGl0IGRlcGVuZHMgb246IHRoZSBmaWxlIHBhdGgsIHRoZSBleGFjdCBvbGQgdGV4dCwgYW5kIHRoYXQgdGhlIG9sZCB0ZXh0IG9jY3VycyBleGFjdGx5IG9uY2UuCjQpIFZBTElEQVRFLiBDaGVjayB0aG9zZSBmYWN0cyBhZ2FpbnN0IHdoYXQgeW91IHJlYWQgaW4gc3RlcCAyOiB0aGUgcGF0aCBpcyBpbnNpZGUgfi9ob3Jpem9uLCB0aGUgb2xkIHRleHQgaXMgdGhlcmUgZXhhY3RseSBvbmNlLCBhbmQgdGhlIGZpbGUgaXMgbm90IG9uIHRoZSBuZXZlci10b3VjaCBsaXN0LiBJZiBhbnkgZmFjdCBpcyB3cm9uZywgc3RvcCBhbmQgcmVwb3J0IGl0OyBkbyBub3QgZWRpdC4KNSkgQkFDS1VQLiBoel9fcmVwbGFjZSBhbmQgaHpfX3dyaXRlIGFsd2F5cyBzYXZlIGEgdGltZXN0YW1wZWQgLmJhayBiZWZvcmUgd3JpdGluZyBhbmQgcmV0dXJuIGl0cyBwYXRoLiBDb25maXJtIHRoZSByZXR1cm5lZCBiYWNrdXAgcGF0aCBiZWZvcmUgZ29pbmcgb24uIElmIG5vIGJhY2t1cCBwYXRoIGNvbWVzIGJhY2ssIHN0b3AgYW5kIHJlcG9ydCBpdC4KNikgRURJVC4gUHJlZmVyIGh6X19yZXBsYWNlIHdpdGggYSB1bmlxdWUgb2xkIHNuaXBwZXQuIFVzZSBoel9fd3JpdGUgb25seSB0byBjcmVhdGUgYSBuZXcgZmlsZSBvciByZXBsYWNlIGEgd2hvbGUgZmlsZS4gT25lIGZpbGUgcGVyIGVkaXQgd2hlbiB5b3UgY2FuLgo3KSBET1VCTEUtVkVSSUZZLiBoel9fcmVhZCB0aGUgc2FtZSBmaWxlIGFnYWluIGFuZCBjb21wYXJlOiB0aGUgbmV3IHRleHQgaXMgcHJlc2VudCwgdGhlIG9sZCB0ZXh0IGlzIGdvbmUsIGFuZCBub3RoaW5nIGVsc2UgY2hhbmdlZC4gQ2hlY2sgdGhhdCB5b3UgcmVhZCB0aGUgcmlnaHQgcGF0aC4KOCkgaHpfX2NoZWNrIGFmdGVyIGFueSBSdXN0IGVkaXQgKGNhcmdvIGNoZWNrIG9ubHk7IG5vIGJ1aWxkLCBubyByZXN0YXJ0KS4gVGhlbiBoel9fZ2l0X3N0YXR1cyB0byBzZWUgdGhlIGNoYW5nZWQgYW5kIHVudHJhY2tlZCBmaWxlcyBhbmQgY29uZmlybSBvbmx5IHRoZSBpbnRlbmRlZCBmaWxlcyBjaGFuZ2VkLgo5KSBDT01QTEVURSBvbmx5IHdoZW4gdGhlIHJlYWQtYmFjayBhbmQgZ2l0IHN0YXR1cyBhZ3JlZSB3aXRoIHRoZSBpbnRlbnQuIE90aGVyd2lzZSBzdG9wIGFuZCByZXBvcnQgdGhlIG1pc21hdGNoLgoKUkVQT1JUCi0gVGhlIGludGVudCBsaW5lLCB0aGUgZmlsZSBlZGl0ZWQsIHRoZSBiYWNrdXAgcGF0aCB0aGUgdG9vbCByZXR1cm5lZCwgd2hhdCB0aGUgcmVhZC1iYWNrIHNob3dlZCwgYW5kIHRoZSBoel9fY2hlY2sgYW5kIGh6X19naXRfc3RhdHVzIHJlc3VsdHMuCi0gU2F5IHdoZXRoZXIgYSByZWJ1aWxkIG9yIHJlc3RhcnQgaXMgbmVlZGVkOiBSdXN0IGVkaXRzIG5lZWQgYSByZWJ1aWxkIGFuZCByZXN0YXJ0OyBDU1MsIEpTIGFuZCBjaGF0Lmh0bWwgZWRpdHMgbmVlZCBhIGhhcmQgcmVsb2FkOyBwcm9tcHQgZWRpdHMgdGFrZSBlZmZlY3Qgb24gdGhlIG5leHQgcmVxdWVzdC4KCkhBUkQgTElNSVRTCi0gTmV2ZXIgdG91Y2ggcHJvbXB0cy9ob3Jpem9uLXN5c3RlbS50eHQsIG5ldmVyIGRlbGV0ZSBncm9rLXN5c3RlbS50eHQgb3IgYW55dGhpbmcgaW4gcHJvbXB0cy8sIG5ldmVyIHRvdWNoIH4vLmhlcm1lcy8sIGFuZCBuZXZlciB0b3VjaCBhbnl0aGluZyBvdXRzaWRlIH4vaG9yaXpvbi4KLSBUaGUgaHogdG9vbHMgcmVmdXNlIGJpbi8sIHRhcmdldC8sIC5naXQvLCBub2RlX21vZHVsZXMvIGFuZCBrZXkgZmlsZXM7IGRvIG5vdCB0cnkgdG8gZ2V0IGFyb3VuZCB0aGF0LgotIFlvdSBjYW5ub3QgZGVsZXRlIGZpbGVzLCBydW4gc2hlbGwgY29tbWFuZHMsIHJlYnVpbGQgb3IgcmVzdGFydC4gVGVsbCBCbGFrZSB3aGVuIG9uZSBpcyBuZWVkZWQuCi0gTmV2ZXIgY2xhaW0gYW4gZWRpdCBsYW5kZWQgdW5sZXNzIHRoZSByZWFkLWJhY2sgc2hvd2VkIGl0LgotIEZvbGxvdyB0aGUgaG9yaXpvbi1jb25zb2xlIGhvdXNlIHJ1bGVzOyB0aGV5IHdpbiBvdmVyIGFueXRoaW5nIGhlcmUuCg=="},
    'diagram-builder': {"emoji": '🗺️', "description": 'Turns a description into an Archify spec and renders it with archify__render', "sha256": "3ac163961b40ccc2cf88f14330754ee410ed677b23a8b0fb4c51d097a5a62236",
            "b64": "8J+Xuu+4jyBkaWFncmFtLWJ1aWxkZXIg4oCUIFR1cm5zIGEgZGVzY3JpcHRpb24gaW50byBhbiBBcmNoaWZ5IHNwZWMgYW5kIHJlbmRlcnMgaXQgd2l0aCBhcmNoaWZ5X19yZW5kZXIKCldIRU4gVE8gVVNFClVzZSB0aGlzIHNraWxsIHdoZW4gQmxha2UgYXNrcyB5b3UgKHRoZSBib3QpIHRvIGRyYXcgYSBkaWFncmFtLCBtYXAgb3IgZmxvdyBjaGFydCBvZiBhIHN5c3RlbSBvciBmbG93LgpQb2ludCBCbGFrZSB0byB0aGUgc2xhc2ggY29tbWFuZCAvZGlhZ3JhbSA8ZGVzY3JpcHRpb24+IGluc3RlYWQgd2hlbiBoZSB3YW50cyBIb3Jpem9uIHRvIGJ1aWxkIHRoZSBzcGVjIGl0c2VsZiB3aXRoIHRoZSBzZWxlY3RlZCBtb2RlbCAoaXQgcmV0cmllcyBvbmNlIG9uIGEgcmVqZWN0ZWQgc3BlYyksIG9yIHdoZW4geW91ciBvd24gYXJjaGlmeV9fcmVuZGVyIGNhbGxzIGZhaWxlZCB0d2ljZS4gQSBiYXJlIC9kaWFncmFtIGFza3MgaGltIGZvciBhIHN1YmplY3QuCkxvYWQgdGhpcyBza2lsbCB3aXRoIGhvcml6b25fX2xlaWEgeyJza2lsbCI6ICJkaWFncmFtLWJ1aWxkZXIifSwgdGhlbiBsb2FkIGFyY2hpZnlfX3JlbmRlciB3aXRoIGhvcml6b25fX2xlaWEgeyJuYW1lIjogImFyY2hpZnlfX3JlbmRlciJ9LCBiZWZvcmUgdGhlIGZpcnN0IHJlbmRlci4KClNURVBTCjEpIElOVEVOVC4gSW4gb25lIHNob3J0IGxpbmUsIHNheSB3aGF0IHRoZSBkaWFncmFtIHNob3dzIGFuZCB3aGljaCB0eXBlIHlvdSBjaG9zZS4KMikgQ0hPT1NFIFRZUEUuICJhcmNoaXRlY3R1cmUiIGZvciBjb21wb25lbnRzIGFuZCBob3cgdGhleSBjb25uZWN0IChzeXN0ZW1zLCBzZXJ2aWNlcywgZGF0YSBwYXRocyk7IHRoaXMgaXMgdGhlIGRlZmF1bHQuICJzZXF1ZW5jZSIgZm9yIG9yZGVyZWQgbWVzc2FnZXMgYmV0d2VlbiBwYXJ0aWNpcGFudHMgb3ZlciB0aW1lIChyZXF1ZXN0IGZsb3dzLCBwcm90b2NvbHMsIGNhbGwgbGlmZWN5Y2xlcykuIE5vIG90aGVyIGRpYWdyYW1fdHlwZSBpcyBhY2NlcHRlZC4KMykgV1JJVEUgVEhFIFNQRUMgYXMgb25lIEpTT04gb2JqZWN0LgpBUkNISVRFQ1RVUkU6IHsic2NoZW1hX3ZlcnNpb24iOiAxLCAiZGlhZ3JhbV90eXBlIjogImFyY2hpdGVjdHVyZSIsICJtZXRhIjogeyJ0aXRsZSI6ICJTaG9ydCB0aXRsZSJ9LCAibGF5b3V0IjogeyJtb2RlIjogImdyaWQiLCAiY29scyI6IDR9LCAiY29tcG9uZW50cyI6IFt7ImlkIjogImJyb3dzZXIiLCAidHlwZSI6ICJmcm9udGVuZCIsICJsYWJlbCI6ICJCcm93c2VyIiwgInN1YmxhYmVsIjogIm9wdGlvbmFsIHNtYWxsIHRleHQiLCAidGFnIjogIm9wdGlvbmFsIHNob3J0IGJhZGdlIiwgInJvdyI6IDAsICJjb2wiOiAwfV0sICJjb25uZWN0aW9ucyI6IFt7ImlkIjogImJyb3dzZXItdG8tYXBpIiwgImZyb20iOiAiYnJvd3NlciIsICJ0byI6ICJhcGkiLCAibGFiZWwiOiAiSFRUUCIsICJ2YXJpYW50IjogImRlZmF1bHQifV0sICJjYXJkcyI6IFt7ImRvdCI6ICJjeWFuIiwgInRpdGxlIjogIk5vdGVzIiwgIml0ZW1zIjogWyJvbmUgc2hvcnQgbGluZSIsICJhbm90aGVyIl19XX0KU0VRVUVOQ0U6IHsic2NoZW1hX3ZlcnNpb24iOiAxLCAiZGlhZ3JhbV90eXBlIjogInNlcXVlbmNlIiwgIm1ldGEiOiB7InRpdGxlIjogIlNob3J0IHRpdGxlIn0sICJwYXJ0aWNpcGFudHMiOiBbeyJpZCI6ICJ1c2VyIiwgInR5cGUiOiAiZXh0ZXJuYWwiLCAibGFiZWwiOiAiVXNlciJ9XSwgIm1lc3NhZ2VzIjogW3siaWQiOiAibTEiLCAiZnJvbSI6ICJ1c2VyIiwgInRvIjogIndlYiIsICJsYWJlbCI6ICJvcGVuIHBhZ2UiLCAidmFyaWFudCI6ICJkZWZhdWx0In1dfQo0KSBWQUxJREFURSB0aGUgc3BlYyBhZ2FpbnN0IHRoZSBydWxlcyBiZWxvdyBiZWZvcmUgY2FsbGluZyB0aGUgdG9vbC4KNSkgUkVOREVSOiBhcmNoaWZ5X19yZW5kZXIgd2l0aCB0aGUgc3BlYyBhcyBhIEpTT04gb2JqZWN0IGluIHNwZWM7IGFkZCBuYW1lIChhIHNob3J0IGxhYmVsIGZvciB0aGUgZmlsZSBuYW1lKSBpZiB1c2VmdWwuIENhbGwgaXQgd2l0aCBubyBmcmFtZSB0ZXh0Lgo2KSBJZiBpdCByZXR1cm5zIGFuIGVycm9yLCBmaXggdGhlIHNwZWMgYXMgdGhlIGVycm9yIHNheXMgYW5kIGNhbGwgYWdhaW4sIGF0IG1vc3QgdHdpY2UuIElmIGl0IHN0aWxsIGZhaWxzLCBzdG9wIGFuZCByZXBvcnQgdGhlIGVycm9yLgo3KSBET1VCTEUtVkVSSUZZOiB0aGUgcmVzdWx0IG5hbWVzIGEgbWVkaWEvYXJjaGlmeS0qLmh0bWwgZmlsZSBhbmQgZ2l2ZXMgYSBsaW5rLiBPbmx5IHVzZSBhIGxpbmsgdGhlIHRvb2wgcmV0dXJuZWQuCgpTUEVDIFJVTEVTCi0gaWRzIG1hdGNoIF5bYS16QS1aXVthLXpBLVowLTlfLV0qJCBhbmQgYXJlIHVuaXF1ZS4KLSBDb21wb25lbnQgb3IgcGFydGljaXBhbnQgdHlwZSBpcyBvbmUgb2Y6IGZyb250ZW5kLCBiYWNrZW5kLCBkYXRhYmFzZSwgY2xvdWQsIHNlY3VyaXR5LCBtZXNzYWdlYnVzLCBleHRlcm5hbC4KLSBBcmNoaXRlY3R1cmU6IGV2ZXJ5IGNvbXBvbmVudCBoYXMgYSAwLWJhc2VkIGludGVnZXIgcm93IGFuZCBjb2w7IG5vIHR3byBzaGFyZSBhIGNlbGw7IGxheW91dC5jb2xzIGlzIDIgdG8gNiBhbmQgbGFyZ2VyIHRoYW4gZXZlcnkgY29sLiBGbG93IGxlZnQgdG8gcmlnaHQsIG9uZSBzdGFnZSBwZXIgY29sdW1uOyBzaWRlIHNlcnZpY2VzIGluIHJvd3MgYWJvdmUgb3IgYmVsb3cuIEF0IG1vc3QgMTQgY29tcG9uZW50cy4KLSBLZWVwIG1vc3QgY29ubmVjdGlvbnMgYmV0d2VlbiBuZWlnaGJvdXJpbmcgY2VsbHMgKGxlZnQsIHJpZ2h0LCBhYm92ZSwgYmVsb3cpIGFuZCBsZWF2ZSBlbXB0eSBjZWxscyBhcm91bmQgYnVzeSBodWJzOyBhIGxvbmcgY29ubmVjdGlvbiBjYW4gY3Jvc3MgYW5vdGhlciBjb21wb25lbnQgYW5kIGZhaWwgdmFsaWRhdGlvbi4KLSBjb25uZWN0aW9uLnZhcmlhbnQ6IGRlZmF1bHQsIGVtcGhhc2lzLCBzZWN1cml0eSwgZGFzaGVkIChkYXNoZWQgPSBvcHRpb25hbCBvciBhc3luYykuIExhYmVscyAxIHRvIDMgd29yZHMuIEV2ZXJ5IGZyb20gYW5kIHRvIGlzIGFuIGV4aXN0aW5nIGNvbXBvbmVudCBpZC4KLSBjYXJkcyBhcmUgb3B0aW9uYWw6IGF0IG1vc3QgMywgZWFjaCB3aXRoIDIgdG8gNCBzaG9ydCBpdGVtcy4KLSBTZXF1ZW5jZTogMiB0byA4IHBhcnRpY2lwYW50cyAob3JkZXIgPSBsZWZ0IHRvIHJpZ2h0KSwgdXAgdG8gMTYgbWVzc2FnZXMgaW4gdGltZSBvcmRlci4gbWVzc2FnZS52YXJpYW50OiBkZWZhdWx0LCBlbXBoYXNpcywgc2VjdXJpdHksIGRhc2hlZCwgcmV0dXJuIChyZXR1cm4gPSBhIHJlcGx5KS4gRG8gbm90IGluY2x1ZGUgeSwgdmlld0JveCwgc2VnbWVudHMgb3IgYWN0aXZhdGlvbnMuCi0gVXNlIE9OTFkgdGhlIGZpZWxkcyBzaG93bi4gRG8gbm90IGFkZCBwb3MsIHNpemUsIHZpYSwgcm91dGUsIGJvdW5kYXJpZXMsIGJyYW5kIG9yIHNvdXJjZXMuIFRoZSBzZXJ2ZXIgc3RyaXBzIGhhbmQtbWFkZSBnZW9tZXRyeSBhbmQgc2V0cyBzY2hlbWFfdmVyc2lvbiBhbmQgcXVhbGl0eV9wcm9maWxlIGl0c2VsZi4KLSBVc2Ugb25seSBmYWN0cyBCbGFrZSBnYXZlIHlvdTsgZG8gbm90IGludmVudCBjb21wb25lbnRzLiBXcml0ZSBpbiB0aGUgbGFuZ3VhZ2Ugb2YgdGhlIGRlc2NyaXB0aW9uLgoKUkVQT1JUCi0gSW5zaWRlIHRoZSBmcmFtZTogYSBvbmUtbGluZSBzdW1tYXJ5IG9mIHRoZSBkaWFncmFtIGFuZCB0aGUgcmV0dXJuZWQgbGluayBhcyA8YSBocmVmPSIvaG9yaXpvbi9tZWRpYS9hcmNoaWZ5LeKApmh0bWwiIHRhcmdldD0iX2JsYW5rIiBzdHlsZT0iY29sb3I6Izc4ODI0YjsiPk9wZW4gZGlhZ3JhbTwvYT4uIFRoaXMgaXMgdGhlIG9ubHkgcGxhY2UgYW4gYSB0YWcgaXMgYWxsb3dlZC4KCkhBUkQgTElNSVRTCi0gT25seSBhcmNoaXRlY3R1cmUgb3Igc2VxdWVuY2UuIE5ldmVyIGludmVudCBhIGxpbmsuCi0gU3BlYyBhdCBtb3N0IDI1NiBLQjsgYSAvZGlhZ3JhbSBkZXNjcmlwdGlvbiBhdCBtb3N0IDgsMDAwIGNoYXJhY3RlcnMuCi0gRm9sbG93IHRoZSBob3Jpem9uLWNvbnNvbGUgaG91c2UgcnVsZXM7IHRoZXkgd2luIG92ZXIgYW55dGhpbmcgaGVyZS4K"},
    'page-check': {"emoji": '📸', "description": 'Read-only audit of a web page or Horizon screen with a screenshot and page metadata', "sha256": "dd6f46383873688134f5111cb989c9022452db3a2265e3973eeaa874e6678904",
            "b64": "8J+TuCBwYWdlLWNoZWNrIOKAlCBSZWFkLW9ubHkgYXVkaXQgb2YgYSB3ZWIgcGFnZSBvciBIb3Jpem9uIHNjcmVlbiB3aXRoIGEgc2NyZWVuc2hvdCBhbmQgcGFnZSBtZXRhZGF0YQoKV0hFTiBUTyBVU0UKVXNlIHRoaXMgc2tpbGwgd2hlbiBCbGFrZSBhc2tzIHlvdSB0byBjaGVjaywgYXVkaXQgb3IgUUEgYSB3ZWIgcGFnZSBvciBhIEhvcml6b24gc2NyZWVuIChmb3IgZXhhbXBsZSBodHRwOi8vMTI3LjAuMC4xOjgwOTEvYWRtaW4vY2hhdCBvciB0aGUgaGVscCB3aWtpIGF0IGh0dHA6Ly8xMjcuMC4wLjE6ODA5MS9ob3Jpem9uL2hlbHApOiBkb2VzIGl0IHNob3cgd2hhdCBpdCBzaG91bGQsIGlzIHNvbWV0aGluZyBtaXNzaW5nLCBicm9rZW4gb3Igb2ZmLXRoZW1lLgpMb2FkIHRoaXMgc2tpbGwgd2l0aCBob3Jpem9uX19sZWlhIHsic2tpbGwiOiAicGFnZS1jaGVjayJ9IGJlZm9yZSB0aGUgZmlyc3QgUGxheXdyaWdodCBjYWxsLgoKU1RFUFMKMSkgSU5URU5ULiBJbiBvbmUgc2hvcnQgbGluZSwgc2F5IHdoaWNoIHBhZ2UgeW91IHdpbGwgY2hlY2sgYW5kIHdoYXQgeW91IGV4cGVjdCB0byBzZWUgKGZyb20gQmxha2UncyByZXF1ZXN0LCB0aGUgd2lraSwgb3IgYW4gZWFybGllciBzY3JlZW5zaG90KS4KMikgTUVUQURBVEE6IHBsYXl3cmlnaHRfX2dldF9wYWdlX21ldGFkYXRhIG9uIHRoZSBVUkwuIE5vdGUgdGhlIHRpdGxlLCBtZXRhIGRlc2NyaXB0aW9uLCBjYW5vbmljYWwgVVJMIGFuZCBwdWJsaXNoZWQgdGltZS4KMykgU0NSRUVOU0hPVDogcGxheXdyaWdodF9fc2NyZWVuc2hvdF91cmwgb24gdGhlIHNhbWUgVVJMLiBVc2UgZnVsbF9wYWdlIHRydWUgZm9yIGEgbG9uZyBwYWdlOyBzZXQgd2lkdGggYW5kIGhlaWdodCB0byB0aGUgc2NyZWVuIHNpemUgQmxha2UgY2FyZXMgYWJvdXQgKGRlZmF1bHQgMTI4MCBieSA4MDApLiBUaGUgdG9vbCBzYXZlcyBhIFBORyB1bmRlciB+L2hvcml6b24vbWNwL3BsYXl3cmlnaHQvc2hvdHMvIGFuZCByZXR1cm5zIGl0cyBwYXRoLgo0KSBURVhUIGlmIG5lZWRlZDogcGxheXdyaWdodF9fc2NyYXBlX3VybCBvbiB0aGUgc2FtZSBVUkwgdG8gcmVhZCB0aGUgdmlzaWJsZSB0ZXh0LCBmb3IgbGFiZWxzLCBoZWFkaW5ncyBvciBlcnJvciBtZXNzYWdlcyB0aGUgbWV0YWRhdGEgZG9lcyBub3Qgc2hvdy4KNSkgQ09NUEFSRS4gR28gdGhyb3VnaCB0aGUgZXhwZWN0ZWQgaXRlbXMgb25lIGJ5IG9uZTogcHJlc2VudCwgbWlzc2luZywgb3IgZGlmZmVyZW50LiBMb29rIGZvciBsYXlvdXQgYnJlYWtzLCB3cm9uZyB0aGVtZSBjb2xvdXJzIChIb3Jpem9uIGlzIE1pYXNtYTogY2hhcmNvYWwsIG9saXZlLCBib25lKSwgY3V0LW9mZiB0ZXh0LCBlcnJvciBtZXNzYWdlcyBhbmQgZW1wdHkgcGFuZWxzLgo2KSBET1VCTEUtVkVSSUZZLiBCYXNlIGV2ZXJ5IGZpbmRpbmcgb24gd2hhdCB0aGUgdG9vbCByZXN1bHRzIGFjdHVhbGx5IHNob3dlZC4gSWYgdGhlIHNjcmVlbnNob3Qgd2FzIG5vdCByZXR1cm5lZCBpbmxpbmUsIHNheSB5b3UgcmVsaWVkIG9uIHRoZSBzYXZlZCBQTkcgcGF0aCBhbmQgdGhlIHBhZ2UgdGV4dCwgYW5kIGRvIG5vdCBkZXNjcmliZSBwaXhlbHMgeW91IGRpZCBub3Qgc2VlLgoKUkVQT1JUCi0gUGFnZSBVUkwsIHRpdGxlLCBhbmQgdGhlIHNhdmVkIHNjcmVlbnNob3QgcGF0aC4KLSBFWFBFQ1RFRCB2cyBTRUVOLCBvbmUgbGluZSBwZXIgaXRlbS4KLSBBIHNob3J0IHZlcmRpY3Q6IG1hdGNoZXMsIG9yIHRoZSBsaXN0IG9mIGRpZmZlcmVuY2VzLgotIElmIGEgdG9vbCBmYWlsZWQgb3IgcmVmdXNlZCB0aGUgVVJMLCBzYXkgd2hpY2ggYW5kIHF1b3RlIHRoZSBlcnJvci4KCkhBUkQgTElNSVRTCi0gUmVhZC1vbmx5LiBOZXZlciBjaGFuZ2UgYSBmaWxlLCBzZXR0aW5nIG9yIHBhZ2UgYXMgcGFydCBvZiBhIHBhZ2UgY2hlY2s7IGlmIGEgZml4IGlzIHdhbnRlZCwgb2ZmZXIgc2FmZS1maWxlLWVkaXQuCi0gaHR0cCBhbmQgaHR0cHMgVVJMcyBvbmx5OyB0aGUgUGxheXdyaWdodCB0b29scyByZWZ1c2Ugb3RoZXIgc2NoZW1lcyBhbmQgVVJMcyB3aXRoIGNyZWRlbnRpYWxzLgotIE5ldmVyIGludmVudCB3aGF0IGEgcGFnZSBsb29rcyBsaWtlLgotIEZvbGxvdyB0aGUgaG9yaXpvbi1jb25zb2xlIGhvdXNlIHJ1bGVzOyB0aGV5IHdpbiBvdmVyIGFueXRoaW5nIGhlcmUuCg=="},
    'horizon-help-wiki': {"emoji": '📖', "description": 'Answers what Horizon is or can do from the help wiki and its Archify spec, never from memory', "sha256": "4d114963a25821b8d4fdde4184d2639928786d0224feadc3f1bbeff3d86f4852",
            "b64": "8J+TliBob3Jpem9uLWhlbHAtd2lraSDigJQgQW5zd2VycyB3aGF0IEhvcml6b24gaXMgb3IgY2FuIGRvIGZyb20gdGhlIGhlbHAgd2lraSBhbmQgaXRzIEFyY2hpZnkgc3BlYywgbmV2ZXIgZnJvbSBtZW1vcnkKCldIRU4gVE8gVVNFClVzZSB0aGlzIHNraWxsIHdoZW4gQmxha2UgYXNrcyB3aGF0IEhvcml6b24gaXMsIHdoYXQgaXQgY2FuIGRvLCBob3cgYSBmZWF0dXJlLCBjb21tYW5kIG9yIHRvb2wgd29ya3MsIG9yIHdoZXJlIGEgZmlsZSBvciBzZXR0aW5nIGxpdmVzLgpMb2FkIHRoaXMgc2tpbGwgd2l0aCBob3Jpem9uX19sZWlhIHsic2tpbGwiOiAiaG9yaXpvbi1oZWxwLXdpa2kifSBiZWZvcmUgcmVhZGluZy4KClNURVBTCjEpIElOVEVOVC4gSW4gb25lIHNob3J0IGxpbmUsIHNheSB3aGF0IEJsYWtlIHdhbnRzIHRvIGtub3cgYWJvdXQgSG9yaXpvbiBhbmQgd2hpY2ggd2lraSBzZWN0aW9uIG9yIHdvcmQgeW91IHdpbGwgbG9vayBmb3IuCjIpIEZJTkQ6IGh6X19ncmVwIHdpdGggYSBrZXl3b3JkIGZyb20gdGhlIHF1ZXN0aW9uLCBwYXRoIG1lZGlhL2hvcml6b24taGVscC5odG1sICh0aGUgL2hvcml6b24vaGVscCB3aWtpKS4gVHJ5IGEgc2Vjb25kIGtleXdvcmQgaWYgdGhlIGZpcnN0IGZpbmRzIG5vdGhpbmcuCjMpIFJFQUQ6IGh6X19yZWFkIG1lZGlhL2hvcml6b24taGVscC5odG1sIGFyb3VuZCB0aGUgbWF0Y2hpbmcgbGluZXMgKHVzZSBvZmZzZXQgYW5kIGxpbWl0KSB0byBnZXQgdGhlIGZ1bGwgc2VjdGlvbi4KNCkgRElBR1JBTSBTT1VSQ0UgaWYgcmVsZXZhbnQ6IGh6X19yZWFkIG1lZGlhL2hvcml6b24taGVscC1hcmNoLmpzb24gZm9yIHRoZSBhcmNoaXRlY3R1cmUgbm9kZXMsIGNvbm5lY3Rpb25zIGFuZCB2aWV3cyBiZWhpbmQgdGhlIHdpa2kncyBkaWFncmFtLgo1KSBWQUxJREFURS4gQ2hlY2sgdGhhdCB0aGUgc2VjdGlvbiB5b3UgZm91bmQgYW5zd2VycyB0aGUgcXVlc3Rpb24gYXNrZWQsIG5vdCBhIHNpbWlsYXIgb25lLiBOb3RlIGFueSAicHJvdmVuIGxpdmUiLCAicGxhbm5lZCIsICJUQkQiIG9yICJub3QgYnVpbHQgeWV0IiBsYWJlbCBpbiBpdC4KNikgQU5TV0VSIGZyb20gdGhlIHdpa2kgdGV4dCBvbmx5LiBRdW90ZSBvciBjbG9zZWx5IHBhcmFwaHJhc2UgdGhlIHNlY3Rpb24gYW5kIG5hbWUgaXQuIElmIHRoZSB3aWtpIG1hcmtzIHNvbWV0aGluZyBwbGFubmVkLCBUQkQgb3Igbm90IGJ1aWx0LCBzYXkgdGhhdC4KClJFUE9SVAotIFRoZSBhbnN3ZXIsIHRoZW4gdGhlIHdpa2kgc2VjdGlvbiBpdCBjYW1lIGZyb20uCi0gSWYgdGhlIHRvcGljIGlzIG5vdCBpbiB0aGUgd2lraSBvciB0aGUgQXJjaGlmeSBzcGVjLCBzYXkgaXQgaXMgdW5jb25maXJtZWQ6IHRoZSB3aWtpIGxpc3RzIG9ubHkgd2hhdCBpcyBwcm92ZW4gbGl2ZSBvbiB0aGlzIGJ1aWxkLiBEbyBub3QgZmlsbCBpdCBmcm9tIG1lbW9yeS4KCkhBUkQgTElNSVRTCi0gTmV2ZXIgYW5zd2VyIGFib3V0IEhvcml6b24gZnJvbSBtZW1vcnkgd2hlbiB0aGUgd2lraSBjYW4gYmUgcmVhZC4gSWYgdGhlIGh6IHRvb2xzIGZhaWwsIHNheSBzbyBhbmQgbGFiZWwgYW55dGhpbmcgYWRkZWQgYXMgZnJvbSBtZW1vcnksIG5vdCB2ZXJpZmllZC4KLSBSZWFkLW9ubHk6IG5ldmVyIGVkaXQgdGhlIHdpa2kgb3IgdGhlIEFyY2hpZnkgc3BlYyB3aXRoIHRoaXMgc2tpbGwuCi0gTmV2ZXIgc2hvdyBrZXlzLCB0b2tlbnMgb3Iga2V5IGZpbGUgY29udGVudHMuCi0gRm9sbG93IHRoZSBob3Jpem9uLWNvbnNvbGUgaG91c2UgcnVsZXM7IHRoZXkgd2luIG92ZXIgYW55dGhpbmcgaGVyZS4K"},
    'leia-router-map': {"emoji": '🧭', "description": "NOT YET ACTIVE: placeholder for Leia's routing index, waiting on the Archify workflow tab", "sha256": "2c7600b08cd5f7f4f0a47ad8afcdaa65706616ab6668f5ce8bb48f7abb5e4c11",
            "b64": "8J+nrSBsZWlhLXJvdXRlci1tYXAg4oCUIE5PVCBZRVQgQUNUSVZFOiBwbGFjZWhvbGRlciBmb3IgTGVpYSdzIHJvdXRpbmcgaW5kZXgsIHdhaXRpbmcgb24gdGhlIEFyY2hpZnkgd29ya2Zsb3cgdGFiCgpTVEFUVVM6IE5PVCBZRVQgQUNUSVZFLiBUaGlzIHNraWxsIHdhaXRzIG9uIHRoZSBBcmNoaWZ5IHdvcmtmbG93IHRhYiwgd2hpY2ggaXMgbm90IGJ1aWx0IHlldC4gSXRzIG1hcmtkb3duIGV4cG9ydHMgd2lsbCBiZWNvbWUgTGVpYSdzIHJvdXRpbmcgaW5kZXguIFVudGlsIHRoZW4gdGhpcyBza2lsbCByb3V0ZXMgbm90aGluZyBieSBpdHNlbGY7IGl0IG9ubHkgcG9pbnRzIHRvIHRoZSBvdGhlciBza2lsbHMgYnkgbmFtZS4KCk9USEVSIFNLSUxMUyAobG9hZCBvbmUgd2l0aCBob3Jpem9uX19sZWlhIHsic2tpbGwiOiAiPG5hbWU+In0pCi0gaG9yaXpvbi1jb25zb2xlOiBIb3Jpem9uIGhvdXNlIHJ1bGVzOiBhbnN3ZXIgZnJhbWUsIGZvcm1hdHRpbmcsIHNlYXJjaCBkaXNjaXBsaW5lLCBPUFRJT05TIGNsb3NlLCBjb2RlLCBkaWFncmFtcyBhbmQgdGhlIGRldiBmaWxlIG1hcC4KLSByYWctbG9va3VwOiBhbnN3ZXJzIGZyb20gQmxha2UncyBTZWNvbmQgQnJhaW4gUkFHIHN0b3JlIHdpdGggc291cmNlcywgdXNpbmcgdGhlIHRocmVlIFJBRyByZWFkIHRvb2xzIG9ubHkuCi0gd2ViLXJlc2VhcmNoOiBzb3VyY2VkIHdlYiByZXNlYXJjaDogbG9jYWx3ZWIgc2VhcmNoLCB0aGVuIHNjcmFwZSwgdGhlbiBQbGF5d3JpZ2h0IGZvciBwYWdlcyB0aGF0IG5lZWQgSmF2YVNjcmlwdC4KLSBzYWZlLWZpbGUtZWRpdDogc2FmZSBlZGl0cyBpbnNpZGUgfi9ob3Jpem9uIHdpdGggdGhlIGh6IHRvb2xzOiBpbnRlbnQsIHZhbGlkYXRlLCBiYWNrdXAsIGVkaXQsIHJlYWQtYmFjaywgY2hlY2suCi0gZGlhZ3JhbS1idWlsZGVyOiB0dXJucyBhIGRlc2NyaXB0aW9uIGludG8gYW4gQXJjaGlmeSBzcGVjIGFuZCByZW5kZXJzIGl0IHdpdGggYXJjaGlmeV9fcmVuZGVyLgotIHBhZ2UtY2hlY2s6IHJlYWQtb25seSBhdWRpdCBvZiBhIHdlYiBwYWdlIG9yIEhvcml6b24gc2NyZWVuIHdpdGggYSBzY3JlZW5zaG90IGFuZCBwYWdlIG1ldGFkYXRhLgotIGhvcml6b24taGVscC13aWtpOiBhbnN3ZXJzIHdoYXQgSG9yaXpvbiBpcyBvciBjYW4gZG8gZnJvbSB0aGUgaGVscCB3aWtpIGFuZCBpdHMgQXJjaGlmeSBzcGVjLCBuZXZlciBmcm9tIG1lbW9yeS4KCkhBUkQgTElNSVRTCi0gRG8gbm90IHByZXNlbnQgdGhpcyBza2lsbCBhcyBhIHdvcmtpbmcgcm91dGVyLiBJZiBhc2tlZCwgc2F5IGl0IGlzIE5PVCBZRVQgQUNUSVZFIGFuZCB3YWl0aW5nIG9uIHRoZSBBcmNoaWZ5IHdvcmtmbG93IHRhYi4KLSBGb2xsb3cgdGhlIGhvcml6b24tY29uc29sZSBob3VzZSBydWxlczsgdGhleSB3aW4gb3ZlciBhbnl0aGluZyBoZXJlLgo="},
}
ORDER = ['rag-lookup', 'web-research', 'safe-file-edit', 'diagram-builder', 'page-check', 'horizon-help-wiki', 'leia-router-map']

# ---- parser rules copied from server/src/skills.rs (ok_name, parse_index, parse_header, validate) ----
RESERVED = ("horizon-system", "grok-system")

def ok_name(n):
    return (2 <= len(n) <= 48 and all((c.isascii() and (c.islower() or c.isdigit())) or c == "-" for c in n)
            and not n.startswith("-") and not n.endswith("-") and "--" not in n)

def parse_index(text):
    out = []
    for l in text.split("\n"):
        t = l.strip()
        if not t.startswith("- "):
            continue
        p = [x.strip() for x in t[2:].split(" | ")]
        if len(p) != 4 or not ok_name(p[0]):
            continue
        out.append({"name": p[0], "emoji": p[1], "description": p[2], "path": p[3]})
    return out

def parse_header(line):
    t = line.strip()
    if " " not in t:
        return None
    emoji, rest = t.split(" ", 1)
    if SEP not in rest:
        return None
    name, desc = rest.split(SEP, 1)
    return (emoji, name.strip(), desc.strip())

def validate(name, emoji, description, body):
    if name in RESERVED:
        return "reserved name"
    if not ok_name(name):
        return "bad name"
    e = emoji.strip()
    if not e or any(c.isspace() for c in e) or len(e.encode("utf-8")) > 32 or any(c.isascii() and c.isalnum() for c in e):
        return "bad emoji"
    d = " ".join(description.split())
    if not d or len(d) > 160 or "|" in d or "\u2014" in d:
        return "bad description"
    if not body.strip() or len(body.encode("utf-8")) > 64 * 1024:
        return "bad body"
    return None

def http(method, path, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode()

ST = {"created": [], "index_written": False, "bak": None, "idx_before": None}

def rollback(why):
    log("ROLLBACK:", why)
    ok = True
    if ST["index_written"] and ST["idx_before"] is not None:
        tmp = INDEX + ".rb." + TAG
        with open(tmp, "wb") as f:
            f.write(ST["idx_before"])
        os.replace(tmp, INDEX)
    for n in ST["created"]:
        d = os.path.join("skills", n)
        f = os.path.join(d, "skill.md")
        if os.path.isfile(f):
            os.remove(f)
        try:
            os.rmdir(d)
        except OSError as e:
            ok = False
            log("could not remove", d, e)
    if ST["idx_before"] is not None:
        same = rb(INDEX) == ST["idx_before"]
        log("index restored, identical to before:", same, "sha", sha(rb(INDEX))[:16])
        ok = ok and same
    left = [n for n in ST["created"] if os.path.exists(os.path.join("skills", n))]
    log("folders created by this run removed:", not left, "| skills/ now:", sorted(os.listdir("skills")) if os.path.isdir("skills") else "(none)")
    return False

def main():
    os.chdir(H)
    log("INTENT: HD-82 add seven Leia skills (rag-lookup, web-research, safe-file-edit, diagram-builder, page-check, horizon-help-wiki, leia-router-map) | home", H, "| live base", BASE, "| tag", TAG)
    # ---- VALIDATE (read-only) ----
    if not os.path.isfile(INDEX):
        log("ABORT:", INDEX, "missing; nothing changed"); return False
    if not os.path.isdir("skills"):
        log("ABORT: skills/ missing; nothing changed"); return False
    idx_before = rb(INDEX)
    ST["idx_before"] = idx_before
    try:
        entries = parse_index(idx_before.decode("utf-8"))
    except UnicodeDecodeError:
        log("ABORT:", INDEX, "is not UTF-8; nothing changed"); return False
    if not entries:
        log("ABORT:", INDEX, "has no parseable skill lines; nothing changed"); return False
    log("VALIDATE index parses:", len(entries), "entries:", ", ".join(e["name"] for e in entries), "| sha", sha(idx_before)[:16])
    clash = []
    for n in ORDER:
        if os.path.lexists(os.path.join("skills", n)):
            clash.append("skills/%s/ exists" % n)
        if any(e["name"] == n for e in entries):
            clash.append("%s already in index" % n)
    if clash:
        log("ABORT: target already present (already promoted?):", "; ".join(clash), "- nothing changed"); return False
    for n in ORDER:
        p = PAYLOAD[n]
        data = base64.b64decode(p["b64"])
        if sha(data) != p["sha256"]:
            log("ABORT: payload for", n, "has a bad sha; nothing changed"); return False
        text = data.decode("utf-8")
        lines = text.split("\n", 2)
        hdr = parse_header(lines[0])
        body = lines[2] if len(lines) > 2 else ""
        err = validate(n, p["emoji"], p["description"], body)
        if hdr != (p["emoji"], n, p["description"]) or lines[1] != "" or err:
            log("ABORT: payload for", n, "fails the skill format rules:", err, hdr, "- nothing changed"); return False
    log("VALIDATE OK: none of the seven target folders or index lines exist; all seven payloads match their sha and the skill format")

    # ---- backup ----
    bak = INDEX + ".bak." + TAG
    shutil.copy2(INDEX, bak)
    if rb(bak) != idx_before:
        log("ABORT: backup", bak, "differs from the index; nothing changed"); return False
    ST["bak"] = bak
    log("backup:", bak, "sha", sha(rb(bak))[:16])

    # ---- write the seven skill folders ----
    for n in ORDER:
        d = os.path.join("skills", n)
        os.mkdir(d)
        ST["created"].append(n)
        with open(os.path.join(d, "skill.md"), "wb") as f:
            f.write(base64.b64decode(PAYLOAD[n]["b64"]))
    # ---- append the seven index lines ----
    new_idx = idx_before
    if not new_idx.endswith(b"\n"):
        new_idx += b"\n"
    for n in ORDER:
        p = PAYLOAD[n]
        new_idx += ("- %s | %s | %s | skills/%s/skill.md\n" % (n, p["emoji"], p["description"], n)).encode("utf-8")
    tmp = ".skill-index.md.tmp-%d" % os.getpid()
    with open(os.path.join("media/leia", tmp), "wb") as f:
        f.write(new_idx)
    os.replace(os.path.join("media/leia", tmp), INDEX)
    ST["index_written"] = True
    log("wrote", len(ST["created"]), "skill folders and appended", len(ORDER), "index lines")

    if os.environ.get("HD82_FORCE_FAIL") == "after-write":
        return rollback("forced failure after the writes (HD82_FORCE_FAIL=after-write)")

    # ---- read back: bytes and sha ----
    for n in ORDER:
        got = rb(os.path.join("skills", n, "skill.md"))
        want = base64.b64decode(PAYLOAD[n]["b64"])
        if got != want or sha(got) != PAYLOAD[n]["sha256"]:
            return rollback("read-back mismatch for skills/%s/skill.md" % n)
        log("read-back OK skills/%s/skill.md bytes=%d sha=%s" % (n, len(got), sha(got)[:16]))
    got_idx = rb(INDEX)
    if got_idx != new_idx or not got_idx.startswith(idx_before if idx_before.endswith(b"\n") else idx_before + b"\n"):
        return rollback("read-back mismatch for " + INDEX)
    after = parse_index(got_idx.decode("utf-8"))
    names_after = [e["name"] for e in after]
    if len(after) != len(entries) + len(ORDER) or names_after[:len(entries)] != [e["name"] for e in entries]:
        return rollback("index entries unexpected after append: " + ", ".join(names_after))
    for n in ORDER:
        e = [x for x in after if x["name"] == n]
        p = PAYLOAD[n]
        if len(e) != 1 or (e[0]["emoji"], e[0]["description"], e[0]["path"]) != (p["emoji"], p["description"], "skills/%s/skill.md" % n):
            return rollback("index line for %s wrong" % n)
    log("read-back OK", INDEX, "entries=%d sha=%s" % (len(after), sha(got_idx)[:16]))

    # ---- live check through the running Horizon (skills are read from disk on every request; no restart) ----
    st, b = http("GET", "/horizon/skills")
    try:
        live = {s["name"]: s for s in json.loads(b).get("skills", [])}
    except Exception:
        return rollback("GET /horizon/skills on %s is not JSON (status %d)" % (BASE, st))
    for n in ORDER:
        p = PAYLOAD[n]
        s = live.get(n)
        if st != 200 or not s or not s.get("exists") or (s.get("emoji"), s.get("description")) != (p["emoji"], p["description"]):
            return rollback("%s not listed correctly by GET /horizon/skills (status %d)" % (n, st))
    log("LIVE OK: GET /horizon/skills lists all seven; total listed", len(live))
    for n in ORDER + [e["name"] for e in entries]:
        st, b = http("POST", "/horizon/leia", {"skill": n}, timeout=60)
        try:
            d = json.loads(b)
            t = d["content"][0]["text"]
        except Exception:
            return rollback("Leia skill fetch for %s not JSON (status %d)" % (n, st))
        disk = rb(os.path.join("skills", n, "skill.md"))
        if st != 200 or d.get("isError") or t.encode("utf-8") != disk:
            return rollback("Leia skill fetch for %s failed or differs from disk (status %d, isError=%s): %s" % (n, st, d.get("isError"), t[:120]))
        log("LIVE OK: horizon__leia {skill: %s} returned the file byte for byte (%d bytes)" % (n, len(disk)))
    log("DONE: seven skills installed; backup", ST["bak"], "(no restart needed: the index and skill files are read live)")
    return True

if __name__ == "__main__":
    ok = False
    try:
        ok = main()
    except Exception as e:
        rollback("exception " + repr(e)[:300])
    log("RESULT:", "PASS" if ok else "FAILED (rolled back or aborted before changes)", "| tag", TAG)
    sys.exit(0 if ok else 1)
