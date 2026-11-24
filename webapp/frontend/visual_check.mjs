// 诊断脚本：打开页面收集 console 错误 + 截图（用后即删）
import { chromium } from 'playwright'

const url = process.argv[2] ?? 'http://127.0.0.1:8600/'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } })

const logs = []
page.on('console', (msg) => {
  if (['error', 'warning'].includes(msg.type())) logs.push(`[${msg.type()}] ${msg.text()}`)
})
page.on('pageerror', (err) => logs.push(`[pageerror] ${err.message}`))
page.on('requestfailed', (req) =>
  logs.push(`[requestfailed] ${req.url().slice(0, 120)} :: ${req.failure()?.errorText}`),
)

await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 }).catch((e) => logs.push(`[goto] ${e.message}`))
await page.waitForTimeout(6000)
await page.screenshot({ path: 'archive/webapp_screen.png' })
console.log(logs.slice(0, 40).join('\n') || '(no errors)')
await browser.close()
