// Horizon first-load seeding. Runs before Alpine. Local copy only.
(function () {
  try {
    localStorage.setItem('omlx_chat_api_key', 'horizon-local');
    if (!localStorage.getItem('omlx-chat-theme')) localStorage.setItem('omlx-chat-theme', 'dark');
    var x = new XMLHttpRequest();
    x.open('GET', '/horizon/system-prompt', false);
    x.send();
    if (x.status === 200 && x.responseText) {
      var p = x.responseText, h = 0;
      for (var i = 0; i < p.length; i++) h = (h * 31 + p.charCodeAt(i)) | 0;
      var tag = p.length + ':' + h;
      if (localStorage.getItem('horizon-prompt-seed') !== tag) {
        var profiles = [];
        try { profiles = JSON.parse(localStorage.getItem('omlx_chat_prompt_profiles') || '[]'); } catch (e) {}
        profiles = profiles.filter(function (q) { return q.name !== 'System Default'; });
        profiles.unshift({ name: 'System Default', content: p });
        localStorage.setItem('omlx_chat_prompt_profiles', JSON.stringify(profiles));
        localStorage.removeItem('omlx_chat_system_prompt');
        localStorage.setItem('horizon-prompt-seed', tag);
      }
    }
  } catch (e) { console.warn('horizon seed failed', e); }
})();
