import { zodResolver } from '@hookform/resolvers/zod'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Navigate, useNavigate, useSearchParams } from 'react-router'
import { z } from 'zod'
import { Button, Field, Input } from '@/components/ui'
import { api, ApiError, unwrap } from '@/lib/api/client'
import { ME_KEY, useMe } from '@/lib/auth'

const schema = z.object({
  email: z.string().trim().min(1, 'Nhập email').max(255).email('Email không hợp lệ'),
  password: z.string().min(1, 'Nhập mật khẩu'),
})
type Form = z.infer<typeof schema>

/** Chỉ cho chuyển tiếp trong cùng ứng dụng (chặn open redirect). */
function safeNext(v: string | null) {
  return v && v.startsWith('/') && !v.startsWith('//') ? v : '/packages'
}

export function LoginPage() {
  const { data: me } = useMe()
  const [params] = useSearchParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [formError, setFormError] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<Form>({ resolver: zodResolver(schema) })

  if (me) return <Navigate to={safeNext(params.get('next'))} replace />

  async function onSubmit(v: Form) {
    setFormError(null)
    try {
      const user = await unwrap(api.POST('/api/v1/auth/login', { body: v }))
      qc.setQueryData(ME_KEY, user)
      nav(safeNext(params.get('next')), { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.code === 'RATE_LIMITED') {
        const s = Number(e.details?.retry_after_s ?? 0)
        setFormError(`${e.message}${s ? ` (thử lại sau ${Math.ceil(s / 60)} phút)` : ''}`)
      } else if (e instanceof ApiError && e.status < 500) {
        setFormError('Email hoặc mật khẩu không đúng')
      } else {
        setFormError('Không kết nối được máy chủ, vui lòng thử lại')
      }
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-100 p-4">
      <form onSubmit={handleSubmit(onSubmit)} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm" noValidate>
        <div>
          <h1 className="text-xl font-semibold">Đăng nhập</h1>
          <p className="text-sm text-slate-500">Hệ thống đánh giá E-HSDT bằng AI</p>
        </div>
        {formError && (
          <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
            {formError}
          </p>
        )}
        <Field label="Email" htmlFor="email" error={formState.errors.email?.message}>
          <Input id="email" type="email" autoComplete="username" autoFocus aria-invalid={!!formState.errors.email} {...register('email')} />
        </Field>
        <Field label="Mật khẩu" htmlFor="password" error={formState.errors.password?.message}>
          <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!formState.errors.password} {...register('password')} />
        </Field>
        <Button type="submit" className="w-full" loading={formState.isSubmitting}>
          Đăng nhập
        </Button>
      </form>
    </div>
  )
}
