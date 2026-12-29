import { expect, test } from '@playwright/test'

// Giá trị test giả của compose test, không phải bí mật (khớp lệnh bootstrap_admin trong docs/15)
const EMAIL = process.env.E2E_ADMIN_EMAIL ?? 'admin@example.test'
const PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? 'e2e-test-password-123'

test('đăng nhập sai báo lỗi chung, đúng thì vào danh sách gói', async ({ page }) => {
  await page.goto('/packages')
  await expect(page).toHaveURL(/\/login/)
  await page.getByLabel('Email').fill(EMAIL)
  await page.getByLabel('Mật khẩu').fill('sai-mat-khau-123')
  await page.getByRole('button', { name: 'Đăng nhập' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByLabel('Mật khẩu').fill(PASSWORD)
  await page.getByRole('button', { name: 'Đăng nhập' }).click()
  await expect(page.getByRole('heading', { name: 'Gói thầu' })).toBeVisible()
})

test('tạo gói thầu rồi thêm nhà thầu', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Email').fill(EMAIL)
  await page.getByLabel('Mật khẩu').fill(PASSWORD)
  await page.getByRole('button', { name: 'Đăng nhập' }).click()
  const code = `E2E-${Date.now()}`
  await page.goto('/packages/new')
  await page.getByLabel('Mã gói thầu').fill(code)
  await page.getByLabel('Tên gói thầu').fill('Gói thử nghiệm E2E')
  await page.getByLabel('Ngày đóng thầu').fill('2027-01-15')
  await page.getByRole('button', { name: 'Tạo gói thầu' }).click()
  await expect(page.getByRole('heading', { name: new RegExp(code) })).toBeVisible()
  await page.getByRole('button', { name: 'Thêm nhà thầu' }).first().click()
  await page.getByLabel('Tên nhà thầu').fill('Công ty Thử Nghiệm')
  await page.getByLabel(/Giá dự thầu/).fill('1.234.567.890')
  await page.getByRole('button', { name: 'Lưu' }).click()
  await expect(page.getByText('Công ty Thử Nghiệm')).toBeVisible()
  await expect(page.getByText('1.234.567.890 ₫')).toBeVisible()
})
