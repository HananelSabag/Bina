// Shared demo data and the phone/laptop frame for the three redesign mockups (28.11).
// Everything here is made up. No real names, numbers, places or conversations.

const ICON_PATHS = {
  reminder: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5h4"/>',
  alarm: '<circle cx="12" cy="13" r="7"/><path d="M12 9.5V13l2.5 1.5M5 4 3 6M19 4l2 2"/>',
  message: '<path d="M4 5.5h16v10H9.5L5 19.5z"/><path d="M8.5 10.5h7"/>',
  task: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  approval: '<path d="M12 3l7.5 3v5.5c0 4.5-3.2 8-7.5 9.5-4.3-1.5-7.5-5-7.5-9.5V6z"/><path d="M8.8 12l2.2 2.2 4.2-4.4"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20"/>',
  camera: '<rect x="3" y="7" width="12.5" height="10" rx="2"/><path d="M15.5 11l5-3v8l-5-3"/>',
  screen: '<path d="M4 8V5h3M17 5h3v3M20 16v3h-3M7 19H4v-3"/><circle cx="12" cy="12" r="3"/>',
  file: '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/>',
  terminal: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="M7 10l3 2.5L7 15M12.5 15H17"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  send: '<path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
  settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  next: '<path d="M15 6l-6 6 6 6"/>',
  back: '<path d="M9 6l6 6-6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.3-4.3"/>',
  folder: '<path d="M3.5 6.5h6l2 2h9v10h-17z"/>',
  game: '<rect x="2" y="7" width="20" height="11" rx="5"/><path d="M7 11v3M5.5 12.5h3M16 12h.01M18 14h.01"/>',
  weather: '<path d="M7 18h10a4 4 0 0 0 0-8 5.5 5.5 0 0 0-10.6 1.5A3.3 3.3 0 0 0 7 18z"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  chip: '<rect x="7" y="7" width="10" height="10" rx="1.5"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  repeat: '<path d="M17 3l3 3-3 3M20 6H8a4 4 0 0 0-4 4v1M7 21l-3-3 3-3M4 18h12a4 4 0 0 0 4-4v-1"/>',
  chat: '<path d="M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-8l-5 4v-4H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/>',
  today: '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/><circle cx="12" cy="15" r="1.5"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>',
  pulse: '<path d="M3 12h4l2-6 4 12 2-6h6"/>',
}

function icon(name, size = 20, extra = '') {
  return `<svg class="ic ${extra}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] ?? ''}</svg>`
}

const KIND = {
  reminder: { word: 'תזכורת', plural: 'תזכורות', icon: 'reminder' },
  alarm: { word: 'שעון מעורר', plural: 'תזכורות', icon: 'alarm' },
  message: { word: 'הודעה', plural: 'הודעות', icon: 'message' },
  task: { word: 'משימה', plural: 'משימות', icon: 'task' },
  approval: { word: 'אישור', plural: 'אישורים', icon: 'approval' },
}

