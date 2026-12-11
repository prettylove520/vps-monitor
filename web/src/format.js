export const STOCK = { in_stock: '有货', out_of_stock: '缺货', unknown: '未知' }
export const STATUS = { pending: '等待检查', ok: '正常', error: '检查异常', blocked: '访问受限' }
export const CHANGE = { restock: '补货', soldout: '售罄', new: '新上架', removed: '下架', price: '价格变动' }
export const EVENT_KIND = {
  restock: '补货提醒',
  order: '锁单结果',
  site_error: '监控异常',
  site_recovered: '监控恢复',
  test: '测试',
}
export const OUTBOX = { pending: '待发送', sent: '已送达', failed: '发送失败', expired: '已过期' }
export const ORDER = { pending: '进行中', locked: '已锁单', failed: '失败', tested: '试运行' }

export function ago(t, now) {
  if (!t) return '从未'
  const s = Math.max(0, now - t)
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  return `${Math.floor(s / 86400)} 天前`
}

export function until(t, now) {
  const s = t - now
  if (s <= 0) return '即将检查'
  if (s < 60) return `${Math.ceil(s)} 秒后`
  if (s < 3600) return `${Math.ceil(s / 60)} 分钟后`
  return `${(s / 3600).toFixed(1)} 小时后`
}

export function price(p) {
  const first = p?.prices?.[0]
  if (!first) return ''
  return [first.amount, first.currency, first.cycle && `/ ${first.cycle}`].filter(Boolean).join(' ')
}

export function datetime(t) {
  return new Date(t * 1000).toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function host(url) {
  try {
    return new URL(url).hostname
  } catch {
    return ''
  }
}

/** Host shown for a site, taken from whichever URL option its provider uses. */
export function siteHost(site) {
  const o = site.options || {}
  return host(o.base_url || o.url || '')
}
