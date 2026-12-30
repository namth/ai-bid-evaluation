import { describe, expect, it } from 'vitest'
import { formatVnd, parseVnd } from './format'

describe('tiền VND', () => {
  it('định dạng chuỗi số nguyên lớn không qua float', () => {
    expect(formatVnd('12345678901234567890')).toBe('12.345.678.901.234.567.890 ₫')
    expect(formatVnd(0)).toBe('0 ₫')
    expect(formatVnd(null)).toBe('—')
  })
  it('parse dạng 1.234.567', () => {
    expect(parseVnd('1.234.567')).toBe(1234567)
    expect(parseVnd('1234567')).toBe(1234567)
    expect(parseVnd('')).toBeNull()
    expect(parseVnd('1,5')).toBeUndefined()
    expect(parseVnd('1.23')).toBeUndefined()
    expect(parseVnd('-5')).toBeUndefined()
    expect(parseVnd('99999999999999999')).toBeUndefined()
  })
})
