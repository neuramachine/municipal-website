// Editorial comparisons. Every observation identifies the exact published copy
// and page. Item keys express editorial scope, never a text or topic match.
const council="doc-6d8d879ff6ca04aac527", earlier="doc-7e49d77f7c9e5e546138";
const january="doc-f315e4bad4a1d4689097", july="doc-5b34c5e7cb80a5465b68";
const november="doc-65a7eaee1fe1c578c427", register="doc-041cbc893c1517c0db7c";
const tender="doc-434fe73ee9b9fe12e1b8", award="doc-8091aff202cc2f9c81a8";

// Question copy is checked against the revision of the answer and its sources.
// These public summaries and alternate question titles are usable only
// while questionCards verifies the full published answer and sources.
const residentBriefs=[
  {
    id:"katzrin/yovel-daycare:opening",
    revision:"e2ac0044a567560dc87f3bf15c53fd32525b697e0a653ef19e976cd541433b68",
    guide:{
      heading:"פתיחת המעון ברובע היובל",
      also:["service-question:katzrin/early-years"],
      title:"מדריך להורים · מעונות יום בקצרין",steps:[
        ["question:katzrin/yovel-daycare:local-centres","אילו מעונות מופיעים ברשימות?"],
        ["service-question:katzrin/early-years","למי פונים לבירור מקום פנוי?"],
        ["question:katzrin/yovel-daycare:monthly-fee","כמה משלמים אחרי סבסוד?"],
        ["question:katzrin/yovel-daycare:application","איך בודקים בקשה שהוגשה?"]
      ],decisions:[
        ["question:katzrin/yovel-daycare:first-budget","כמה אושר בתחילת הפרויקט?"],
        ["question:katzrin/yovel-daycare:handover","מה חסר לפני פתיחת המעון?"]
    ]
    },
    title:"מתי ייפתח המעון המתוכנן ברובע היובל?",
    label:"מעון יום",where:"רובע היובל · רובע 11",whenLabel:"מכרז הבנייה",when:"54/2026",
    discovery:"לקראת רישום ילדים",subjects:["מעון יום"],aliases:["מתי ייפתח המעון ביובל?","מתי אפשר יהיה לרשום ילדים למעון ביובל?"],
    whatLabel:"מתי נפתחת ההרשמה?",what:"עדיין אין במקורות שנבדקו מועד מאומת לפתיחת המעון או לרישום ילדים.",
    whoLabel:"מה כבר קרה?",who:"פורסם מכרז לבניית המעון והמקווה ברובע 11.",
    hook:"מה עדיין חסר?",why:"עשרת חודשי הבנייה נספרים מקבלת צו התחלת העבודה. לא נמצא צו מתוארך. לרישום דרושים גם מפעיל והודעה על מועד הפתיחה וקבוצות הגיל.",
    primary:{part:1,source:0,page:13},support:"מה קובע המכרז?"
  },
  {
    id:"katzrin/streets:existing-homes",
    revision:"0485409be6d988b4f1970b3298d02880af2bd1464cd9601d0e7fffaac94fad76",
    title:"כמה דירות חדשות באמת נוספו בנווה ובגמלא?",
    label:"תכנון ובנייה",where:"גמלא ונווה",whenLabel:"שנת התוכניות",when:"2025",
    discovery:"לפני בדיקת מגרש",subjects:["גמלא","נווה"],
    sourceFeatures:[
      {zone:"zone-24427",id:"plan-220-1120864",lead:"what"},
      {zone:"zone-24428",id:"plan-220-1120856",lead:"who"}
    ],
    what:"בגמלא הספירה עלתה מ־534 ל־550 בעקבות הסדרה של 16 דירות קיימות. השינוי הזה לא מעיד על בניית 16 דירות חדשות.",
    whoLabel:"ומה בנווה?",who:"בנווה בוטלו 18 דירות שלא נבנו והוסדרו 15 דירות קיימות. הספירה ירדה מ־579 ל־576.",
    hook:"מה המשמעות למגרש שלי?",why:"מיקום בשכונה לבדו אינו מספיק. צריך לבדוק את גבולות התוכנית בתשריט ואת טבלת הזכויות לפי מספר התוכנית שעל השער.",
    primary:{part:0,source:0,page:2},support:"איך השתנתה הספירה?"
  },
  {
    id:"katzrin/gamla-access:pupil-access",
    revision:"b82325416c1d4ae4294f2660a53b6e4bf01a33317db39b537f45d6934104969f",
    guide:{
      heading:"נגישות בבית הספר גמלא",
      also:["service-question:katzrin/service-access-places"],
      title:"מדריך לבירור נגישות",steps:[
        ["service-question:katzrin/service-access-places","אילו אתרים רשומים כנגישים?"],
        ["comparison-question:katzrin/access-outing","איך מתכננים יציאה נגישה?"],
        ["service-question:katzrin/service-access-help","למי פונים ברווחה לסיוע?"]
      ],decisions:[
        ["question:katzrin/gamla-access:installed","מה התקדם בהנגשת גמלא?"],
        ["comparison-question:katzrin/protection-schools","מה תוקצב להנגשה בבתי הספר?"]
    ]
    },
    title:"האם תלמיד שצריך מעלית יכול היום לעבור בין הקומות בבית הספר גמלא?",
    label:"נגישות",where:"בית הספר גמלא",whenLabel:"עדכון במליאה",when:"26.08.2025",
    discovery:"לפני הגעה לבית הספר",feature:"schools-213389",
    what:"במסמכים שנבדקו אין אישור שהמעלית זמינה לתלמידים.",
    whoLabel:"מה דווח?",who:"ראש המועצה הזכיר את המעלית לצד עבודות ההרחבה. האישור על השלמת העבודות התייחס לחדרי הטיפול.",
    hook:"מה כדאי לבדוק?",why:"אם נדרש מעבר בין הקומות, כדאי לברר עם בית הספר איזה מסלול נגיש פתוח ביום ההגעה.",
    primary:{part:0,source:1,page:3}
  },
  {
    id:"katzrin/yovel-daycare:money",
    revision:"db7245a1df6d2d09d60c02824c4e51dde08c0343a5ef8ba9f1c241c385ee2d51",
    title:"האם שני מיליון השקלים למעון ולמקווה אושרו פעמיים, ומה קרה ל־3.2 מיליון הנוספים?",
    label:"מימון המעון והמקווה",where:"רובע היובל · רובע 11",whenLabel:"עדכון במליאה",when:"29.07.2025",
    discovery:"מה הובטח ומה שולם",subjects:["מעון יום"],
    what:"אין בסיס לחבר את שני האזכורים של 2 מיליון ש״ח ל־4 מיליון. ביולי דווח על עוד 3.2 מיליון ש״ח שצפויים להתקבל.",
    whoLabel:"מה מקור הכסף?",who:"בינואר וביולי הוזכר מימון מאותו משרד לאותו מעון ומקווה.",
    hook:"איך מוודאים שהכסף הגיע?",why:"צריך לבדוק את הרשאות המימון ואת תאריכי התקבולים והתשלומים בכרטסת הפרויקט.",
    primary:{part:1,source:0,page:11}
  }
];
export const questionBriefs=[
  ...residentBriefs,
  {
    id:"katzrin/north-sport:funds",
    revision:"19d0da418b541098e60ed29dbbe813f2b596d165724d5876324424dbb8d1675e",
    title:"כמה מהתקציב לפיתוח קצרין הובטח למתחם הספורט בצפון?",
    label:"תקציב ופיתוח",where:"צפון קצרין",whenLabel:"החלטת הממשלה",when:"16.04.2026",
    whatLabel:"מה הוחלט?",
    what:"ההחלטה לא קובעת סכום נפרד למתחם בצפון. היא מזכירה קריית ספורט אזורית כחלק מתקציב של 27.8 מיליון ש״ח לפיתוח קצרין בשנים 2026–2027, בלי לציין את מיקומה.",
    who:"לתושבים ולספורטאים שמחכים למתקני ספורט חדשים בצפון קצרין.",
    hook:"למה זה חשוב?",whyIcon:"bulb",
    why:"אותו תקציב מיועד גם לשוק העירוני, למבני ציבור ולתשתיות. חלוקת הכסף תלויה באישור תוכנית העבודה של המועצה.",
    primary:{part:1,source:0,page:82}
  }
];