const DEMO = {
  today: 'יום חמישי',
  now: '11:25',
  // What waits for the owner: one list for approvals, ready messages, fired reminders and unread results.
  waiting: [
    { id: 'w1', kind: 'approval', title: 'לצלם את המסך של המחשב', detail: 'ביקשת לראות מה פתוח עכשיו', at: '11:24', left: '4:12',
      lines: ['צילום אחד של כל המסך', 'נשמר אצלך בתיבת הקבצים'], primary: 'אישור', secondary: 'לא עכשיו' },
    { id: 'w2', kind: 'message', to: 'דנה', title: 'בוקר טוב לדנה', detail: 'בוקר טוב אהובה, שיהיה לך יום רגוע ומלא דברים טובים',
      at: '07:30', repeat: 'כל יום', primary: 'פתיחה ב-WhatsApp', secondary: 'כבר שלחתי' },
    { id: 'w3', kind: 'reminder', title: 'להוציא את הכביסה', detail: 'הגיעה ב-11:23', at: '11:23', primary: 'בוצע', secondary: 'עוד 10 דק׳' },
    { id: 'w4', kind: 'task', title: 'סיכום הבוקר מוכן', detail: 'שלוש פגישות, 21° ושמש, ורופא שיניים ב-14:30.', at: '07:01',
      primary: 'קריאה', secondary: 'סימון כנקרא' },
  ],
  // Everything time-based, in one list: reminders, messages she writes, tasks she runs.
  schedule: [
    { id: 's1', kind: 'reminder', title: 'לשתות מים', day: 'היום', when: '12:00', repeat: 'כל שעתיים, 08–22' },
    { id: 's2', kind: 'reminder', title: 'להתקשר לרופא שיניים', day: 'היום', when: '14:30', repeat: 'עד שתסמן בוצע' },
    { id: 's7', kind: 'reminder', title: 'להכין תיק לטיול', day: 'היום', when: '20:00', repeat: '' },
    { id: 's6', kind: 'alarm', title: 'השכמה', day: 'מחר', when: '06:45', repeat: 'ימי חול' },
    { id: 's4', kind: 'task', title: 'סיכום בוקר', day: 'מחר', when: '07:00', repeat: 'כל יום', last: 'הסתיימה היום 07:01', allowed: 'מזג אוויר' },
    { id: 's5', kind: 'message', title: 'בוקר טוב לדנה', to: 'דנה', day: 'מחר', when: '07:30', repeat: 'כל יום', last: 'נפתחה ב-WhatsApp אתמול' },
    { id: 's8', kind: 'task', title: 'מחירי טיסות לאילת', day: 'ראשון', when: '09:00', repeat: 'כל שבוע', allowed: 'חיפוש ברשת' },
    { id: 's3', kind: 'message', title: 'מזל טוב לאבא', to: 'אבא', day: 'יום ה׳ 3.12', when: '09:00', repeat: 'כל שנה' },
  ],
  conversation: {
    title: 'מה פתוח אצלי?',
    messages: [
      { who: 'me', text: 'מה מזג האוויר בשבת? רוצה לצאת לטיול בבוקר', at: '11:02' },
      { who: 'bina', step: { icon: 'weather', text: 'מזג אוויר · תל אביב, שבת' },
        text: 'שבת בהירה: 14° בבוקר ו-22° בצהריים, רוח קלה ממערב. לטיול בוקר זה מצוין. כדאי לצאת עד 9:00 ולקחת ליטר וחצי מים לכל אחד.', at: '11:02' },
      { who: 'me', text: 'תזכירי לי היום ב-20:00 להכין תיק', at: '11:03' },
      { who: 'bina', made: 's7', text: 'קבעתי.', at: '11:03' },
      { who: 'me', text: 'ותראי לי מה פתוח אצלי במחשב עכשיו', at: '11:24' },
      { who: 'bina', approval: 'w1', at: '11:24' },
    ],
  },
  conversations: [
    { title: 'מה פתוח אצלי?', when: 'עכשיו' },
    { title: 'סיכום מסמך ביטוח', when: 'אתמול' },
    { title: 'רעיונות לארוחת ערב', when: 'אתמול' },
    { title: 'תכנון סוף השבוע', when: 'השבוע' },
  ],
  laptop: [
    { id: 'cam', icon: 'camera', title: 'שידור חי', sub: 'נעול בקוד שלך' },
    { id: 'shot', icon: 'screen', title: 'צילום מסך', sub: 'באישור' },
    { id: 'file', icon: 'file', title: 'קובץ מהמחשב', sub: 'מסמכים, הורדות, D:' },
    { id: 'cmd', icon: 'terminal', title: 'פקודה', sub: 'קריאה בלי אישור' },
  ],
  files: [
    { icon: 'file', title: 'פוליסת ביטוח.pdf', sub: '1.2MB · אתמול' },
    { icon: 'task', title: 'תכנון טיול (דף שהכינה)', sub: 'היום 10:40' },
  ],
  status: {
    ready: { word: 'מוכנה', line: 'smart · ‏18 טוקנים לשנייה' },
    thinking: { word: 'כותבת', line: 'תשובה בדרך · 6 שנ׳' },
    loading: { word: 'נטענת', line: 'smart לזיכרון · 14 שנ׳' },
    game: { word: 'מצב משחק', line: 'המודל ירד מהכרטיס. תזכורות והודעות ממשיכות.' },
  },
  system: [
    { icon: 'chip', title: 'מודל', value: 'smart · Qwen3.6 35B' },
    { icon: 'pulse', title: 'כרטיס מסך', value: '4.9 מתוך 6GB · 61°' },
    { icon: 'link', title: 'חיבור', value: 'Tailscale · 38ms' },
    { icon: 'laptop', title: 'המחשב', value: 'דולק 3 ימים' },
  ],
  // What the "new" sheet shows after a sentence: the parse she sends back (canned in the demo).
  parsed: { kind: 'message', title: 'בוקר טוב לדנה', to: 'דנה', when: 'כל יום · 07:30',
    how: 'בכל בוקר היא כותבת הודעה חדשה. מגיעה אליך התראה, ונגיעה פותחת WhatsApp עם הטקסט.' },
  reply: 'זו תצוגת דמו, אז אני לא עונה באמת. בגרסה האמיתית התשובה מופיעה כאן.',
}

const STATES = ['ready', 'thinking', 'loading', 'game']

/** The viewer: a phone (390×844) or laptop (1280×800) frame, scaled to fit; a real phone gets the app full screen. */
function mountFrame() {
  const stage = document.querySelector('.stage')
  const buttons = document.querySelectorAll('[data-device]')
  const small = matchMedia('(max-width: 600px)')
  // ?shot=phone|laptop: just the app, at its own size, for screenshots
  const shot = new URLSearchParams(location.search).get('shot')
  if (shot) { document.body.classList.add('shot'); stage.dataset.device = shot; return }
  function fit() {
    const device = stage.dataset.device
    if (small.matches) { stage.style.setProperty('--scale', 1); return }
    const [w, h] = device === 'laptop' ? [1280, 800] : [390, 844]
    const scale = Math.min(1, (stage.clientWidth - 48) / w, (stage.clientHeight - 48) / h)
    stage.style.setProperty('--scale', scale.toFixed(3))
  }
  buttons.forEach((b) => b.addEventListener('click', () => {
    stage.classList.add('switching') // the layout jumps; nothing should animate on the way
    stage.dataset.device = b.dataset.device
    clearTimeout(mountFrame.t)
    mountFrame.t = setTimeout(() => stage.classList.remove('switching'), 400)
    buttons.forEach((x) => x.setAttribute('aria-pressed', String(x === b)))
    fit()
  }))
  addEventListener('resize', fit)
  small.addEventListener('change', fit)
  fit()
}

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
