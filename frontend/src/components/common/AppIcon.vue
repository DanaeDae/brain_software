<script setup lang="ts">
defineProps<{
  name: 'plus' | 'trash' | 'search' | 'reset' | 'filter-reset' | 'user' | 'help' | 'download' | 'chevron' | 'arrow-left' | 'close' | 'eye' | 'eye-off'
    | 'folder' | 'record' | 'record-playback' | 'record-report' | 'record-export' | 'playback-patient'
    | 'export-progress-folder' | 'export-progress-arrow' | 'report-progress-document' | 'report-progress-search'
    | 'playback-play' | 'playback-pause' | 'admin-back'
    | 'calibration-bell' | 'calibration-chevron' | 'waveform-event-help'
    | 'logout' | 'settings' | 'home' | 'pin' | 'minimize' | 'maximize' | 'workstation' | 'restore'
    | 'server' | 'link' | 'ruler' | 'acquisition-box' | 'palette' | 'play-circle' | 'patient-edit' | 'patient-remove'
    | 'workstation-settings' | 'nav-acquisition' | 'nav-data-management' | 'nav-collapse' | 'nav-expand'
    | 'workstation-acquisition-box' | 'acquisition-box-connected' | 'workstation-service' | 'workstation-avatar' | 'wifi'
    | 'settings-nav-acquisition' | 'settings-nav-events' | 'settings-nav-montage' | 'settings-nav-system' | 'settings-nav-account'
    | 'settings-paired-device' | 'settings-unconnected-device' | 'settings-nearby-device' | 'settings-device-details'
    | 'settings-event-palette' | 'settings-event-delete' | 'settings-event-add' | 'settings-account-logout'
    | 'settings-volume-min' | 'settings-volume-max' | 'settings-brightness-min' | 'settings-brightness-max'
}>()
const coloredIcons: Partial<Record<string, string>> = {
  'export-progress-folder': new URL('../../assets/icons/export-icon-folder.svg', import.meta.url).href,
  'export-progress-arrow': new URL('../../assets/icons/export-icon-download.svg', import.meta.url).href,
  'report-progress-document': new URL('../../assets/icons/report-icon-main.svg', import.meta.url).href,
  'report-progress-search': new URL('../../assets/icons/report-icon-overlay.svg', import.meta.url).href,
  'admin-back': new URL('../../assets/icons/admin-back.svg', import.meta.url).href,
  'calibration-bell': new URL('../../assets/icons/calibration-bell.svg', import.meta.url).href,
  'calibration-chevron': new URL('../../assets/icons/calibration-chevron.svg', import.meta.url).href,
  'waveform-event-help': new URL('../../assets/icons/waveform-event-help.svg', import.meta.url).href,
  'ruler': new URL('../../assets/icons/waveform-ruler.svg', import.meta.url).href,
  'playback-patient': new URL('../../assets/icons/playback-patient.svg', import.meta.url).href,
  'playback-play': new URL('../../assets/icons/playback-play.svg', import.meta.url).href,
  'playback-pause': new URL('../../assets/icons/playback-pause.svg', import.meta.url).href,
  'settings-nav-acquisition': new URL('../../assets/icons/settings-nav-acquisition.svg', import.meta.url).href,
  'settings-nav-events': new URL('../../assets/icons/settings-nav-events.svg', import.meta.url).href,
  'settings-nav-montage': new URL('../../assets/icons/settings-nav-montage.svg', import.meta.url).href,
  'settings-nav-system': new URL('../../assets/icons/settings-nav-system.svg', import.meta.url).href,
  'settings-nav-account': new URL('../../assets/icons/settings-nav-account.svg', import.meta.url).href,
  'settings-paired-device': new URL('../../assets/icons/settings-paired-device.svg', import.meta.url).href,
  'settings-unconnected-device': new URL('../../assets/icons/settings-unconnected-device.svg', import.meta.url).href,
  'settings-nearby-device': new URL('../../assets/icons/settings-nearby-device.svg', import.meta.url).href,
  'settings-device-details': new URL('../../assets/icons/settings-device-details.svg', import.meta.url).href,
}
const maskedIcons = [
  'patient-edit', 'patient-remove', 'filter-reset', 'workstation-settings', 'nav-acquisition', 'nav-data-management', 'nav-collapse', 'nav-expand',
  'workstation-acquisition-box', 'acquisition-box-connected', 'workstation-service', 'workstation-avatar', 'home',
  'settings-event-palette', 'settings-event-delete', 'settings-event-add', 'settings-account-logout',
  'settings-volume-min', 'settings-volume-max', 'settings-brightness-min', 'settings-brightness-max',
]
const paths: Record<string, string> = {
  'play-circle': 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM10 8l6 4-6 4V8Z',
  'record-playback': 'M3 3v18h18M7 13l3-3 4 4 5-5',
  'record-report': 'M11 22H5a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1h9l6 6v3M14 2v6h6M20 19l2 3M20 17a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Z',
  'record-export': 'M4 21V3a1 1 0 0 1 1-1h9l6 6v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1ZM14 2v6h6M12 11v7m-3-3 3 3 3-3',
  'acquisition-box': 'M4 6h16a1 1 0 0 1 1 1v12H3V7a1 1 0 0 1 1-1ZM7 6V3M12 6V3M17 6V3M6 13h3l2-3 3 6 2-3h2',
  wifi: 'M2 8a16 16 0 0 1 20 0M5.5 11.5a10 10 0 0 1 13 0M9 15a4.5 4.5 0 0 1 6 0M12 18.5h.01',
  // Lucide ruler（ISC，完整声明见 public/licenses/lucide.txt）：统一沿用 AppIcon 的线宽和颜色。
  link: 'M9 17H7a5 5 0 0 1 0-10h2M15 7h2a5 5 0 0 1 0 10h-2M8 12h8',
  server: 'M3 3h18v7H3ZM3 14h18v7H3ZM6 6h2M6 17h2M14 6h4M14 17h4M7 10v4M17 10v4',
  restore: 'M8 8h12v12H8ZM4 16V4h12',
  pin: 'M8 3h8l-1 7 4 4v2H5v-2l4-4-1-7ZM12 16v6',
  minimize: 'M5 12h14',
  maximize: 'M5 5h14v14H5Z',
  workstation: 'M3 4h18v13H3ZM8 21h8M12 17v4M5 11h3l2-4 3 7 2-3h4',
  palette: 'M12 3a9 9 0 1 0 0 18h1a1.8 1.8 0 0 0 1.2-3.1 1.5 1.5 0 0 1 1-2.6H17a4 4 0 0 0 4-4C21 6.8 17 3 12 3ZM7.5 12h.01M9 7.5h.01M13 6.8h.01M17 9h.01',
  plus: 'M12 5v14M5 12h14',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 10v7M14 10v7',
  search: 'M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Zm5-1 5 5',
  reset: 'M4 10a8 8 0 1 1 1 9M4 4v6h6',
  user: 'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a8 8 0 0 1 16 0v2',
  help: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20ZM9.5 9a2.5 2.5 0 1 1 4.2 1.85C12.7 11.7 12 12.2 12 14M12 17h.01',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  chevron: 'm9 5 7 7-7 7',
  'arrow-left': 'M19 12H5m7-7-7 7 7 7',
  close: 'm6 6 12 12M6 18 18 6',
  folder: 'M3 7V5h7l2 3h9v12H3V7Z',
  record: 'M6 3h9l4 4v14H6V3Zm8 0v5h5M9 12h7M9 16h7',
  logout: 'M9 4H4v16h5M14 7l5 5-5 5M9 12h10',
  settings: 'M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1 1-3ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
}
</script>