// Shortcuts from specific published questions. For revision-bound briefs
// keep the guide on the brief itself so it expires with the reviewed copy.
export const residentGuides={
  "question:katzrin/district12-school:opening-together":{
    heading:"בית הספר ברובע 12",
    also:["service-question:katzrin/service-school-register","service-question:katzrin/service-school-contact"],
    title:"מדריך לרישום ולשיבוץ",steps:[
      ["service-question:katzrin/service-school-register","איפה נרשמים לגן או ליסודי?"],
      ["service-question:katzrin/service-school-contact","מי מטפל בשיבוץ לגנים?"],
      ["comparison-question:katzrin/safely-to-school","איך בודקים את הדרך לבית הספר?"]
    ],decisions:[
      ["question:katzrin/district12-school:registration","האם היתר בנייה מבטיח מקום?"],
      ["question:katzrin/district12-school:parallel","האם האכלוס תלוי בבית הספר?"]
    ]
  },
  "question:katzrin/district12:housing-readiness":{
    heading:"מעבר לרבעים 12 ו־13 עם ילדים",
    also:["service-question:katzrin/service-new-family"],
    title:"מדריך למשפחה שעוברת לקצרין",steps:[
      ["service-question:katzrin/service-new-family","מי מלווה משפחות חדשות?"],
      ["service-question:katzrin/early-years","מי עוזר למצוא מסגרת עד גיל 3?"],
      ["service-question:katzrin/service-school-register","איפה נרשמים לגן או ליסודי?"],
      ["comparison-question:katzrin/arrival-language","איך מקבלים עזרה בתרגום?"]
    ],decisions:[
      ["question:katzrin/district12:occupancy-dates","למה פורסמו מועדי אכלוס שונים?"],
      ["question:katzrin/district12:move-year","איזה מועד חשוב לשנת הלימודים?"]
    ]
  },
  "question:katzrin/district12:building-growth-map":{
    heading:"תכנון דירות ברובע הנחלים",
    also:["service-question:katzrin/service-plan-view","service-question:katzrin/service-planning-visit"],
    title:"מדריך לבדיקת בנייה ליד הבית",steps:[
      ["comparison-question:katzrin/build-near-home","איך בודקים מה מתוכנן לידי?"],
      ["service-question:katzrin/service-plan-view","איפה מעיינים בתוכניות?"],
      ["service-question:katzrin/service-planning-visit","מתי יש קבלת קהל בהנדסה?"]
    ],decisions:[
      ["question:katzrin/district12:permits-by-phase","לאילו מגרשים כבר ניתן היתר?"],
      ["question:katzrin/district12:affordable-share","כמה דירות מיועדות למחיר מטרה?"]
    ]
  },
  "question:katzrin/gaps:lighting-result":{
    heading:"דיווח על תקלה בתאורת הרחוב",
    also:["service-question:katzrin/service-report","service-question:katzrin/formal-complaint"],
    title:"מדריך לדיווח על מפגעים",steps:[
      ["service-question:katzrin/service-report","איך מדווחים על מפגע ברחוב?"],
      ["service-question:katzrin/formal-complaint","מה עושים אם הפנייה לא נפתרה?"],
      ["question:katzrin/street-cleaning:hotline","מתי מטפלים בדיווח על לכלוך?"]
    ],decisions:[
      ["question:katzrin/street-lighting:responsibility","מי אחראי לתאורת הרחוב?"],
      ["question:katzrin/gaps:bid-bond","מה בודקים אחרי פסילת המכרז?"]
    ]
  },
  "comparison-question:katzrin/open-business":{
    heading:"פתיחת עסק בקצרין",
    also:["service-question:katzrin/service-business","service-question:katzrin/service-business-property","service-question:katzrin/service-business-yard"],
    title:"מדריך לרישוי עסק",steps:[
      ["service-question:katzrin/service-business","איך מגישים בקשה לרישיון?"],
      ["service-question:katzrin/service-business-property","איפה מוצאים את מספר הנכס?"],
      ["service-question:katzrin/service-business-yard","איך מבקשים להציב ציוד בחצר?"]
    ],decisions:[
      ["question:katzrin/trade:plots","כמה מגרשים פנויים לעסקים?"],
      ["map-question:industry-plan","למה מספר המגרשים במפה שונה?"]
    ]
  },
  "question:katzrin/tax:measured-bill":{
    heading:"שטח הנכס ותעריף הארנונה",
    also:["service-question:katzrin/service-bill-help","service-question:katzrin/service-mail-bill"],
    title:"מדריך לבדיקת חשבון הארנונה",steps:[
      ["service-question:katzrin/service-bill-help","מי יכול להסביר את החשבון?"],
      ["question:katzrin/tax:measured-appeal","עד מתי מגישים השגה על השטח?"],
      ["question:katzrin/tax:zone","איך מזהים את אזור החיוב?"],
      ["service-question:katzrin/service-mail-bill","איך מקבלים חשבון במייל?"]
    ],decisions:[
      ["question:katzrin/tax:area-premium","איך אזור החיוב משפיע על המחיר?"],
      ["question:katzrin/tax:rate","בכמה עלתה הארנונה ב־2026?"]
    ]
  },
  "question:katzrin/senior-day-centre:service":{
    heading:"בית הוותיקים ואפשרויות הסיוע",
    also:["service-question:katzrin/service-seniors","service-question:katzrin/senior-building"],
    title:"מדריך לסיוע לאזרחים ותיקים",steps:[
      ["question:katzrin/senior-day-centre:home-help","איך מבררים על עזרה בבית?"],
      ["service-question:katzrin/service-seniors","מי מציע ליווי סוציאלי לוותיקים?"],
      ["service-question:katzrin/service-social-help","איך פונים לרווחה כמשפחה?"],
      ["service-question:katzrin/senior-building","האם כבר אפשר להגיע למבנה?"]
    ],decisions:[
      ["question:katzrin/senior-day-centre:catchment","האם נקבעה מכסה לתושבי קצרין?"],
      ["question:katzrin/senior-day-centre:operator-deadline","מה המועד במכרז להפעלת המרכז?"]
    ]
  },
  "question:katzrin/streets:invoice-total":{
    heading:"תקציב שיקום הרחובות",
    title:"מדריך למעקב אחר שיקום רחובות",steps:[
      ["service-question:katzrin/service-foi","איך מבקשים מסמך חסר?"],
      ["service-question:katzrin/service-report","איך מדווחים על מפגע ברחוב?"],
      ["question:katzrin/streets:streets-delivery","מה דווח על אפק ובתרה?"]
    ],decisions:[
      ["question:katzrin/streets:old-new","מה הקשר לבנייה ברובע 12?"],
      ["question:katzrin/streets:balance-29","האם התקציב גדל ל־29 מיליון ש״ח?"]
    ]
  },
  "question:katzrin/gamla:friday-price":{
    heading:"פעילות יום שישי ותשלומי הורים",
    also:["service-question:katzrin/service-school-meals","service-question:katzrin/service-preschool-meals"],
    title:"מדריך לתשלומי הורים",steps:[
      ["comparison-question:katzrin/family-costs","אילו תשלומים נפרדים יש?"],
      ["service-question:katzrin/service-school-meals","איך מבקשים הנחה על ארוחות בגן?"],
      ["service-question:katzrin/service-preschool-meals","איך מגישים ויתור על הזנה בגן?"]
    ],decisions:[
      ["question:katzrin/gamla:friday-funding","מי מממן את פעילות יום שישי?"],
      ["question:katzrin/gamla:friday","מה הובטח לילדים בגמלא?"]
    ]
  },
  "renter-question:renter-area-01":{
    heading:"שכירת דירה בקצרין",
    title:"מדריך לבדיקות לפני שכירות",steps:[
      ["renter-question:renter-home-09","כמה ארנונה להוסיף לשכר הדירה?"],
      ["renter-question:renter-home-02","איך בודקים איזה מיגון יש בדירה?"],
      ["renter-question:renter-home-04","איך בודקים אם החניה צמודה?"],
      ["renter-question:renter-area-02","איפה מבררים על רעש מעסקים?"]
    ],decisions:[
      ["question:katzrin/gaps:district-rental","האם תוכננה שכירות לטווח ארוך?"],
      ["question:katzrin/dorms:rents","מה השפעת המעונות על השכירות?"]
    ]
  },
  "comparison-question:katzrin/budget-support":{
    heading:"סיוע למשפחות בהוצאות שוטפות",
    also:["service-question:katzrin/service-social-help"],
    title:"מדריך לבירור סיוע למשפחה",steps:[
      ["service-question:katzrin/service-social-help","איך פונים לשירותי הרווחה?"],
      ["service-question:katzrin/service-school-meals","איך מבקשים הנחה על ארוחות בגן?"],
      ["question:katzrin/tax:income-bands","איך בודקים את מדרגת ההכנסה?"],
      ["question:katzrin/yovel-daycare:monthly-fee","איך סבסוד משפיע על עלות המעון?"]
    ],decisions:[
      ["question:katzrin/tax:discount","האם ההנחה שאושרה אוטומטית?"],
      ["question:katzrin/budget:relief-budget","מה תוקצב להרחבת הזכאות?"]
    ]
  },
  "comparison-question:katzrin/move-without-car":{
    heading:"מגורים בקצרין בלי רכב",
    also:["service-question:katzrin/service-bus-contact"],
    title:"מדריך להתניידות בלי רכב",steps:[
      ["map-question:bus-hours","איפה יש יותר נסיעות בבוקר?"],
      ["map-question:school-and-stop","איפה תחנה ובית ספר קרובים?"],
      ["map-question:weekend","מה משתנה בשבת בבוקר?"],
      ["service-question:katzrin/service-bus-contact","למי פונים כשיש בעיה בקו?"]
    ],decisions:[
      ["question:katzrin/public-core:terminal","איפה מתוכנן מוקד התחבורה?"],
      ["question:katzrin/daliyot-cycle:cancel","מה הוחלט על שביל האופניים?"]
    ]
  },
  "comparison-question:katzrin/student-options":{
    heading:"מגורים לסטודנטים בקצרין",
    title:"מדריך לחיפוש דיור לסטודנטים",steps:[
      ["question:katzrin/dorms:campus-rates","מה המחיר שפורסם לחדר במעונות?"],
      ["renter-question:renter-area-01","אילו מחירי שכירות פורסמו?"],
      ["renter-question:renter-home-09","כמה ארנונה להביא בחשבון?"]
    ],decisions:[
      ["question:katzrin/dorms:housing","איפה מקדמים דיור לצעירים?"],
      ["question:katzrin/dorms:why-halved","למה צומצם מספר המיטות?"]
    ]
  },
  "question:katzrin/health-services:where":{
    heading:"שירותי בריאות ותמיכה בקצרין",
    title:"מדריך לבירור שירותים",steps:[
      ["question:katzrin/health-services:payment","מה ידוע על תשלום במוקד?"],
      ["question:katzrin/health-services:xray","איפה פורסם שירות רנטגן?"],
      ["service-question:katzrin/community-resilience","איך פונים למרכז החוסן?"],
      ["question:katzrin/health-services:pregnancy","איפה דווח על אולטרסאונד להריון?"]
    ],decisions:[
      ["question:katzrin/health-services:night-funding","מה השתנה בשעות הלילה?"],
      ["question:katzrin/health-services:urgent-cost","למי מיועד תקציב ההרחבה?"]
    ]
  },
  "question:katzrin/district12:handover-conditions":{
    heading:"רכישת דירה ובנייה ברובע 12",
    title:"מדריך לבדיקת נכס ובנייה",steps:[
      ["service-question:katzrin/service-plan-view","איפה מעיינים בתוכניות הבנייה?"],
      ["question:katzrin/district12:permits-by-phase","באילו מגרשים ניתן היתר?"],
      ["service-question:katzrin/service-works-start","איך מבקשים אישור לתחילת עבודה?"],
      ["service-question:katzrin/service-rights-transfer","איפה הטופס להעברת זכויות?"]
    ],decisions:[
      ["question:katzrin/district12:occupancy-dates","מדוע מועדי האכלוס שונים?"],
      ["question:katzrin/district12:development-subsidy","במה תלוי סבסוד הפיתוח?"],
      ["question:katzrin/district12:sales-and-delivery","מה ידוע על מכירת הדירות?"]
    ]
  },
  "comparison-question:katzrin/free-weekend":{
    heading:"בילוי עם ילדים בקצרין",
    title:"מדריך לפעילויות עם ילדים",steps:[
      ["question:katzrin/family-park:family-visit","מתי פארק המשפחה פתוח?"],
      ["service-question:katzrin/library-family-hours","מתי אפשר לבקר בספרייה?"],
      ["comparison-question:katzrin/swim-choice","אילו פעילויות מים אפשר לברר?"],
      ["renter-question:renter-area-07","איפה מחפשים חוגים בקהילה?"]
    ],decisions:[
      ["question:katzrin/family-park:late","מה הוחלט על שעות פתיחת הפארק?"],
      ["question:katzrin/family-park:money","למה נועד תקציב הפארק?"]
    ]
  },
  "comparison-question:katzrin/work-near-home":{
    heading:"חיפוש עבודה בקצרין",
    also:["service-question:katzrin/service-job-help"],
    title:"מדריך לתעסוקה מקומית",steps:[
      ["service-question:katzrin/service-job-help","איפה מקבלים עזרה בחיפוש עבודה?"],
      ["question:katzrin/trade:local-employers","אילו מעסיקים לבדוק בטכנולוגיה?"],
      ["question:katzrin/trade:shift","מה לבדוק לפני קבלת משמרת?"],
      ["question:katzrin/business:workspace-address","איפה מבררים על עמדת עבודה?"]
    ],decisions:[
      ["question:katzrin/industry:jobs","כמה משרות נוספו באזור התעשייה?"],
      ["question:katzrin/shamir-building:jobs","מה ידוע על משרות במכון שמיר?"]
    ]
  },
  "question:katzrin/municipal-audit:audit-vote":{
    heading:"שקיפות וביקורת במועצה",
    also:["service-question:katzrin/service-foi"],
    title:"מדריך לפניות ולבקשות מידע",steps:[
      ["service-question:katzrin/service-foi","איך מבקשים מסמך חסר?"],
      ["service-question:katzrin/formal-complaint","איך פונים בתלונה למועצה?"],
      ["comparison-question:katzrin/permits-tracking","איך בודקים אם הטיפול השתפר?"]
    ],decisions:[
      ["question:katzrin/public-complaints:complain-to-whom","מי מונה לטפל בתלונות?"],
      ["question:katzrin/municipal-audit:cycle-paths","מה נבדק לגבי תשלומים לשבילים?"]
    ]
  },
  "question:katzrin/shelter-funding:assistance":{
    heading:"מיגון ומקלטים בבניין משותף",
    title:"מדריך לבירור מיגון וסיוע",steps:[
      ["renter-question:renter-home-02","איך שוכרים בודקים מה המיגון?"],
      ["service-question:katzrin/service-housing-advice","איפה ועד הבית יכול לקבל ייעוץ?"],
      ["service-question:katzrin/service-report","איך מדווחים על מפגע?"]
    ],decisions:[
      ["question:katzrin/shelter-funding:spending","כמה כבר שולם לשיפוץ מקלטים?"],
      ["question:katzrin/shelter-funding:maintenance","מה השתנה בתקציב התחזוקה?"]
    ]
  }
};

