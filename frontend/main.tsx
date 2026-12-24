import { useMock } from '@/shared/config'
import { createRoot } from 'react-dom/client'
import { App } from '@/portal/App'

async function bootstrap() {
  const root = createRoot(document.getElementById('root')!)
  if (useMock) {
    try {
      await (await import('@/mocks/browser')).startMock()
    } catch (error) {
      console.error(error)
      root.render(<p role="alert">模拟服务启动失败。请使用 localhost 或 HTTPS 并允许 Service Worker。</p>)
      return
    }
  }
  root.render(<App />)
}

void bootstrap()
