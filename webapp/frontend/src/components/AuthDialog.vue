<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '../stores/auth'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const auth = useAuthStore()
const visible = ref(props.modelValue)
watch(() => props.modelValue, (v) => (visible.value = v))
watch(visible, (v) => emit('update:modelValue', v))

const mode = ref<'login' | 'register'>('login')
const form = reactive({ username: '', password: '', password2: '' })
const loading = ref(false)

async function submit() {
  if (mode.value === 'register' && form.password !== form.password2) {
    ElMessage.warning('两次输入的密码不一致')
    return
  }
  loading.value = true
  try {
    if (mode.value === 'login') {
      await auth.login(form.username, form.password)
      ElMessage.success(`欢迎回来，${auth.user?.username}`)
    } else {
      await auth.register(form.username, form.password)
      ElMessage.success('注册成功，已自动登录')
    }
    visible.value = false
    form.username = ''
    form.password = ''
    form.password2 = ''
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '操作失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" :title="mode === 'login' ? '登录' : '注册'" width="380px">
    <el-form label-position="top" @submit.prevent="submit">
      <el-form-item label="用户名">
        <el-input v-model="form.username" placeholder="2-32 位中文/字母/数字" />
      </el-form-item>
      <el-form-item label="密码">
        <el-input v-model="form.password" type="password" show-password placeholder="至少 6 位" />
      </el-form-item>
      <el-form-item v-if="mode === 'register'" label="确认密码">
        <el-input v-model="form.password2" type="password" show-password />
      </el-form-item>
      <el-button type="primary" :loading="loading" style="width: 100%" native-type="submit">
        {{ mode === 'login' ? '登录' : '注册并登录' }}
      </el-button>
    </el-form>
    <template #footer>
      <el-link type="primary" @click="mode = mode === 'login' ? 'register' : 'login'">
        {{ mode === 'login' ? '没有账号？去注册' : '已有账号？去登录' }}
      </el-link>
    </template>
  </el-dialog>
</template>