const permit={
  label:"היתר",
  title:"מה עוד נדרש כדי להתחיל בבנייה?",
  finding:"בבדיקה ב־12.12.2026 עדיין לא הופיע היתר. מהתיק לבדו אי אפשר לקבוע אם החלו עבודות בשטח או אם הייתה חריגה מלוח הזמנים.",
  facts:[
    ["רשות הרישוי · 3.11.2026","הבקשה אושרה בכפוף לתנאים. ההחלטה מפרטת אילו אישורים דרושים להוצאת היתר.",november,14],
    ["מרשם הבקשות","27 מתוך 32 דרישות סומנו כהושלמו. נותרו אישורי פיקוד העורף, רמ״י וכבאות, דוח קרקע וביסוס ואישור מכון בקרה. האירוע האחרון בעותק הוא מכתב החלטה מ־16 בנובמבר.",register]
  ],
  missing:"כדי לאמת התחלת עבודה צריך היתר חתום ואישור תחילת עבודות. לבדיקת עיכוב דרושים גם לוח זמנים מוסכם ותאריכי הטיפול בכל דרישה."
};
const area={
  label:"שטח",
  title:"האם התכנון הצטמצם בכ־382 מ״ר?",
  finding:"זה הפער החשבוני בין האומדן לבין השטחים בינואר. הגדרות השטח והיקף העבודות עשויים להיות שונים.",
  facts:[
    ["מליאת המועצה · יוני 2025","בדיון על ההרחבה תוארו כ־1,700 מ״ר בשתי קומות.",council,6],
    ["בקשת הרישוי · ינואר 2026","1,128.84 מ״ר שטח עיקרי ועוד 189.28 מ״ר שטחי שירות מסתכמים ב־1,318.12 מ״ר.",january,6],
    ["עדכון הבקשה · יולי 2026","נוספו גם מיגון בבניין הקיים, פיתוח וחניה. אין כאן טבלת שטחים מעודכנת להשוואה.",july,3]
  ],
  missing:"נחוצות טבלת השטחים שעליה התבסס המימון והטבלה המאושרת העדכנית, בחלוקה זהה לשטח עיקרי ולשירות."
};
const money={
  label:"תקציב",
  title:"כמה הוקצה לאגף וכמה שולם בפועל?",
  finding:"כ־8 מיליון ש״ח הוזכרו לבנייה. חיבור שני סעיפי הכיתות היבילות לסכום הזה היה מייחס לאגף גם הוצאות אחרות.",
  facts:[
    ["הכיתות היבילות","הוצגו 240 אלף ש״ח לדרכי נעם ועוד 240 אלף ש״ח לגמלא. אלה שני בתי ספר שונים.",council,5],
    ["מבנה הקבע","ראש המועצה תיאר תקציב של כ־8 מיליון ש״ח להרחבה.",council,6],
    ["ההצבעה","המליאה אישרה יחד את תקציבי הפיתוח שהוצגו. ההחלטה אינה מפרטת תשלומים לקבלן.",council,7]
  ],
  missing:"כדי לחשב ביצוע צריך להשוות את כרטיס התקציב המעודכן של האגף לחוזה, להזמנות השינוי ולתשלומים בפועל."
};
const temporary={
  label:"מבנים יבילים",
  title:"האם הכיתות היבילות נספרו פעמיים?",
  finding:"אי אפשר לחבר את שני המבנים מ־2023 לשלושת המבנים מ־2026 ולספור חמישה. אין כאן זיהוי נפרד של כל מבנה.",
  facts:[
    ["הגזבר · יולי 2023","שני מבנים יבילים כבר הוצבו בדרכי נעם. הגזבר הסביר שהתוספת התקציבית נועדה להשלמת המיגון.",earlier,8],
    ["מליאת המועצה · יוני 2025","בדיון על דרכי נעם הוזכרו 240 אלף ש״ח לשתי כיתות יבילות.",council,5],
    ["רשות הרישוי · נובמבר 2026","הבקשה כוללת הסדרה של שלושה מבנים יבילים קיימים שמשמשים כיתות חוגים.",november,14]
  ],
  missing:"רשימת נכסים עם מזהה לכל מבנה, מועד הצבה ומיקום בתשריט תראה אם מדובר באותן כיתות."
};
const capacity={
  label:"מספר מקומות",
  title:"האם ההרחבה תפתור את המחסור במקומות?",
  finding:"שטח בנוי כולל גם שטחי שירות ומיגון. ספירת כל החדרים ככיתות חדשות תפריז במספר המקומות הנוספים.",
  facts:[
    ["הצורך שהוצג במועצה","בדיון תוארו צפיפות ומחסור במקום. לא הוצגה כאן תחזית תלמידים לפי שכבה.",council,6],
    ["תכנון האגף","הבקשה כוללת שני מרחבים מוגנים ושטחי שירות.",january,6],
    ["הכיתות הקיימות","שלוש הכיתות שנוספו לתיאור הבקשה משמשות כבר לחוגים.",november,14]
  ],
  missing:"צריך להשוות את מספר המקומות המאושרים לפני המעבר ואחריו, בניכוי כיתות שייסגרו, לתחזית הרישום לפי שכבה."
};
const location={
  label:"מיקום",
  title:"למה מופיעים שני מספרי חלקה לאותה בקשה?",
  finding:"מספר הבקשה 4530-7/2025 ומספר תיק הבניין 315/4530 זהים בשני המקורות. מספרי החלקה שונים והסיבה לכך אינה מתועדת כאן.",
  facts:[
    ["פרוטוקול נובמבר","בגוש 201000 מצוינת חלקה 103.",november,14],
    ["מרשם הבקשות","באותו גוש מצוינת חלקה 605.",register]
  ],
  missing:"תכנית העמדה מאושרת ומפת חלקות מעודכנת יאפשרו למקם את האגף בתוך בית הספר."
};
const scope={
  label:"מיגון",
  title:"איזה חלק מהעבודה נוגע לבניין הקיים?",
  finding:"באותה בקשה הורחב המיגון גם לבניין הקיים. החלטות ינואר, יולי ונובמבר מתעדות שלושה שלבים באותו תיק.",
  facts:[
    ["ינואר 2026","תוספת אגף בן שתי קומות עם שני מרחבים מוגנים.",january,6],
    ["יולי 2026","בעקבות דרישת פיקוד העורף נוספה השלמת מיגון בבית הספר הקיים.",july,3],
    ["נובמבר 2026","נוספה הסדרה של כיתות חוגים שכבר היו בשטח.",november,14]
  ],
  missing:"כדי לברר אילו כיתות יושפעו בזמן הבנייה צריך תכנית ביצוע בשלבים וסידורי לימוד מבית הספר."
};

