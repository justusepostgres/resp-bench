// Before the first paint: the theme (shared with the Starlight docs of the sister projects) and the track in the URL.
{
  const root = document.documentElement, night = matchMedia('(prefers-color-scheme: dark)')
  const apply = () => {
    let t = null
    try { t = localStorage.getItem('starlight-theme') } catch {}
    root.dataset.theme = t === 'light' || t === 'dark' ? t : night.matches ? 'dark' : 'light'
    dispatchEvent(new Event('themechange'))
  }
  apply()
  night.addEventListener('change', apply)
  addEventListener('storage', apply)
}
