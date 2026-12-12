/** Helpers for forms generated from the backend's JSON Schema (pydantic). */

export function resolve(schema, node) {
  if (node?.$ref) return schema.$defs?.[node.$ref.split('/').pop()] || {}
  return node || {}
}

export function fieldsOf(schema, node = schema) {
  const required = new Set(node.required || [])
  return Object.entries(node.properties || {}).map(([name, prop]) => {
    const p = resolve(schema, prop)
    const items = p.items ? resolve(schema, p.items) : null
    let kind = 'text'
    if (p.type === 'integer' || p.type === 'number') kind = 'number'
    else if (p.type === 'boolean') kind = 'bool'
    else if (p.type === 'array' && items?.type === 'object') kind = 'rows'
    else if (p.type === 'array') kind = 'lines'
    return { name, prop: p, items, kind, required: required.has(name), label: p.title || name, hint: p.description || '' }
  })
}

export function initial(schema, node = schema) {
  const value = {}
  for (const f of fieldsOf(schema, node)) {
    if (f.prop.default !== undefined) value[f.name] = JSON.parse(JSON.stringify(f.prop.default)) // defaults sit in reactive state; structuredClone rejects proxies
    else if (f.kind === 'bool') value[f.name] = false
    else if (f.kind === 'rows') value[f.name] = (f.prop.minItems || 0) > 0 ? [initial(schema, f.items)] : []
    else if (f.kind === 'lines') value[f.name] = []
    else value[f.name] = ''
  }
  return value
}

/** Drop empty optional values so server-side defaults apply. */
export function clean(value) {
  if (Array.isArray(value)) return value.map(clean)
  if (value && typeof value === 'object') {
    const out = {}
    for (const [k, v] of Object.entries(value)) {
      if (v === '' || v === null || v === undefined) continue
      out[k] = clean(typeof v === 'string' ? v.trim() : v)
    }
    return out
  }
  return value
}
