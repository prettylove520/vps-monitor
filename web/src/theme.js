// Theme preference: follow the system, or force light / dark. Stored per browser.
import { ref } from 'vue'

const KEY = 'vpswatch-theme'
const media = matchMedia('(prefers-color-scheme: dark)')

function read() {
  try {
    const v = localStorage.getItem(KEY)
    return v === 'light' || v === 'dark' ? v : 'auto'
  } catch {
    return 'auto'
  }
}

export const theme = ref(read())

function apply() {
  const dark = theme.value === 'dark' || (theme.value === 'auto' && media.matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
}

export function setTheme(value) {
  theme.value = value
  try {
    if (value === 'auto') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, value)
  } catch {
    // private mode: the choice lasts until reload
  }
  apply()
}

media.addEventListener('change', apply)
apply()
