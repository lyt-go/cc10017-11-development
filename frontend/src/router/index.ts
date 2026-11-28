import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import CrossModuleView from '@/views/CrossModuleView.vue'
import RetestSamplingView from '@/views/RetestSamplingView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/cross-module', name: 'cross-module', component: CrossModuleView },
    { path: '/retest-sampling', name: 'retest-sampling', component: RetestSamplingView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router