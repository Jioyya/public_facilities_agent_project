// M3 UI 端到端验证（登录→AI 对话→在线优化→上图），用后可删
import { chromium } from 'playwright'

const b = await chromium.launch()
const p = await b.newPage({ viewport: { width: 1600, height: 900 } })
const errs = []
p.on('pageerror', (e) => errs.push(e.message))

await p.goto('http://127.0.0.1:8600/', { waitUntil: 'load', timeout: 30000 })
await p.waitForTimeout(7000)

// 登录
await p.getByRole('button', { name: '登录 / 注册' }).click()
await p.waitForTimeout(500)
await p.locator('.el-dialog input').first().fill('m3test_u1')
await p.locator('.el-dialog input[type=password]').first().fill('test123456')
await p.getByRole('button', { name: '登录', exact: true }).click()
await p.waitForTimeout(1500)
console.log('login ok')

// AI 对话
await p.locator('.chat-fab').click()
await p.waitForTimeout(500)
await p.fill('.chat-input input', '蔡甸街道小学诊断怎么样？')
await p.keyboard.press('Enter')
await p.waitForTimeout(20000)
await p.screenshot({ path: '../../archive/webapp_m3_chat.png' })
console.log('chat done')

// 在线优化
await p.getByRole('button', { name: '在线优化' }).click()
await p.waitForTimeout(800)
await p.locator('.el-drawer input').first().fill('安山街道')
await p.getByRole('button', { name: /运行优化/ }).click()
await p.waitForSelector('text=优化结果', { timeout: 120000 })
await p.waitForTimeout(800)
await p.screenshot({ path: '../../archive/webapp_m3_opt.png' })
console.log('optimize done')

await p.getByRole('button', { name: /将 web 实验选址点上图/ }).click()
await p.waitForTimeout(2500)
await p.screenshot({ path: '../../archive/webapp_m3_map.png' })
console.log('map overlay done')

console.log('errors: ' + (errs.join(' | ') || '(none)'))
await b.close()
