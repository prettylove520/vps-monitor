// Runs before the app so the first paint already has the right theme (CSP forbids inline scripts).
;(function () {
  var pref = 'auto'
  try {
    pref = localStorage.getItem('vpswatch-theme') || 'auto'
  } catch (e) {}
  var dark = pref === 'dark' || (pref !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
})()