<template>
  <img v-if="coloredIcons[name]" :src="coloredIcons[name]" class="app-icon app-icon-image" alt="" aria-hidden="true" />
  <span v-else-if="maskedIcons.includes(name)" class="app-icon app-icon-mask"
    :class="`app-icon--${name}`" aria-hidden="true" />
  <!-- Basil eye icons by Craftwork (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/).
       Source: https://github.com/iconify/icon-sets/blob/master/json/basil.json -->
  <svg v-else-if="name === 'eye' || name === 'eye-off'" class="app-icon" viewBox="0 0 24 24"
    fill="currentColor" aria-hidden="true">
    <g v-if="name === 'eye'" fill-rule="evenodd" clip-rule="evenodd">
      <path d="M8.25 12a3.75 3.75 0 1 1 7.5 0a3.75 3.75 0 0 1-7.5 0M12 9.75a2.25 2.25 0 1 0 0 4.5a2.25 2.25 0 0 0 0-4.5"/>
      <path d="M4.323 10.646c-.419.604-.573 1.077-.573 1.354s.154.75.573 1.354c.406.583 1.008 1.216 1.77 1.801C7.62 16.327 9.713 17.25 12 17.25s4.38-.923 5.907-2.095c.762-.585 1.364-1.218 1.77-1.801c.419-.604.573-1.077.573-1.354s-.154-.75-.573-1.354c-.406-.583-1.008-1.216-1.77-1.801C16.38 7.673 14.287 6.75 12 6.75s-4.38.923-5.907 2.095c-.762.585-1.364 1.218-1.77 1.801m.856-2.991C6.91 6.327 9.316 5.25 12 5.25s5.09 1.077 6.82 2.405c.867.665 1.583 1.407 2.089 2.136c.492.709.841 1.486.841 2.209s-.35 1.5-.841 2.209c-.506.729-1.222 1.47-2.088 2.136c-1.73 1.328-4.137 2.405-6.821 2.405s-5.09-1.077-6.82-2.405c-.867-.665-1.583-1.407-2.089-2.136C2.6 13.5 2.25 12.723 2.25 12s.35-1.5.841-2.209c.506-.729 1.222-1.47 2.088-2.136"/>
    </g>
    <g v-else>
      <path fill-rule="evenodd" d="M20.53 4.53a.75.75 0 0 0-1.06-1.06l-16 16a.75.75 0 1 0 1.06 1.06l2.847-2.847c1.367.644 2.94 1.067 4.623 1.067c2.684 0 5.09-1.077 6.82-2.405c.867-.665 1.583-1.407 2.089-2.136c.492-.709.841-1.486.841-2.209s-.35-1.5-.841-2.209c-.506-.729-1.222-1.47-2.088-2.136q-.394-.303-.832-.583zM16.9 8.161l-1.771 1.771a3.75 3.75 0 0 1-5.197 5.197l-1.417 1.416A9.3 9.3 0 0 0 12 17.25c2.287 0 4.38-.923 5.907-2.095c.762-.585 1.364-1.218 1.77-1.801c.419-.604.573-1.077.573-1.354s-.154-.75-.573-1.354c-.406-.583-1.008-1.216-1.77-1.801q-.47-.361-1.008-.684m-5.87 5.87a2.25 2.25 0 0 0 3-3z" clip-rule="evenodd"/>
      <path d="M12 5.25c1.032 0 2.024.16 2.951.431a.243.243 0 0 1 .1.407l-.824.825a.25.25 0 0 1-.237.067A9 9 0 0 0 12 6.75c-2.287 0-4.38.923-5.907 2.095c-.762.585-1.364 1.218-1.77 1.801c-.419.604-.573 1.077-.573 1.354s.154.75.573 1.354c.354.51.858 1.057 1.488 1.577c.116.095.127.27.02.377l-.708.709a.246.246 0 0 1-.333.016a9.5 9.5 0 0 1-1.699-1.824C2.6 13.5 2.25 12.723 2.25 12s.35-1.5.841-2.209c.506-.729 1.222-1.47 2.088-2.136C6.91 6.327 9.316 5.25 12 5.25"/>
      <path d="M12 8.25q.178 0 .351.016c.197.019.268.254.129.394l-1.213 1.212a2.26 2.26 0 0 0-1.395 1.395L8.66 12.48c-.14.14-.375.068-.394-.129A3.75 3.75 0 0 1 12 8.25"/>
    </g>
  </svg>
  <svg v-else class="app-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path :d="paths[name]" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
  </svg>