const opening={
  label:"פתיחה",
  title:"מה מפריד בין בחירת קבלן לפתיחת המרכז?",
  finding:"ההחלטה מ־2024 נוגעת לבנייה. כדי לדעת מתי משפחה תוכל להגיע צריך לבדוק בנפרד את מסירת המבנה ואת הפעלת השירות.",
  facts:[
    ["ועדת המכרזים · יולי 2024","ראש המועצה קיבל את המלצת הוועדה במכרז לבניית בית הוותיקים.",award,2],
    ["מכרז ההפעלה · סעיף 3.2","תחילת השירות תלויה בסיום עבודות הבנייה ובהתאמת המבנה.",tender,27],
    ["אישור הפעלה · סעיף 4","הזכייה במכרז כפופה לאישור משרד הרווחה. פרסום המכרז לבדו אינו מעיד שהאישור התקבל.",tender,3]
  ],
  missing:"לצורך הרשמה נחוצים שם המפעיל שנבחר, אישור הפעלה והודעה למשפחות על מועד הקליטה."
};
const dates={
  label:"מועדי המכרז",
  title:"מדוע מופיעים שני מועדים שונים במכרז?",
  finding:"במסמך יש סתירה לגבי המועד להגשת הצעות של מפעילים. אף אחד מהמועדים אינו תאריך פתיחה למשפחות.",
  facts:[
    ["שער המכרז","בטבלת המועדים רשום 6 בינואר 2027 בשעה 12:00.",tender,1],
    ["סעיפים 8.2 ו־10.4","בסעיף 8.2 רשום 2 בדצמבר 2026. בסעיף 10.4 באותו עמוד רשום 6 בינואר 2027.",tender,6]
  ],
  missing:"לזיהוי המועד המחייב צריך לבדוק אם המועצה פרסמה הודעת הבהרה או תיקון למכרז 105/2026."
};
const places={
  label:"מקומות",
  title:"כמה מקומות מובטחים לתושבי קצרין?",
  finding:"המרכז מיועד לשתי רשויות. מספר הזכאים בקצרין לבדו אינו מלמד כמה מקומות יהיו פנויים עבורם.",
  facts:[
    ["אוכלוסיית היעד","המכרז כולל את תושבי קצרין ואת תושבי המועצה האזורית גולן.",tender,1],
    ["היקף השירות · סעיפים 3.5 ו־3.11","מתוכננות שש שעות פעילות ביום, חמישה ימים בשבוע. המזמינה אינה מתחייבת למפעיל לתפוסה מסוימת.",tender,27]
  ],
  missing:"כדי להעריך זמינות דרושים מספר המקומות המאושרים ליום, כללי ההקצאה בין הרשויות ומספר הממתינים בכל רשות."
};

