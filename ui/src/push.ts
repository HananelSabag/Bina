// Push from the core (core/bina/push.py), Android app only: a finished answer or an approval
// request reaches the phone when Bina isn't on screen anywhere, even with the app closed. A tap
// opens the conversation.
//
// Only in an APK built with the user's Firebase config (__PUSH__, vite.config.ts): without it
// there's no Firebase to register with.

import { PushNotifications } from '@capacitor/push-notifications'
import { api, auth, isNativeApp } from './api'
import { emit, taskTarget } from './bus'

let init: Promise<void> | null = null
let registering = false
let registered = false
let token: string | null = null
let reportedFor: string | null = null
let openPushConversation: (id: string) => void

async function reportToken(): Promise<void> {
  const device = auth.token
  if (!token || !device || reportedFor === device) return
  reportedFor = device
  try {
    await api.pushToken(token)
  } catch {
    if (reportedFor === device) reportedFor = null
  }
}

async function initPush(): Promise<void> {
  // The core selects a channel for each push.
  await PushNotifications.createChannel({ id: 'answers-v1', name: 'תשובות', description: 'בינה סיימה לענות כשלא היית באפליקציה',
    importance: 4, visibility: 1, vibration: true })
  await PushNotifications.createChannel({ id: 'reminders-v1', name: 'תזכורות', description: 'תזכורות והתראות שביקשת מבינה',
    importance: 5, visibility: 1, vibration: true })
  await PushNotifications.createChannel({ id: 'approvals-v1', name: 'בקשות אישור', description: 'בינה מחכה לאישור שלך',
    importance: 5, visibility: 1, vibration: true })
  await PushNotifications.addListener('registration', (t) => {
    registered = true
    if (token !== t.value) reportedFor = null
    token = t.value
    void reportToken()
  })
  await PushNotifications.addListener('registrationError', () => { registered = false })
  await PushNotifications.addListener('pushNotificationActionPerformed', (a) => {
    const data = a.notification.data as {
      conversation_id?: string; wa?: string; screen?: string; section?: string; reminder_id?: string; run_id?: string; id?: string
      tool_run?: string
    } | undefined
    if (data?.screen === 'tool-run' && data.tool_run) { emit('bina:run', data.tool_run); return }
    if (data?.section === 'tasks' || data?.screen === 'tasks') {
      emit('bina:tasks', taskTarget('run', data.run_id) ?? taskTarget('reminder', data.reminder_id ?? data.id))
      return
    }
    if (data?.wa?.startsWith('https://wa.me/')) { api.openOutside(data.wa); return }
    if (data?.screen === 'inbox') { emit('bina:inbox', null); return }
    if (data?.conversation_id) openPushConversation(data.conversation_id)
  })
}

export async function startPush(openConversation: (id: string) => void, ask = true): Promise<void> {
  if (!isNativeApp || !__PUSH__) return
  openPushConversation = openConversation
  if (registering) return
  registering = true
  try {
    init ??= initPush().catch((error) => { init = null; throw error })
    await init
    await reportToken()
    if (registered) return
    let p = await PushNotifications.checkPermissions()
    if (ask && p.receive === 'prompt') p = await PushNotifications.requestPermissions()
    if (p.receive !== 'granted') return
    registered = true // the async registrationError event clears it so the next connect can retry
    await PushNotifications.register() // the token comes in 'registration', on every start (it can change)
  } catch {
    registered = false
  } finally {
    registering = false
  }
}
