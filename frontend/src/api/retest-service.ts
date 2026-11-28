/** 复验取样：与后端 retest 路由返回结构保持一致。 */
import { request } from './client'
import type { ActionResult, EntryRow } from '@/data/types'

export type RetestOrderEntry = EntryRow & Record<string, any>

export type RetestCandidate = {
  test: EntryRow
  source_sample: EntryRow | null
  source_borehole: EntryRow | null
  sealed_remaining: number
  can_use_original: boolean
}

export type RetestCandidateResult = {
  project: string
  method: string
  items: RetestCandidate[]
  total: number
}

export type RetestLedgerItem = {
  order: RetestOrderEntry
  source_sample: EntryRow | null
  source_borehole: EntryRow | null
  original_test: EntryRow | null
  retest_test: EntryRow | null
  supplement_sample: EntryRow | null
  sealed_remaining: number
  original_result_preserved: boolean
}

export type RetestLedgerResult = {
  items: RetestLedgerItem[]
  total: number
  waiting_for_original: number
  needs_resample: number
  sealed_used: number
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const detail = await response.text()
    throw new Error(detail || `接口返回 ${response.status}，数据未更新`)
  }
  return (await response.json()) as T
}

export async function listRetestCandidates(
  project: string,
  method: string,
): Promise<RetestCandidateResult> {
  const query = new URLSearchParams({ project, method }).toString()
  return readJson<RetestCandidateResult>(await request(`/api/retest-candidates?${query}`))
}

export async function listRetestOrders(
  filters: Record<string, string> = {},
): Promise<RetestLedgerResult> {
  const query = new URLSearchParams(filters).toString()
  return readJson<RetestLedgerResult>(await request(`/api/retest-sample-orders?${query}`))
}

export async function createRetestOrder(
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request('/api/retest_sample_order', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return (await response.json()) as ActionResult
}

export async function runRetestAction(
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/retest_sample_order/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return (await response.json()) as ActionResult
}