const forecast="doc-532bb0095ded89497362", presentation="doc-2a132daca31b26d067c0";
const sales="doc-9d984488ab58925a7715", school="doc-56272f522e9234092202";
const protocol="doc-4710b169e3bf5ec2845a";
const moveIn={
  label:"מועד האכלוס",
  title:"האם האכלוס נדחה מ־2027 ל־2028?",
  finding:"תחזית אחת מתייחסת למשפחות ברובע, והשנייה לשלב מסוים בפרויקט. בלי התאמה בין הבניינים אי אפשר להסיק שמועד המסירה השתנה.",
  facts:[
    ["מליאת המועצה · מאי 2026","ראש המועצה צפה שכ־400 משפחות ייקלטו ברובע 12 בשנה הבאה. הוא כלל גם תושבי קצרין שיעברו בתוך היישוב.",forecast,16],
    ["מצגת היזם · נובמבר 2026","בשקף על שלב א׳ מופיעות 700 דירות ותחזית אכלוס לרבעון הראשון של 2028.",presentation,20]
  ],
  missing:"כדי לבדוק שינוי במועד יש להשוות שני לוחות מסירה לאותם בניינים. לתכנון שנת לימודים חשוב גם מועד פתיחת בית הספר."
};
const enrollment={
  label:"ביקוש לכיתות",
  title:"כמה תלמידים צפויים להגיע מהדירות שנמכרו?",
  finding:"גם דירה שנמכרה וגם משפחה שעוברת בתוך קצרין עשויות להשפיע על הביקוש בבית הספר החדש. אי אפשר לתרגם את מספר המכירות ישירות לתלמידים חדשים ביישוב.",
  facts:[
    ["דוח היזם · ספטמבר 2026","עד סוף ספטמבר דווח על מכירת 550 דירות בפרויקט בקצרין. מכירה יכולה להקדים את האכלוס.",sales,3],
    ["שלב א׳ · מצגת היזם","במצגת מופיעים כ־547 חוזים חתומים לשלב א׳. אין בסיס לחבר את שני הנתונים, כי הם עשויים לכלול אותן דירות.",presentation,20],
    ["היתר 5876","ההיתר מתאר 24 כיתות בבית ספר יסודי. הוא אינו קובע כמה כיתות ייפתחו בכל שכבה.",school,1]
  ],
  missing:"נדרשים מועדי מסירה, נתוני רישום לפי כתובת ושכבת גיל ומספר הכיתות שייפתחו בפועל בכל שכבה."
};
const footprint={
  label:"שטח בית הספר",
  title:"האם תוספת השטח הגדילה את מספר הכיתות?",
  finding:"בשני המסמכים מופיעות 24 כיתות. הפער החשבוני בשטח הוא 82.23 מ״ר, ואין כאן פירוט שמאפשר לייחס אותו לכיתה נוספת.",
  facts:[
    ["נספח א׳ לפרוטוקול · יולי 2024","בטבלה מופיעים בית ספר בן 24 כיתות בשטח 3,864 מ״ר ותוספת של 129 מ״ר. יחד מתקבלים 3,993 מ״ר.",protocol,25],
    ["היתר 5876 · מגרש 401","בבית הספר בן 24 הכיתות נרשמו 3,518.02 מ״ר עיקריים ו־557.21 מ״ר לשירות. הסכום הוא 4,075.23 מ״ר.",school,1]
  ],
  missing:"נדרשות טבלאות שטחים לפי שימוש ובאותה שיטת מדידה כדי לברר אילו חדרים השתנו."
};
const lastHomes={
  label:"תנאי האכלוס",
  title:"מה צריך לבדוק לגבי 200 הדירות האחרונות?",
  finding:"בנספח יש הבחנה בין היתר לבנייה לבין אישור אכלוס. היתר בית הספר לבדו אינו מעיד שכל התנאים לאכלוס הדירות מולאו.",
  facts:[
    ["נוסח ההחלטה בפרוטוקול","ההחלטה מפנה במפורש לנספחים א׳ וב׳. העותק שנבדק מסומן כפרוטוקול שטרם אושר.",protocol,7],
    ["נספח ב׳","לגבי 200 הדירות האחרונות, הנספח מבחין בין היתרי בנייה למבני הציבור ולמתקני הספורט לבין אישורי אכלוס לאותם מבנים ומתקנים.",protocol,26],
    ["היתר בית הספר","היתר 5876 מתייחס לבית הספר במגרש 401. במסמך עצמו מצוין שנדרש אישור נפרד לתחילת עבודות.",school,1]
  ],
  missing:"כדי לבדוק דירה מסוימת דרושים נוסח התנאים הסופי, זיהוי הדירות שעליהן הם חלים ואישורי האכלוס למבנים ולמתקנים הרלוונטיים."
};

