/** So khớp mềm exact_quote với text trang: bỏ hoa/thường và khoảng trắng thừa. */
export function norm(s: string): string {
  return s.normalize('NFC').toLowerCase().replace(/\s+/g, ' ').trim()
}

export function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
}

/**
 * Một mẩu text của lớp chữ PDF có thuộc quote không.
 * shortcut: so khớp theo từng mẩu (không ghép xuyên mẩu), mẩu < 4 ký tự bỏ qua để tránh tô nhầm; đủ cho trích dẫn cụm câu.
 */
export function inQuote(item: string, quote: string): boolean {
  const i = norm(item)
  if (!i || !quote) return false
  const q = norm(quote)
  return (i.length >= 4 || i === q) && (q.includes(i) || i.includes(q))
}

/** Tách text thành các đoạn [thường, tô sáng, thường] theo vị trí quote (dùng cho panel OCR). */
export function splitByQuote(text: string, quote: string): [string, string, string] | null {
  if (!quote) return null
  const idx = text.toLowerCase().indexOf(quote.toLowerCase())
  if (idx >= 0) return [text.slice(0, idx), text.slice(idx, idx + quote.length), text.slice(idx + quote.length)]
  // khoảng trắng khác nhau: dựng regex từ các từ của quote
  const words = quote.trim().split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (!words.length) return null
  const m = new RegExp(words.join('\\s+'), 'i').exec(text)
  return m ? [text.slice(0, m.index), m[0], text.slice(m.index + m[0].length)] : null
}
