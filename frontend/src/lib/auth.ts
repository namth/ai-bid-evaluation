import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type S } from './api/client'

export const ME_KEY = ['me'] as const

export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async (): Promise<S['MeOut'] | null> => {
      try {
        return await unwrap(api.GET('/api/v1/auth/me'))
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null
        throw e
      }
    },
    staleTime: 5 * 60_000,
  })
}

/** Người dùng chắc chắn đã đăng nhập (dùng bên trong <RequireAuth>). */
export function useUser(): S['MeOut'] {
  const { data } = useMe()
  if (!data) throw new Error('useUser ngoài RequireAuth')
  return data
}