export const studies={
  "insight:schools":[enrollment,moveIn,footprint,lastHomes],
  "insight:event-district12":[lastHomes,moveIn,footprint,enrollment],
  "project:katzrin/district12-school":[footprint,enrollment,lastHomes,moveIn],
  "question:katzrin/district12-school:registration":[enrollment,moveIn,footprint],
  "question:katzrin/district12-school:families-in-town":[moveIn,enrollment],
  "question:katzrin/district12-school:parallel":[lastHomes,moveIn],
  "question:katzrin/district12:occupancy-dates":[moveIn,enrollment,lastHomes],
  "question:katzrin/district12:last-homes":[lastHomes,moveIn],
  "record:intake-kz-licensing-5688-2-2024":[footprint,lastHomes,enrollment],
  "question:katzrin/noam-wing:readiness":[permit,scope,area,money,temporary,capacity],
  "question:katzrin/noam-wing:area":[area,scope,money,capacity],
  "question:katzrin/noam-wing:campus":[location,scope],
  "question:katzrin/noam-wing:change":[scope,temporary,area,permit],
  "question:katzrin/noam-wing:existing":[scope,permit,temporary],
  "project:katzrin/noam-wing":[permit,scope,area,money,temporary,capacity,location],
  "record:intake-kz-noam-wing-jan":[area,scope,capacity],
  "record:intake-kz-noam-wing-jul":[scope,area,permit],
  "record:intake-kz-noam-wing-nov":[temporary,permit,scope,area,capacity,location],
  "record:intake-kz-school-capacity":[money,temporary,capacity],
  "record:intake-kz-noam-tbr-621":[temporary],
  "insight:seniors":[opening,places,dates],
  "project:katzrin/senior-day-centre":[opening,dates,places],
  "question:katzrin/senior-day-centre:service":[opening,dates,places],
  "question:katzrin/senior-day-centre:operator":[opening,dates],
  "question:katzrin/senior-day-centre:operator-deadline":[dates,opening],
  "question:katzrin/senior-day-centre:older-residents":[places,opening],
  "question:katzrin/senior-day-centre:who-served":[places,opening],
  "question:katzrin/senior-day-centre:catchment":[places,opening],
  "record:intake-kz-senior-centre-construction-acceptance":[opening,dates]
};

