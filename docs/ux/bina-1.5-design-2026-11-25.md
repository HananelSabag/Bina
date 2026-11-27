# בינה 1.5 — עיצוב וחוויית שימוש

## מה מצאו שני האבחונים העצמאיים

**מוצר ומובייל.** למסך הבית, למסך המשימות ולהגדרות היה משקל חזותי דומה. במסך הבית ארבע פעולות התחרו בסמל, ובמשימות היה קשה להבחין בין מה שרלוונטי היום לבין מה שמתוכנן להמשך. המסך הייעודי למשימה שמר על ההפרדה מהשיחות הרגילות, אבל מעט מההקשר של המשימה הופיע מעבר לברכת הפתיחה.

**שפה חזותית וחדר הבקרה.** האיור הקודם תפס שטח גדול בלי לעזור להבין את מצב בינה או לזהות את הפעולה הבאה. גם במצב בהיר החדר נראה כהה בגלל הרקע הקבוע. האבחון הצביע על היררכיה חזותית כבעיה מרכזית, והציע לחבר את האיור למצב הפעיל ולהשאיר את פרטי המערכת במסלול הקיים במחשב.

## מה השתנה

| מסך | השינוי |
| --- | --- |
| בית ובקשות | איור סימן חדש עם הכותרת ״מה נעשה היום?״, ארבע פעולות מהירות ותיבת בקשה ברורה. בצ׳אט פעיל, הטיפוגרפיה והניגודיות מפנות את תשומת הלב לתוכן. |
| משימות ויצירת משימה | ״היום״ ו״מתוכננות״ כתצוגות נפרדות, ציר זמן לפי תאריך ושעה, הדגשה לאישורים, וקיבוץ השעה, התאריך והחזרתיות בטופס. |
| חדר הבקרה | מוח מסיבים אופטיים, כותרת ופעולה בהתאם למצב, ופס מרוכז לפעילות, לחיבור למחשב ולמודל. פעולות מצב משחק והמסלול הקיים לאבחון במחשב נשמרו. |
| הגדרות ואנשי קשר | קבוצות למכשירים ולחיבורים, למידע האישי ולתצוגה. היעד שנבחר מוצג באופן מובהק בבחירת איש קשר. |
| זהות חזותית | Rubik לטקסט, Frank Ruhl Libre לכותרות גדולות, כחול־דיו כהה ומצב בהיר בגוני נייר, ומנטה לפעולות עיקריות. סימן ב׳ מזכוכית הפך לאייקון האפליקציה, ה־PWA והמחשב. |

המצבים הוויזואליים בחדר הבקרה מסתמכים על מידע שהלקוח כבר מקבל. השדרוג מתמקד בממשק ובאריזתו.

### עדכון 1.5.1

במעבר מהלוח או מטופס היצירה לשיחת משימה מופיע כרטיס עם שם, סוג, תאריך, שעה וחזרתיות לפי הפרטים הזמינים. לטיוטת WhatsApp מהטופס מוצג גם שם הנמען. הכיתוב מבחין בין מועד מבוקש, מועד נוכחי וזמן הרצה. במסך ״היום״, כשאין משימות פתוחות, הכרטיס מציע מעבר לתכנון הבא אם יש משימות עתידיות, והיומן מופיע תחתיו.

נבדקו פתיחת בקשת שינוי מתזכורת קיימת ופתיחת שיחה מתוך טופס תזכורת חדשה ברוחב 390px עם נתוני דמה. גרסה 1.5.1 מוגשת מהמחשב ומותקנת בטלפון.

## בדיקה

בנייה של Web ושל Android 1.5 עברה. בוצעה סקירה חזותית ממוקדת ברוחב 390px בעזרת נתוני דמה במסך הבית, במשימות, בחדר הבקרה ובהגדרות במצב בהיר. זו סקירת עיצוב, ונפרדת מבדיקת שליחת הודעות, יומן או כלי מודל עם נתונים אמיתיים.

השרת המקומי במחשב מגיש את 1.5. חבילת Android נחתמה באותה תעודה של 1.4, וגרסה 1.5 נשמרה כקובץ APK בשולחן העבודה. לאחר שהטלפון חזר להתחבר, העדכון הותקן בטלפון ונבדק שהמכשיר מדווח על גרסה 1.5.

## הנחיות ImageGen

**חדר הבקרה** [האיור לשימוש באפליקציה](../../ui/public/bina-core.webp)

> Use case: stylized-concept. Create an original 3:2 landscape hero image for Bina, a Hebrew local assistant’s control room. Picture a suspended, unmistakably brain-shaped neural core made of fine luminous optical fibres, glass filaments and a few pearl nodes. Front view, two distinct hemispheres, sculptural and airy, centred horizontally, with a fine connection between hemispheres. Brain fills about 66% of the width and 77% of height, generous edges for mobile cropping. Deep blue-black background (#08101c) fading almost to black at all edges. Most filaments luminous mint and ice-blue, with a faint iris-violet field behind the structure, small warm-white light at the centre. Exceptional restrained editorial art direction, crisp detail and realistic glow, high dimensional depth. It must look premium and intentional with a confident silhouette, not medical anatomy, not a human head, not a globe, no scan lines, no wire labels, no extra objects. Background and art only. No text, no letters, no callouts, no UI, no watermark.

**האייקון** [קובץ המקור השקוף](../../ui/art/bina-emblem.png)

> Use case: logo-brand. A bold app launcher glyph for the bilingual local AI assistant Bina. Design one sculptural geometric symbol based on the uppercase Hebrew letter ב (bet): a broad horizontal top that curves down on the right, a horizontal foot, and a deliberate, open left side. Build the mark from TWO chunky, smoothly folded ribbons of luminous frosted jade and ice-blue glass with a single narrow navy seam between them. Very clear silhouette at 24 pixels, even weight, high contrast, central and front-facing, friendly and premium as a little desktop instrument. The accent at one ribbon edge may be a tiny muted violet reflection. Square composition, centered mark occupies 64% of the width and 61% of the height. Background is genuinely transparent; it will be placed on an ink navy adaptive-icon plate. No framed square, no star, no extraneous nodes, no realistic brain, no Latin lettering, no caption, no watermark. No detached decoration or long glow outside the silhouette.
