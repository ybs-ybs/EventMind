import { transferableAbortController } from 'node:util'

// Node fetch rejects jsdom signals. Use the native constructors from the same runtime as fetch.
const controller = transferableAbortController()
Object.assign(globalThis, {
  AbortController: controller.constructor,
  AbortSignal: controller.signal.constructor,
})
