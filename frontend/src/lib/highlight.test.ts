import { describe, expect, it } from 'vitest'
import { escapeHtml, inQuote, splitByQuote } from './highlight'

describe('tô sáng trích dẫn', () => {
  it('khớp mẩu chữ thuộc quote, bỏ qua mẩu quá ngắn', () => {
    expect(inQuote('Giá dự thầu', 'giá  dự thầu là 1.000.000 đồng')).toBe(true)
    expect(inQuote('là', 'giá dự thầu là 1.000.000 đồng')).toBe(false)
    expect(inQuote('khác hẳn', 'giá dự thầu')).toBe(false)
  })
  it('tách text OCR theo quote kể cả khác khoảng trắng', () => {
    expect(splitByQuote('A b\n c D', 'b c')).toEqual(['A ', 'b\n c', ' D'])
    expect(splitByQuote('abc', 'xyz')).toBeNull()
  })
  it('escape HTML trước khi chèn vào lớp chữ', () => {
    expect(escapeHtml('<img onerror=x>')).toBe('&lt;img onerror=x&gt;')
  })
})
