import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { resetCartStoreForTests } from './src/cart/cartStore'

afterEach(() => {
  cleanup()
  localStorage.clear()
  vi.restoreAllMocks()
  resetCartStoreForTests()
})
