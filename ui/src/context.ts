// The app state as React context: BinaProvider (state.tsx) fills it, components read it with useBina().

import { createContext, useContext } from 'react'
import type { ToolRun } from './protocol'
import type { State } from './state'

export type SendResult = { status: 'accepted' } | { status: 'rejected' | 'unconfirmed'; message: string }

export interface Bina {
  state: State
  send: (requestId: string, text: string, think: boolean, attachments: string[], voiced: boolean) => Promise<SendResult> | null
  stop: (conversationId?: string) => void // the one open in the chat, unless named
  open: (id: string | null) => Promise<boolean>
  remove: (id: string) => Promise<void>
  rename: (id: string, title: string) => Promise<void>
  setGameMode: (on: boolean) => Promise<void>
  loadProfile: (profile: string) => Promise<void>
  clearError: (id: string) => void
  answerApproval: (id: string, approved: boolean, code?: string) => boolean // false: not connected, nothing sent
  dismissReminder: (id: number) => void
  putRun: (run: ToolRun) => void // a run the core just answered with (the event may come later, or not at all)
  seeRun: (id: string) => void // its result was read here
  retryConnection: () => void
  profile: string
  think: boolean // the model thinks before it answers (both models can): in the model menu at the top
  setThink: (on: boolean) => void
}

export const Ctx = createContext<Bina | null>(null)

export function useBina(): Bina {
  const v = useContext(Ctx)
  if (!v) throw new Error('useBina outside BinaProvider')
  return v
}
