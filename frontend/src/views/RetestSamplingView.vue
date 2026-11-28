<template>
  <section class="page retest-page">
    <header class="page-head">
      <div>
        <h2>复验取样</h2>
        <p class="page-desc">
          试验员按项目和试验方法筛出已报告试验，发起复验取样单；土样保管员凭单办理原样取用。
          最后一份封存样只能被一张有效复验申请耗用，没领到原样的单子按回执补采后继续试验。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="retest-refresh" type="button" @click="reloadLedger">
          刷新台账
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">待领取</span>
        <strong class="stat-value" data-testid="stat-waiting">{{ ledger?.waiting_for_original ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待补采</span>
        <strong class="stat-value" data-testid="stat-resample">{{ ledger?.needs_resample ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已发原样/已续办</span>
        <strong class="stat-value" data-testid="stat-used">{{ ledger?.sealed_used ?? 0 }}</strong>
      </article>
    </div>

    <form class="analysis-form" @submit.prevent="searchCandidates">
      <label>
        项目编号
        <input v-model="candidateQuery.project" data-testid="candidate-project" placeholder="如 PROJ-0001" />
      </label>
      <label>
        试验方法
        <input v-model="candidateQuery.method" data-testid="candidate-method" placeholder="如 GB/T 50123" />
      </label>
      <button class="btn primary" data-testid="candidate-search" type="submit">筛选可复验试验</button>
    </form>

    <p v-if="candidateError" class="error-text">{{ candidateError }}</p>
    <table v-if="candidates.length" class="data-table" data-testid="candidate-table">
      <thead>
        <tr>
          <th>原试验编号</th><th>样品编号</th><th>原取样钻孔</th><th>所属项目</th>
          <th>试验项目</th><th>试验结果</th><th>封存份数</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in candidates" :key="String(item.test.id)">
          <td>{{ item.test['试验编号'] }}</td>
          <td>{{ item.test['样品编号'] }}</td>
          <td>{{ item.test['取样钻孔'] }}</td>
          <td>{{ item.test['所属项目'] }}</td>
          <td>{{ item.test['试验项目'] }}</td>
          <td class="result-cell">{{ item.test['试验结果'] }}</td>
          <td>{{ item.sealed_remaining }}</td>
          <td>
            <button
              class="link"
              type="button"
              :data-testid="`apply-${item.test['试验编号']}`"
              @click="startApply(item)"
            >
              发起复验取样单
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <p v-else-if="searched && !candidateError" class="empty-state">该项目和试验方法下没有可复验的已报告试验</p>

    <h3 class="section-title">复验取样台账</h3>
    <p v-if="ledgerError" class="error-text">{{ ledgerError }}</p>
    <table class="data-table" data-testid="retest-ledger">
      <thead>
        <tr>
          <th>复验单号</th><th>申请用途</th><th>样品/钻孔</th><th>原试验</th>
          <th>状态</th><th>收样试验单</th><th>补采样品</th><th>保管员说明</th><th>办理</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="item in ledger?.items ?? []"
          :key="String(item.order.id)"
          :data-testid="`order-${item.order['复验单号']}`"
          :data-status="String(item.order.status)"
        >
          <td>{{ item.order['复验单号'] }}<br /><small>{{ item.order['申请人'] }} · {{ item.order['申请日期'] }}</small></td>
          <td>{{ item.order['申请用途'] }}</td>
          <td>{{ item.order['样品编号'] }}<br /><small>{{ item.order['取样钻孔'] }} · 剩 {{ item.sealed_remaining }} 份</small></td>
          <td>
            {{ item.order['原试验编号'] }}<br />
            <small>{{ item.order['试验项目'] }} / {{ item.order['试验方法'] }}</small>
            <small class="preserved" :class="{ bad: !item.original_result_preserved }">
              原结果{{ item.original_result_preserved ? '已保留' : '不一致' }}
            </small>
          </td>
          <td>{{ item.order.status }}</td>
          <td>{{ item.order['收样试验编号'] || '—' }}</td>
          <td>{{ item.order['补采样品编号'] || '—' }}</td>
          <td class="reason-cell">{{ item.order['领取说明'] }}</td>
          <td class="row-actions">
            <button
              v-for="action in actionsFor(item.order)"
              :key="action"
              class="link"
              type="button"
              :data-testid="`order-action-${item.order['复验单号']}-${action}`"
              @click="runAction(item.order, action)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!(ledger?.items ?? []).length">
          <td colspan="9" class="empty-state">暂无复验取样单</td>
        </tr>
      </tbody>
    </table>

    <div v-if="applying" class="modal-backdrop" data-testid="retest-apply-modal">
      <form class="modal" @submit.prevent="submitApply">
        <h3>发起复验取样单</h3>
        <p class="page-desc">
          原试验 {{ applyValues['原试验编号'] }}（{{ applyValues['试验项目'] }}）取自
          {{ applyValues['取样钻孔'] }} 的样品 {{ applyValues['样品编号'] }}。
          复验只新建试验单，原试验的试验日期和结果保持不变。
        </p>
        <label class="create-field">
          <span>复验单号</span>
          <input v-model="applyValues['复验单号']" data-testid="apply-order-no" required />
        </label>
        <label class="create-field">
          <span>申请用途</span>
          <select v-model="applyValues['申请用途']" data-testid="apply-purpose">
            <option value="室内试验重做">室内试验重做</option>
            <option value="质量复验">质量复验</option>
          </select>
        </label>
        <label class="create-field">
          <span>申请人</span>
          <input v-model="applyValues['申请人']" data-testid="apply-applicant" required />
        </label>
        <label class="create-field">
          <span>备注说明</span>
          <input v-model="applyValues['备注说明']" data-testid="apply-remark" />
        </label>
        <p v-if="applyError" class="error-text" data-testid="apply-error">{{ applyError }}</p>
        <p v-if="applyMessage" class="ok-text" data-testid="apply-message">{{ applyMessage }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="applying = false">关闭</button>
          <button class="btn primary" data-testid="apply-submit" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '提交申请' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  createRetestOrder,
  listRetestCandidates,
  listRetestOrders,
  runRetestAction,
} from '@/api/retest-service'
import type { RetestCandidate, RetestLedgerItem, RetestLedgerResult } from '@/api/retest-service'

const candidateQuery = ref({ project: 'PROJ-0001', method: 'GB/T 50123' })
const candidates = ref<RetestCandidate[]>([])
const candidateError = ref('')
const searched = ref(false)

const ledger = ref<RetestLedgerResult | null>(null)
const ledgerError = ref('')

const applying = ref(false)
const submitting = ref(false)
const applyError = ref('')
const applyMessage = ref('')
const applyValues = ref<Record<string, string>>({})

function actionsFor(order: RetestLedgerItem['order']): string[] {
  switch (order.status) {
    case '待领取':
      return ['送检登记']
    case '待补采':
      return ['补采登记']
    case '已补采':
      return ['开始试验']
    case '已领取原样':
      return ['开始试验']
    case '试验中':
      return ['完成复验']
    default:
      return []
  }
}

async function searchCandidates() {
  candidateError.value = ''
  searched.value = true
  try {
    const result = await listRetestCandidates(
      candidateQuery.value.project.trim(),
      candidateQuery.value.method.trim(),
    )
    candidates.value = result.items
  } catch (error) {
    candidateError.value = error instanceof Error ? error.message : '筛选失败'
    candidates.value = []
  }
}

function startApply(item: RetestCandidate) {
  applyError.value = ''
  applyMessage.value = ''
  applyValues.value = {
    复验单号: `FY-${item.test['试验编号']}-${Math.floor(Math.random() * 900 + 100)}`,
    所属项目: String(item.test['所属项目'] ?? ''),
    取样钻孔: String(item.test['取样钻孔'] ?? ''),
    样品编号: String(item.test['样品编号'] ?? ''),
    原试验编号: String(item.test['试验编号'] ?? ''),
    试验项目: String(item.test['试验项目'] ?? ''),
    试验方法: String(item.test['试验方法'] ?? ''),
    申请用途: '质量复验',
    申请人: '质检部',
    备注说明: '',
  }
  applying.value = true
}

async function submitApply() {
  submitting.value = true
  applyError.value = ''
  applyMessage.value = ''
  try {
    const result = await createRetestOrder(applyValues.value)
    if (!result.ok) throw new Error(result.message)
    applyMessage.value = result.message
    await reloadLedger()
  } catch (error) {
    applyError.value = error instanceof Error ? error.message : '申请提交失败'
  } finally {
    submitting.value = false
  }
}

async function runAction(order: RetestLedgerItem['order'], action: string) {
  ledgerError.value = ''
  try {
    const result = await runRetestAction(Number(order.id), action)
    if (!result.ok) throw new Error(result.message)
    await reloadLedger()
  } catch (error) {
    ledgerError.value = error instanceof Error ? error.message : '办理失败'
  }
}

async function reloadLedger() {
  ledgerError.value = ''
  try {
    ledger.value = await listRetestOrders()
  } catch (error) {
    ledgerError.value = error instanceof Error ? error.message : '台账读取失败'
  }
}

onMounted(async () => {
  await Promise.all([reloadLedger(), searchCandidates()])
})
</script>

<style scoped>
.retest-page { display: flex; flex-direction: column; gap: 12px; }
.section-title { margin: 18px 0 6px; font-size: 1rem; }
.result-cell { max-width: 260px; word-break: break-all; font-size: 12px; }
.reason-cell { max-width: 320px; font-size: 12px; line-height: 1.5; }
.preserved { display: block; margin-top: 4px; color: #15803d; }
.preserved.bad { color: #b42318; }
.ok-text { color: #15803d; }
select {
  width: 100%; border: 1px solid var(--border); border-radius: 6px; padding: 8px;
}
</style>