// Explicit service connections take priority over loose keyword matches.
// An empty list means there is no useful companion question in this edition.
export const serviceConnections={
  "katzrin/service-water":["service-question:katzrin/service-report"],
  "katzrin/service-waste":["service-question:katzrin/service-report","question:katzrin/street-cleaning:hotline"],
  "katzrin/service-school-safety-contact":["service-question:katzrin/school-attendance","service-question:katzrin/service-school-register"],
  "katzrin/service-housing-advice":["question:katzrin/shelter-funding:assistance"],
  "katzrin/school-attendance":["service-question:katzrin/service-school-contact","service-question:katzrin/service-social-help"],
  "katzrin/service-park-ticket":[],
  "katzrin/service-vet":["service-question:katzrin/service-parks-dog"],
  "katzrin/service-parks-dog":["service-question:katzrin/service-vet"],
  "katzrin/library-family-hours":["service-question:katzrin/library-from-home","comparison-question:katzrin/free-weekend"],
  "katzrin/library-from-home":["service-question:katzrin/library-family-hours"],
  "katzrin/parents-workshops":["renter-question:renter-area-07","service-question:katzrin/early-years"],
  "katzrin/service-website-access":["service-question:katzrin/formal-complaint","service-question:katzrin/service-access-help"],
  "katzrin/service-rights-transfer":["service-question:katzrin/service-bill-help","service-question:katzrin/service-planning-visit"],
  "katzrin/service-community-project":["renter-question:renter-area-07","service-question:katzrin/service-new-family"]
};
