import { createRouter, createWebHashHistory } from 'vue-router'
import { refreshSession } from '../stores/auth'
import { backendService } from '../stores/backendService'

export const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', redirect: '/login' },
    { path: '/login', component: () => import('../views/LoginView.vue') },
    { path: '/change-password', component: () => import('../views/ChangePasswordView.vue') },
    { path: '/admin', component: () => import('../views/AccountManagementView.vue') },
    { path: '/admin/logs', component: () => import('../views/LogManagementView.vue') },
    { path: '/admin/audit', redirect: { path: '/admin/logs', query: { tab: 'behavior' } } },
    { path: '/admin/messages', component: () => import('../views/AdminMessagesView.vue') },
    { path: '/admin/local-service', component: () => import('../views/LocalServiceManagementView.vue') },
    { path: '/admin/system-logs', redirect: { path: '/admin/logs', query: { tab: 'system' } } },
    { path: '/admin/integration', component: () => import('../views/IntegrationManagementView.vue') },
    { path: '/admin/acquisition-box-firmware', component: () => import('../views/AcquisitionBoxFirmwareView.vue') },
    { path: '/workstation', redirect: '/workstation/patients' },
    {
      path: '/workstation/patients', component: () => import('../views/WorkstationView.vue'),
      children: [{
        path: 'acquisition', name: 'realtime-acquisition', meta: { workstationDetail: '正在采集' },
        component: () => import('../components/busi/acquisition/RealtimeAcquisitionView.vue'),
      }],
    },
    { path: '/workstation/:step(devices|impedance|monitor|replay)', redirect: '/workstation/patients' },
    {
      path: '/workstation/data-management', component: () => import('../views/DataManagementView.vue'),
      children: [{
        path: 'playback/:patientId/:recordId(\\d+)', name: 'record-playback',
        meta: { workstationDetail: '数据回放' },
        component: () => import('../components/busi/records/RecordPlaybackView.vue'),
        props: route => ({ patientId: route.params.patientId, recordId: Number(route.params.recordId) }),
        beforeEnter: to => Number.isSafeInteger(Number(to.params.recordId)) && Number(to.params.recordId) > 0
          ? true : '/workstation/data-management',
      }],
    },
    { path: '/data-management', redirect: '/workstation/data-management' },
    { path: '/:pathMatch(.*)*', redirect: '/login' },
  ],
})

router.beforeEach(async (to) => {
  if (location.protocol === 'file:') {
    void backendService.start()
    if (to.path !== '/login') return '/login'
    return
  }
  await backendService.start()
  if (!backendService.ready.value) {
    if (to.path !== '/login') return { path: '/login', query: { reason: 'service', returnTo: to.fullPath } }
    return
  }
  try {
    const user = await refreshSession()
    if (to.path === '/login') return
    if (user?.must_change_password && to.path !== '/change-password') return '/change-password'
    if (to.path === '/change-password' && !user?.must_change_password) return user ? '/workstation' : '/login'
    if ((to.path === '/admin' || to.path.startsWith('/admin/')) && user?.role !== 'admin') return user ? '/workstation' : '/login'
    if (to.path.startsWith('/workstation/') && !user) return '/login'
  } catch {
    if (to.path !== '/login') return { path: '/login', query: { reason: 'service' } }
  }
})
