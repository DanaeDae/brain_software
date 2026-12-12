<script setup lang="ts">
import { ref } from 'vue'
import { ElInput, ElInputNumber, type InputInstance, type InputNumberInstance } from 'element-plus'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'

defineOptions({ inheritAttrs: false })
defineProps<{ kind?: 'number' }>()

const input = ref<InputInstance | InputNumberInstance>()

defineExpose({
  focus: () => input.value?.focus(),
  blur: () => input.value?.blur(),
  select: () => {
    const field = input.value
    if (field && 'select' in field) field.select()
  },
})
</script>

<template>
  <component :is="kind === 'number' ? ElInputNumber : ElInput" ref="input"
    class="app-input app-field-focus" :class="{ 'app-input--search': $attrs.type === 'search' }" v-bind="$attrs">
    <template v-for="(_, name) in $slots" #[name]="slotProps">
      <slot :name="name" v-bind="slotProps ?? {}" />
    </template>
  </component>
</template>
