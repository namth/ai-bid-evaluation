import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from './api/client'

export function usePackage(id: string, poll = false) {
  return useQuery({
    queryKey: ['package', id],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}', { params: { path: { package_id: id } } })),
    refetchInterval: poll ? 5000 : false,
    enabled: !!id,
  })
}

export function useDocuments(id: string, poll = false) {
  return useQuery({
    queryKey: ['documents', id],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/documents', { params: { path: { package_id: id } } })),
    refetchInterval: poll ? 5000 : false,
  })
}

export function useCriteriaSet(id: string | null | undefined) {
  return useQuery({
    queryKey: ['criteria-set', id],
    queryFn: () => unwrap(api.GET('/api/v1/criteria-sets/{set_id}', { params: { path: { set_id: id! } } })),
    enabled: !!id,
  })
}