</template>

<style scoped>
.app-icon-mask, .app-icon-image {
  display: inline-block;
  width: var(--eeg-icon-small);
  height: var(--eeg-icon-small);
  flex-shrink: 0;
}
.app-icon-mask {
  background-color: currentColor;
  -webkit-mask: var(--app-icon-asset) center / contain no-repeat;
  mask: var(--app-icon-asset) center / contain no-repeat;
}
.app-icon--patient-edit { --app-icon-asset: url('../../assets/icons/patient-edit.svg'); }
.app-icon--patient-remove { --app-icon-asset: url('../../assets/icons/patient-remove.svg'); }
.app-icon--filter-reset { --app-icon-asset: url('../../assets/icons/filter-reset.svg'); }
.app-icon--workstation-settings { --app-icon-asset: url('../../assets/icons/workstation-settings.svg'); }
.app-icon--home { --app-icon-asset: url('../../assets/icons/workstation-admin-home.svg'); }
.app-icon--nav-acquisition { --app-icon-asset: url('../../assets/icons/nav-acquisition.svg'); }
.app-icon--nav-data-management { --app-icon-asset: url('../../assets/icons/nav-data-management.svg?no-inline'); }
.app-icon--nav-collapse { --app-icon-asset: url('/src/assets/icons/nav-collapse.svg'); }
.app-icon--nav-expand { --app-icon-asset: url('/src/assets/icons/nav-expand.svg'); }
.app-icon--workstation-acquisition-box { --app-icon-asset: url('../../assets/icons/workstation-acquisition-box.svg'); }
.app-icon--acquisition-box-connected { --app-icon-asset: url('../../assets/icons/acquisition-box-connected.svg'); }
.app-icon--workstation-service { --app-icon-asset: url('../../assets/icons/workstation-service.svg'); }
.app-icon--workstation-avatar { --app-icon-asset: url('../../assets/icons/workstation-avatar.svg'); }
.app-icon--settings-event-palette { --app-icon-asset: url('../../assets/icons/settings-event-palette.svg'); }
.app-icon--settings-event-delete { --app-icon-asset: url('../../assets/icons/settings-event-delete.svg'); }
.app-icon--settings-event-add { --app-icon-asset: url('../../assets/icons/settings-event-add.svg'); }
.app-icon--settings-account-logout { --app-icon-asset: url('../../assets/icons/settings-account-logout.svg'); }
.app-icon--settings-volume-min { --app-icon-asset: url('../../assets/icons/settings-volume-min.svg'); }
.app-icon--settings-volume-max { --app-icon-asset: url('../../assets/icons/settings-volume-max.svg'); }
.app-icon--settings-brightness-min { --app-icon-asset: url('../../assets/icons/settings-brightness-min.svg'); }
.app-icon--settings-brightness-max { --app-icon-asset: url('../../assets/icons/settings-brightness-max.svg'); }
</style>
