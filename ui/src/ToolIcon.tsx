// Each tool's icon, wherever it shows: the Tools tab, a run in a list, a shortcut.

import { createElement, type SVGProps } from 'react'
import { IconBell, IconBrain, IconCalendar, IconCamera, IconFile, IconGlobe, IconHeart, IconLaptop, IconMessage, IconNote,
  IconScreen, IconSearch, IconSpark, IconSun, IconTerminal } from './icons'

const ICONS: Record<string, typeof IconBell> = {
  ask_claude: IconSpark, take_screenshot: IconScreen, camera_photo: IconCamera, search_files: IconSearch,
  run_command: IconTerminal, system_status: IconLaptop, add_reminder: IconBell, schedule_message: IconMessage,
  schedule_task: IconBrain, weather: IconSun, web_search: IconGlobe, fetch_page: IconGlobe, my_calendar: IconCalendar,
  email_search: IconNote, add_note: IconNote, find_notes: IconSearch, remember: IconHeart, recall: IconSearch, make_page: IconFile,
}

export function ToolIcon({ name, size = 17, ...p }: { name: string; size?: number } & SVGProps<SVGSVGElement>) {
  return createElement(ICONS[name] ?? IconSpark, { width: size, height: size, 'aria-hidden': true, ...p })
}
