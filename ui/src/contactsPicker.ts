import { Capacitor, registerPlugin } from '@capacitor/core'

interface PhoneContact { name: string; phone: string }

export interface SmsResult {
  status: 'sent' | 'failed' | 'partial' | 'unknown' | 'cancelled' | 'permission-denied' | 'no-sim' | 'unavailable'
  sentParts: number
  totalParts: number
}

const ContactsPicker = registerPlugin<{
  pickPhone(): Promise<PhoneContact | { cancelled: true }>
  sendSms(options: { phone: string; recipient: string; text: string }): Promise<SmsResult>
}>('ContactsPicker')

export const phoneContactPickerAvailable = Capacitor.getPlatform() === 'android'
  && Capacitor.isPluginAvailable('ContactsPicker')

export async function pickPhoneContact(): Promise<PhoneContact | null> {
  const contact = await ContactsPicker.pickPhone()
  return 'cancelled' in contact ? null : contact
}

export function sendContactSms(recipient: string, phone: string, text: string): Promise<SmsResult> {
  return ContactsPicker.sendSms({ recipient, phone, text })
}
