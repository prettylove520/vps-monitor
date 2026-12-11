import { ref } from 'vue'

function parse() {
  const [page = 'overview', id] = location.hash.replace(/^#\/?/, '').split('/')
  return { page: page || 'overview', id: id ? Number(id) : null }
}

export const route = ref(parse())
window.addEventListener('hashchange', () => {
  route.value = parse()
  window.scrollTo({ top: 0 })
})
export const go = (path) => (location.hash = '#/' + path)
