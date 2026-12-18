import {statistics} from './national-statistics.js?v=1';

// Values and locations are read from the same reviewed edition. The exporter
// checks each required period, geography, unit and number before writing it.
const {series,sources}=statistics;
const local=(metric,period)=>series[metric][period].local;
const country=(metric,period)=>series[metric][period].national;
const format=(value,digits=0)=>value.toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits});
const change=(end,start,digits=1)=>format(100*(end-start)/start,digits)+'%';
const signed=value=>value>0?'+'+format(value):format(value);
const years=[2022,2023,2024];
const annualSources=(first,last=first)=>Object.entries(series[first]).map(([period,start])=>{
  const end=series[last][period];
  const range=start.cell.split('!')[1]+(start===end?'':'–'+end.cell.split('!')[1]);
  return ['הלמ״ס · '+period+' · גיליון 2 · '+range+' (Excel)',sources[start.source].url];
});
const starts=['הלמ״ס · סיכום 2025 · לוח א׳, עמ׳ 7',sources['construction.pdf'].url+'#page=7'];
const waste=['הלמ״ס · לוח 4 · גיליונות 2023–2025, שורות 14, 227–228 (Excel)',sources['waste.xlsx'].url];
const profile=['ביטוח לאומי · נתוני קצרין מול כלל הארץ',sources['btl.html'].url];
const savedProfile=['ביטוח לאומי · עותק הנתונים שנבדקו','66e1131cfd0efd7439d3d131d8c6e102cc96e18937923ad58ad11e5fb94c19af'];
const balance=(age,year)=>local('arrivals_'+age,year)-local('departures_'+age,year);
const water=(metric,year)=>Math.round(1000*local(metric,year));
const waterGrowth=metric=>format(water(metric,2024)-water(metric,2022));
const pupils=period=>local('primary_students',period)+local('secondary_students',period);
const careDate='2026-11-01';

// Reviewed editorial snapshots. Keep IDs stable. Update reviewed and coverage on
// recheck. Only prepend a history entry when the answer materially changes.
// Local citations are full published SHA-256 keys, never positions in a feed.
const byCity={
  'municipality-katzrin':[
    {
      id:'housing', topic:'בנייה ודיור', reviewed:'18.12.2026',
      title:'כמה דירות התחילו לבנות בקצרין ואיך השתנה הקצב לעומת הארץ?',
      answer:`ב־2025 החלה בקצרין בנייתן של ${format(local('dwelling_starts',2025))} דירות, לעומת ${local('dwelling_starts',2024)} בשנה הקודמת. בקצרין מספר ההתחלות גדל פי ${format(local('dwelling_starts',2025)/local('dwelling_starts',2024))} בקירוב. בארץ כולה נרשמה עלייה של ${change(country('dwelling_starts',2025),country('dwelling_starts',2024))}.`,
      coverage:'התחלות בנייה בכל קצרין ובארץ בשנים 2022–2025 לפי סיכום הלמ״ס מ־19.3.2026, לצד תוכניות ומועדי אכלוס של רובע 12.',
      comparison:{
        title:'מספר הדירות שהחלה בנייתן בכל שנה',
        columns:['שנה','קצרין','כל הארץ'],
        rows:[...years,2025].map(y=>[String(y),format(local('dwelling_starts',y)),format(country('dwelling_starts',y))]),
        note:`בין 2024 ל־2025 נוספו בקצרין ${format(local('dwelling_starts',2025)-local('dwelling_starts',2024))} התחלות בנייה. היחס בין השנים גבוה במיוחד כי ב־2024 התחילו לבנות מעט דירות. כל ארבע השנים נלקחו מאותו פרסום, כי הלמ״ס מעדכנת גם נתונים משנים קודמות.`,
        sources:[starts]
      },
      sections:[
        {
          title:'כמה מזה שייך לרובע 12?',
          text:'בתוכנית לרובע 12 הוצגו 1,642 דירות לאורך כמה שלבים. נתון ההתחלות של הלמ״ס מכסה את כל קצרין בשנה אחת. חלוקה של מספר ההתחלות במספר הדירות בתוכנית לא תיתן את אחוז הביצוע ברובע.',
          sources:[['תוכנית רובע 12 · יולי 2025 · עמ׳ 47','16c19eaf4fcf56269ded57930084066635bece5d42749a3b6ed306450c1137a0',47],starts]
        },
        {
          title:'מתי התושבים יצטרכו שירותים בשכונה?',
          text:'במאי 2026 צפה ראש המועצה שכ־400 משפחות יעברו לרובע ב־2027. בנובמבר הציג היזם צפי לאכלוס שלב א׳ ברבעון הראשון של 2028. אלה תחזיות שעשויות להתייחס לבניינים שונים. לתכנון גנים וקווי אוטובוס חשוב לדעת מתי ייכנסו משפחות לכל רחוב.',
          sources:[['מליאה 360 · עמ׳ 16','532bb0095ded894973623af971b8e956cb05d076c2abb0f899a26f866216a2a9',16],['מצגת היזם · 30.11.2026 · עמ׳ 20','2a132daca31b26d067c087ecbaae13a96d68723dd0f30cab6f50665e05e46a1c',20]]
        }
      ],
      nextTitle:'איך עוקבים אחרי המעבר מבנייה לאכלוס?',
      next:'כדאי להשוות בכל רבעון את מספר הדירות שבנייתן הסתיימה למספר הדירות שנמסרו למשפחות, בחלוקה לשכונות.',
      records:['intake-kz-planning-5866-1-2023','intake-kz-planning-5734-2-2023'],
      questions:['katzrin/district12:phase-a-starts','katzrin/district12:form-2','katzrin/district12:occupancy-dates','katzrin/district12:physical-progress'],
      history:[['18.12.2026','השוואת התחלות הבנייה בקצרין ובארץ מול תוכנית הרובע ותחזיות האכלוס.']]
    },
    {
      id:'moves', topic:'אוכלוסייה והגירה פנימית', reviewed:'18.12.2026',
      title:'מי עובר לקצרין ומי עוזב, ואיך זה משתנה לפי גיל?',
      answer:`ב־2024 עברו לקצרין מיישובים אחרים ${local('net_internal',2024)} אנשים יותר משעזבו אותה. עד גיל 14 נוספו במאזן ${balance('0_14',2024)} ילדים, ואילו מגיל 15 עד 29 עזבו ${-balance('15_29',2024)} צעירים יותר משהגיעו.`,
      coverage:'מעברים בין יישובים בישראל בשנים 2022–2024, לפי גיל. המאזן הכולל כולל את כל הגילים ואינו כולל לידות, פטירות והגירה מחו״ל או לחו״ל.',
      comparison:{
        title:'מעברים בין קצרין ליישובים אחרים בארץ',
        columns:['שנה','נכנסו','יצאו','מאזן'],
        rows:years.map(y=>[String(y),format(local('arrivals',y)),format(local('departures',y)),signed(local('net_internal',y))]),
        note:`בכל שלוש השנים הגיעו יותר אנשים משעזבו. בין 2022 ל־2024 ירד מספר הנכנסים ב־${local('arrivals',2022)-local('arrivals',2024)} ומספר היוצאים ירד ב־${local('departures',2022)-local('departures',2024)}. הירידה החדה יותר בכניסות מסבירה מדוע המאזן הצטמצם.`,
        sources:annualSources('net_internal','departures')
      },
      sections:[
        {
          title:'מאזן המעברים לפי גיל',
          columns:['שנה','עד גיל 14','מגיל 15 עד 29'],
          rows:years.map(y=>[String(y),signed(balance('0_14',y)),signed(balance('15_29',y))]),
          note:`ב־2024 הגיעו ${local('arrivals_15_29',2024)} צעירים ועזבו ${local('departures_15_29',2024)}. באותה שנה הגיעו ${local('arrivals_0_14',2024)} ילדים ועזבו ${local('departures_0_14',2024)}. הטבלה מתארת שתי קבוצות גיל נבחרות. אי אפשר ללמוד ממנה למה אנשים עברו.`,
          sources:annualSources('arrivals_0_14','departures_15_29')
        },
        {
          title:'מה ישתנה כשמשפחות יעברו לרובע 12?',
          text:`ב־2024 נרשמו עוד ${local('within_authority',2024)} שינויי כתובת בתוך קצרין. הם אינם נספרים בטבלת הכניסות והיציאות. גם התחזית ל־400 משפחות ברובע ב־2027 כוללת משפחות שכבר גרות בקצרין. מעבר שלהן עשוי לשנות את הביקוש לגן בשכונה בלי להגדיל את מספר הילדים ביישוב.`,
          sources:[annualSources('within_authority')[2],['מליאה 360 · 31.5.2026 · עמ׳ 16','532bb0095ded894973623af971b8e956cb05d076c2abb0f899a26f866216a2a9',16]]
        }
      ],
      nextTitle:'אילו נתונים כדאי להשוות בשנה הבאה?',
      next:'את הכניסות והיציאות בכל קבוצת גיל לאורך שנה שלמה. כך אפשר לראות אם הפער אצל הצעירים נמשך גם כשנוספות דירות.',
      records:['intake-kz-marketing-616-334','intake-kz-golan-development-debate'],
      questions:['katzrin/golan-growth-funds:growth-sources','katzrin/golan-growth-funds:residents','katzrin/town-marketing:homes','katzrin/district12-school:families-in-town'],
      history:[['18.12.2026','בדיקת מאזן המעברים הכולל ולפי גיל מול התחזית לקליטת משפחות ברובע 12.']]
    },
    {
      id:'water', topic:'מים וגינון ציבורי', reviewed:'18.12.2026',
      title:'איפה גדלה צריכת המים יותר, בבתים או בגינות הציבוריות?',
      answer:`בין 2022 ל־2024 גדלה צריכת המים בגינון הציבורי בקצרין ב־${waterGrowth('public_gardens')} מ״ק ובמגורים ב־${waterGrowth('residential')} מ״ק. ב־2024 סך הצריכה בבתים עדיין היה גדול פי שלושה בערך מהצריכה בגינות.`,
      coverage:'שלושה שימושים במים לפי הלמ״ס בשנים 2022–2024. דוח מי התנור ל־2025 מכסה את כלל השימושים בקצרין.',
      comparison:{
        title:'צריכת מים שנתית בקצרין במ״ק',
        columns:['שנה','מגורים','מוסדות הרשות','גינון ציבורי'],
        rows:years.map(y=>[String(y),...['residential','municipal_institutions','public_gardens'].map(m=>format(water(m,y)))]),
        note:`צריכת המים בגינון עלתה ב־${change(water('public_gardens',2024),water('public_gardens',2022),0)} לעומת ${change(water('residential',2024),water('residential',2022),0)} במגורים. במוסדות הרשות נוספו ${waterGrowth('municipal_institutions')} מ״ק. הלמ״ס מפרסמת באלפי מ״ק, ולכן הכפלנו ב־1,000. אלה שלושה שימושים מתוך כלל הצריכה ביישוב.`,
        sources:annualSources('residential','public_gardens')
      },
      sections:[
        {
          title:'מה ההבדל בין השקיה לפחת מים?',
          text:'מים שנמכרו להשקיה נכללים במכירות התאגיד. ב־2025 קנתה מי התנור לקצרין 1,734,632 מ״ק ומכרה 1,580,191 מ״ק לכל השימושים יחד. לפער של 154,441 מ״ק, כ־8.9% מהכמות שנקנתה, קוראים פחת. מהפער לבדו אי אפשר לדעת כמה מים אבדו בנזילות.',
          sources:[['מי התנור · דוח 2025 · רכישות, מכירות ופחת · עמ׳ 4','4caedf7fc179462e8d5b471f4a587a316c33cc618e0b317a088d5e843767c501',4]]
        },
        {
          title:'מה לבדוק אם החשבון הביתי עלה?',
          text:'בבניין משותף מחלקים בין הדירות גם את הפער בין המד הראשי לסכום הקריאות בדירות. בדקו בחשבון את הצריכה הפרטית ואת הפרשי המדידה בנפרד. השקיית גינת הבניין עשויה להופיע בהפרש הזה, בנפרד מהגינון הציבורי ברחבי קצרין.',
          sources:[['מי התנור · הפרשי מדידה בבניין · עמ׳ 9','4caedf7fc179462e8d5b471f4a587a316c33cc618e0b317a088d5e843767c501',9]]
        }
      ],
      nextTitle:'איך בודקים אם ההשקיה התייעלה?',
      next:'משווים את כמות המים לכל דונם מושקה בתקופות עם תנאי מזג אוויר דומים. תוספת גינות יכולה להגדיל את הצריכה הכוללת גם אם הצריכה לדונם ירדה.',
      records:['intake-kz-hatanur-appointment-338','intake-kz-hatanur-dividend-316'],
      questions:['katzrin/water:loss','katzrin/water:shared','katzrin/water:household','katzrin/water-representation:board'],
      history:[['18.12.2026','השוואת שלושה שימושים במים ובדיקת ההבדל בין צריכה, פחת והפרשי מדידה.']]
    },
    {
      id:'waste', topic:'פסולת ומיחזור', reviewed:'18.12.2026',
      title:'כמה פסולת נאספת לתושב בקצרין לעומת הארץ, ואיזה חלק מועבר למיחזור?',
      answer:`ב־2025 נאספו בקצרין ${format(local('waste_daily',2025),2)} ק״ג פסולת לתושב ביום, לעומת ${format(country('waste_daily',2025),2)} ק״ג בארץ. זה פער של כ־${change(local('waste_daily',2025),country('waste_daily',2025),0)}. למיחזור ולהשבה הועברו ${format(local('transfer_share',2025),1)}% מהפסולת בקצרין, לעומת ${format(country('transfer_share',2025),1)}% בארץ.`,
      coverage:'פסולת ביתית ומסחרית שנאספה בשנים 2023–2025. ההשוואה מתחילה ב־2023, אז השתנה חישוב המיחזור האורגני. בלוח הלמ״ס מופיעה כוכבית ליד 2025 ללא הסבר.',
      comparison:{
        title:'כמה נאסף בקצרין וכמה הועבר למיחזור ולהשבה?',
        columns:['שנה','נאספו בטונות','הועברו בטונות','חלק שהועבר'],
        rows:[2023,2024,2025].map(y=>[String(y),format(local('waste_total',y)),format(local('transferred',y)),format(local('transfer_share',y),1)+'%']),
        note:`ב־2023 וב־2025 הועברו כ־${format(local('transferred',2025))} טונות בכל שנה. ב־2025 נאספו בסך הכול כ־${format(local('waste_total',2025)-local('waste_total',2023))} טונות יותר, ולכן החלק שהועבר קטן. הנתון מתאר כמות שנשלחה לטיפול. כמות החומר שמוחזר בסוף התהליך עשויה להיות קטנה יותר.`,
        sources:[waste,['הלמ״ס · עותק הלוח שנבדק (Excel)','efc8d6c04fea63dfadcef125a9aecd918646ee3597da6af346a2766a9a4fbacb']]
      },
      sections:[
        {
          title:'כמה ק״ג נאספו לתושב ביום?',
          columns:['שנה','קצרין','כל הארץ'],
          rows:[2023,2024,2025].map(y=>[String(y),format(local('waste_daily',y),2),format(country('waste_daily',y),2)]),
          note:`גם אחרי חלוקה במספר התושבים, נרשמה בקצרין עלייה של ${change(local('waste_daily',2025),local('waste_daily',2024))} מ־2024 ל־2025. המדד כולל גם פסולת מעסקים, וייתכן שנכללה פסולת מרשויות אחרות. הוא אינו מודד כמה השליכה משפחה ממוצעת.`,
          sources:[waste]
        },
        {
          title:'מה אפשר לייחס לפחים הכתומים?',
          text:`בדצמבר 2024 התקבלה ההמלצה במכרז לפינוי אריזות מהפחים הכתומים. ב־2025 עלה שיעור ההעברה למיחזור ולהשבה ב־${format(local('transfer_share',2025)-local('transfer_share',2024),1)} נקודות אחוז לעומת 2024. הנתון מסכם את כל סוגי הפסולת יחד, ולכן אי אפשר לייחס את העלייה כולה לאריזות.`,
          sources:[['מכרז 40/2024 · החלטה על פינוי אריזות · עמ׳ 2','0d5873ab16788f71acc8cb1b21ce126b8d61da37cef1bb4c235c1ed4b009de35',2],waste]
        }
      ],
      nextTitle:'איך מודדים את תרומת הפחים הכתומים?',
      next:'משווים את משקל האריזות שנאספו בקצרין מדי חודש לפני תחילת השירות ואחריה, בנפרד מהקרטון, הנייר ושאר הפסולת.',
      records:['intake-kz-cardboard-paper-offer','intake-kz-orange-packaging-acceptance'],
      questions:['katzrin/cardboard-collection:waste-trend','katzrin/cardboard-collection:weight-share','katzrin/orange-packaging:orange-impact','katzrin/orange-packaging:which'],
      history:[['18.12.2026','השוואה ארצית של כמות הפסולת לתושב ובדיקת השינוי במשקל ובשיעור ההעברה לטיפול.']]
    },
    {
      id:'earnings', topic:'שכר ותעסוקה', reviewed:'18.12.2026',
      title:'מה פער השכר בין קצרין לכלל הארץ, ואיפה רואים אותו?',
      answer:`ב־2025 השכר הממוצע לשכיר בקצרין היה ${format(local('employee_pay',2025))} ש״ח לחודש עבודה, נמוך ב־${format(country('employee_pay',2025)-local('employee_pay',2025))} ש״ח מהממוצע הארצי. שיעור המשתכרים עד שכר מינימום היה כמעט זהה, ואילו שיעור מקבלי השכר הגבוה מאוד היה קטן יותר בקצרין.`,
      coverage:'נתוני הכנסה ושכר לשנת 2025 של הביטוח הלאומי לפי יישוב, לצד החלטת המועצה על תשתיות באזור התעשייה.',
      comparison:{
        title:'שכר והכנסה ממוצעים ב־2025 בש״ח',
        columns:['למי','קצרין','כל הארץ'],
        rows:[['שכיר לחודש עבודה','employee_pay'],['עצמאי לחודש','self_employed_income']].map(([label,m])=>[label,format(local(m,2025)),format(country(m,2025))]),
        note:`השכר הממוצע לשכיר בקצרין נמוך ב־${format(100*(1-local('employee_pay',2025)/country('employee_pay',2025)),1)}% מהממוצע הארצי. אצל עצמאים הנתון הוא הכנסה חודשית. לכל שורה בסיס חישוב משלה, ולכן כדאי להשוות את קצרין לארץ בתוך אותה שורה.`,
        sources:[profile,savedProfile]
      },
      sections:[
        {
          title:'מה רואים בשני קצות טבלת השכר?',
          columns:['חלק מהשכירים','קצרין','כל הארץ'],
          rows:[['עד שכר מינימום','up_to_minimum'],['מעל פי ארבעה מהשכר הממוצע','above_four_times']].map(([label,m])=>[label,format(local(m,2025),1)+'%',format(country(m,2025),1)+'%']),
          note:'שכר גבוה של קבוצה קטנה יכול להעלות את הממוצע. שני הנתונים האלה אינם מראים מהו השכר באמצע ההתפלגות או איזה חלק מהפער מוסבר על ידי מקבלי השכר הגבוה.',
          sources:[profile,savedProfile]
        },
        {
          title:'מה הקשר להשקעה באזור התעשייה?',
          text:'בדצמבר 2023 אישרה המועצה תוספת של 5,097,054 ש״ח לתשתיות באזור התעשייה, מתקציב משרד הכלכלה והתעשייה. השכר לפי יישוב מתאר את התושבים, שחלקם יכולים לעבוד מחוץ לקצרין. כדי לבדוק מה הוסיפה ההשקעה המקומית צריך לזהות את העסקים והמשרות באזור עצמו.',
          sources:[['מליאה 336 · תקציב פיתוח 350 · עמ׳ 17–18','3ba717124c50389b50e6e85f541499ce4794341f4ab89677255d2ab75ca0ad96',17],profile]
        }
      ],
      nextTitle:'איך אפשר לעקוב אחרי השינוי בשוק העבודה?',
      next:'כדאי להשוות את פער השכר באותן הגדרות משנה לשנה ולצדו לבדוק כמה משרות חדשות מאוישות בידי תושבי קצרין ובאילו ענפים.',
      records:['intake-kz-industry-infrastructure','intake-kz-tech-5525-extension'],
      questions:['katzrin/industry:business','katzrin/industry:jobs','katzrin/industry:jobs-from-land','katzrin/industrial-workspace:delivery'],
      history:[['18.12.2026','השוואת שכר והכנסה מול הארץ ובדיקת הקשר להחלטת הפיתוח באזור התעשייה.']]
    },
    {
      id:'schools', topic:'דיור וחינוך', reviewed:'18.12.2026',
      title:'האם יהיו מספיק מקומות בבתי הספר כשהשכונות החדשות יתאכלסו?',
      answer:`בין תשפ״ב לתשפ״ד נוספו בבתי הספר בקצרין ${pupils('2023/24')-pupils('2021/22')} תלמידים, מהם ${local('secondary_students','2023/24')-local('secondary_students','2021/22')} בחינוך העל־יסודי. ברובע 12 ניתן היתר ל־24 כיתות בבית ספר יסודי. כדי לדעת למי יהיה מקום צריך לבדוק כל שכבת גיל בנפרד.`,
      coverage:'תלמידים במוסדות בקצרין בארבע שנות לימוד עד תשפ״ד, ותוכניות בנייה ואכלוס עד נובמבר 2026.',
      comparison:{
        title:'איפה גדל מספר התלמידים?',
        columns:['שנת לימודים','יסודי','על־יסודי','סך הכול'],
        rows:[['2020/21','731','697','1,428'],...Object.keys(series.primary_students).map(period=>[
          period,format(local('primary_students',period)),format(local('secondary_students',period)),format(pupils(period))
        ])],
        note:`מתשפ״ב עד תשפ״ד גדל מספר התלמידים ביסודי ב־${local('primary_students','2023/24')-local('primary_students','2021/22')}. מספר הכיתות ביסודי עלה מ־${local('primary_classes','2021/22')} ל־${local('primary_classes','2023/24')} ובעל־יסודי מ־${local('secondary_classes','2021/22')} ל־${local('secondary_classes','2023/24')}. בתשפ״ד קצרין קלטה תלמידים בזמן המלחמה. הספירה היא לפי מקום הלימודים וכוללת גם מי שגרים מחוץ ליישוב.`,
        sources:[
          ['הלמ״ס · נתוני 2020/21 · עמ׳ 2','https://www.cbs.gov.il/he/publications/doclib/2023/local_authorities21_1919/935_4100.pdf#page=2'],
          ...annualSources('primary_classes','secondary_students')
        ]
      },
      sections:[
        {
          title:'כמה משפחות יעברו ומתי?',
          text:'בתוכנית לרובע 12 הוצגו 1,642 דירות. עד סוף ספטמבר 2026 דיווח היזם על מכירת 550 דירות. משפחה שקנתה דירה יכולה להמתין למפתח או לעבור מתוך קצרין.',
          sources:[['רובע 12 · מצגת מיולי 2025 · עמ׳ 47','16c19eaf4fcf56269ded57930084066635bece5d42749a3b6ed306450c1137a0',47],['דוח היזם לרבעון השלישי של 2026 · עמ׳ 3','9d984488ab58925a77154c338d90d3940d9cfc840c52b4a68eefd4a37544e912',3]]
        },
        {
          title:'שני מועדים מתייחסים להיקפים שונים',
          text:'במאי 2026 צפה ראש המועצה שכ־400 משפחות יעברו לרובע ב־2027, כולל משפחות מקומיות. בנובמבר הציג היזם צפי לאכלוס שלב א׳ ברבעון הראשון של 2028. לא ברור אם שתי התחזיות עוסקות באותם בניינים.',
          sources:[['מליאה 360 · 31.5.2026 · עמ׳ 16','532bb0095ded894973623af971b8e956cb05d076c2abb0f899a26f866216a2a9',16],['מצגת ברזאני · 30.11.2026 · עמ׳ 20','2a132daca31b26d067c087ecbaae13a96d68723dd0f30cab6f50665e05e46a1c',20]]
        },
        {
          title:'מה ההיתר אומר למשפחה?',
          text:'ההיתר מדצמבר 2025 מתאר את המבנה. לתחילת העבודות נדרש אישור נפרד, ומועד פתיחת בית הספר עוד לא אומת. נתוני הלימודים כוללים גם ילדים מחוץ ליישוב. אי אפשר להסיק מהם כמה מקומות פנויים בכל שכבה או כמה ילדים יירשמו ברובע.',
          sources:[['היתר 5876 · 15.12.2025 · עמ׳ 1','56272f522e92340922021722100aaee9820e22109794111bd2a6b4f4113ba7fb',1]]
        }
      ],
      next:'נוכל להשוות ביקוש למקומות זמינים כשיהיו מועדי מסירת דירות בפועל, רישום לפי שכבת גיל ואזור רישום, ומועד פתיחה עם מספר הכיתות שיאוישו בצוותי הוראה.',
      records:['intake-kz-licensing-5688-2-2024','intake-kz-golan-development-debate'],
      questions:['katzrin/district12-school:registration','katzrin/district12-school:pupil-change','katzrin/district12:occupancy-dates','katzrin/district12-school:phase-a-access'],
      history:[['18.12.2026','נוספו נתוני תשפ״ב ומספר הכיתות. ההשוואה מראה באיזה שלב חינוך התרכזה התוספת.'],['18.12.2026','בדיקה ראשונה של נתוני הלימודים מול ההיתר ותחזיות האכלוס.']]
    },
    {
      id:'finance', topic:'הכנסות ושירותים', reviewed:'18.12.2026',
      title:'עד כמה קצרין תלויה במדינה, וכמה כסף פנוי לשירותים חדשים?',
      answer:'ב־2025 הגיעו כ־68 אגורות מכל שקל בתקציב הרגיל ממקורות ממשלתיים. חלקה של המדינה ירד מעט לעומת 2024. מהדוחות לבדם קשה לדעת כמה כסף אפשר להפנות לשירות חדש.',
      coverage:'ביצוע בפועל בשנים 2023–2025 לפי דוחות כספיים מבוקרים. התקציב שאושר ל־2026 הוא תוכנית.',
      comparison:{
        title:'הכנסות התקציב הרגיל במיליוני ש״ח, במחירי כל שנה',
        columns:['שנה','ממשלה','עצמיות','סך הכול','חלק המדינה'],
        rows:[['2023','64.212','35.375','99.587','64.48%'],['2024','79.727','36.107','115.834','68.83%'],['2025','81.791','38.850','120.641','67.80%']],
        note:'חילקנו את ההכנסות מהממשלה בסך ההכנסות בכל שנה. ב־2025 ההכנסות העצמיות גדלו ב־2.743 מיליון ש״ח וההכנסות מהממשלה גדלו ב־2.064 מיליון. חלקה של המדינה ירד ב־1.03 נקודות אחוז ועדיין היה גבוה מב־2023.',
        sources:[['דוח כספי מבוקר 2024 · עמ׳ 30','fcf81e43c9ffd4e25f708fbbb7f12a274bad4fa4bb76d2534ea8127ffb4fca27',30],['דוח כספי מבוקר 2025 · עמ׳ 30','4012543d4242cbd98f51b3415cd97409189a2a21a9074617475f6e6628db76d4',30]]
      },
      sections:[
        {
          title:'כמה גדלה ההוצאה אחרי עליית המחירים?',
          text:'ההוצאה בתקציב הרגיל עלתה מ־115.583 מיליון ש״ח ב־2024 ל־120.422 מיליון ב־2025, עלייה של 4.19%. אחרי התאמה למדד המחירים לצרכן (חלוקה ב־1.031) העלייה היא כ־1.05%. עלויות המועצה עשויות להשתנות אחרת מהמדד. בלי נתוני אוכלוסייה שנתיים ממוצעים בני השוואה, קשה לדעת מה השתנה בהוצאה לתושב.',
          sources:[['דוח 2025 · ביצוע התקציב הרגיל · עמ׳ 6','4012543d4242cbd98f51b3415cd97409189a2a21a9074617475f6e6628db76d4',6],['הלמ״ס · מדד המחירים לצרכן · לוח 4.2','https://www.cbs.gov.il/he/publications/Madad/DocLib/2026/price06a/a4_2_h.pdf#page=1']]
        },
        {
          title:'איך ייתכנו גם עודף וגם פער במימון?',
          text:'ב־2025 נותר בתקציב הרגיל עודף של 219 אלף ש״ח. בתקציבי הפיתוח שולמו 65.908 מיליון ש״ח והתקבלו 59.810 מיליון, פער של 6.098 מיליון ש״ח. ההפרש יכול לנבוע גם ממועדי קבלת הכסף לפרויקטים שנמשכים כמה שנים.',
          sources:[['דוח 2025 · תקציב רגיל ופיתוח · עמ׳ 6–7','4012543d4242cbd98f51b3415cd97409189a2a21a9074617475f6e6628db76d4',6]]
        },
        {
          title:'כמה מהיתרה בבנק אפשר להוציא?',
          text:'מתוך 25.759 מיליון ש״ח בבנקים, 13.830 מיליון יועדו למטרות מסוימות. נשארו בחישוב 11.929 מיליון ש״ח. גם מהסכום הזה ייתכן שצריך לשלם לספקים ולעמוד בהתחייבויות קיימות.',
          sources:[['דוח 2025 · ביאור ליתרות בבנקים · עמ׳ 14','4012543d4242cbd98f51b3415cd97409189a2a21a9074617475f6e6628db76d4',14]]
        }
      ],
      next:'פירוט ההתחייבויות, הכספים המיועדים ומועדי התשלום והגבייה יעזור להעריך כמה אפשר להוציא עכשיו. כדי לדעת אם אפשר לממן שירות קבוע צריך גם תחזית הכנסות והוצאות לשנים הבאות.',
      records:['intake-kz-revised-budget-2025','intake-kz-operating-budget-2026'],
      questions:['katzrin/budget:reliance','katzrin/budget:development','katzrin/budget:education-share','katzrin/annual-audits:available-cash'],
      history:[['18.12.2026','השוואה ראשונה של מקורות ההכנסה, ההוצאות והיתרות עד סוף 2025.']]
    },
    {
      id:'streets', topic:'שכונות ותשתיות', reviewed:'18.12.2026',
      title:'האם גם הרחובות הוותיקים נהנים מהבנייה החדשה?',
      answer:'חלק מהמימון לשיקום הרחובות קשור לשיווק הדירות ברובע 12. יש דיווח על תחילת עבודות בציון ובסוסיתא, אך עדיין חסר תיעוד שמראה אילו מקטעים הושלמו ונמסרו לתושבים.',
      coverage:'החלטות משנת 2021 ואילך, דיווחי מליאה ודוחות התקשרויות של משרד הבינוי והשיכון עד הרבעון השלישי של 2026.',
      comparison:{
        title:'כמה נרשם בחשבוניות בארבע הזמנות השיקום?',
        columns:['מספר הזמנה','סכום ההזמנה בש״ח','חשבוניות מצטברות בש״ח'],
        rows:[['4502214315','6,250,000','6,250,000'],['4502362828','6,250,000','6,250,000'],['4502547151','6,250,000','1,562,500'],['4502658801','6,250,000','3,125,000']],
        note:'סכמנו פעם אחת לכל הזמנה את הנתון המצטבר האחרון שמצאנו. סכום החשבוניות הוא 17,187,500 ש״ח מתוך 25 מיליון, שהם 68.75% מערך ארבע ההזמנות. החשבוניות אינן מלמדות כמה מהעבודות הושלמו או כמה שולם לקבלנים.',
        sources:[['משרד השיכון · רבעון 1 של 2025 · שתי ההזמנות הראשונות, שורות 6567 ו־8018, עמודות M ו־O (Excel)','9b058c0f1f56af9629f147e244fcdb062413fe5c91b848cfe2d94640db58eea4'],['משרד השיכון · רבעון 3 של 2026 · שתי ההזמנות האחרונות, שורות 7246 ו־8134, עמודות M ו־O (Excel)','423f8e79dd0f31f8f05ee05a4bb2a01077af39c9e81b5dd4588f156d2a002a3f']]
      },
      sections:[
        {
          title:'איך השכונה החדשה קשורה לשיקום?',
          text:'במאי 2022 הציג הגזבר מימון לשלב הראשון. בהזמנה נפרדת בסך 15 מיליון ש״ח תיאר משרד השיכון מימון מוקדם על חשבון השיווק ברובע 12. לא כללנו אותה בארבע ההזמנות בטבלה. טרם אומת אם הכסף הוחזר מתקבולי השיווק.',
          sources:[['מליאה 323 · מאי 2022 · עמ׳ 6','c2888c961f93a4d81c60e348e4db632a4550fd148f11972385066109e5cad423',6],['משרד השיכון · הזמנה 4502170162 · שורה 6122 (Excel)','9b058c0f1f56af9629f147e244fcdb062413fe5c91b848cfe2d94640db58eea4']]
        },
        {
          title:'מה השתנה בתוכנית הממשלתית?',
          text:'בדצמבר 2024 הגדילה הממשלה את מסגרת השיקום מ־50 ל־54 מיליון ש״ח. בתוכה גדל רכיב של 25 מיליון ל־29 מיליון. אי אפשר לשייך את התוספת לרחוב מסוים או לחבר את סכומי המסגרת וההזמנות בלי לדעת מה כלול בכל אחד מהם.',
          sources:[['החלטת ממשלה 864 · עמ׳ 8','b11c4b068b47b498048edc86b4cd8d8470d163d893b7e871653e34eb4c5a60ec',8],['החלטת ממשלה 2566 · דצמבר 2024 · עמ׳ 19','a880de0f81624fd89aab4d677380f9a00d86f708c5929b359a826b9c67b74857',19]]
        },
        {
          title:'מה ידוע ברמת הרחוב?',
          text:'ב־25 ביוני 2025 דיווח ראש המועצה על התחלת עבודות ברחובות ציון וסוסיתא והזכיר את בטרה כשלב הבא. הדיווח אינו מפרט מה נמסר בכל כתובת. ייתכן שנעשו מאז עבודות נוספות.',
          sources:[['מליאה 351 · 25.6.2025 · עמ׳ 3','6d8d879ff6ca04aac527df6023a02384e473c51b0708f07db5a42598a0d6c7c3',3]]
        }
      ],
      next:'הזמנת עבודה לפי רחוב ומקטע, חשבון סופי ופרוטוקול מסירה יאפשרו לבדוק מה בוצע ומתי נפתח המקטע לשימוש.',
      records:['intake-kz-veteran-infrastructure-opening','intake-kz-veteran-infrastructure-july-2022','intake-kz-veteran-infrastructure-2023','intake-kz-veteran-infrastructure-2024','intake-kz-veteran-infrastructure-2025'],
      questions:['katzrin/streets:schools-and-streets','katzrin/streets:invoice-total','katzrin/streets:streets-delivery','katzrin/streets:balance-29'],
      history:[['18.12.2026','חיבור ראשון בין החלטות המימון, ארבע ההזמנות ודיווחי השטח.']]
    },
    {
      id:'seniors', topic:'גיל שלישי ורווחה', reviewed:'18.12.2026',
      title:'מה משתנה עבור תושבים ותיקים ומשפחות שמטפלות בהם?',
      answer:`בנובמבר 2026 קיבלו ${local('care_snapshot',careDate)} תושבים גמלת סיעוד. המועצה פרסמה מכרז למרכז יום עם הסעות, ארוחות וטיפול אישי. מועד הפתיחה טרם אומת. משפחה שצריכה סיוע עכשיו יכולה לפנות למחלקה לשירותים חברתיים.`,
      coverage:'שירותי קהילה מ־2021, מקבלי גמלת סיעוד בסוף כל שנה בשנים 2022–2024 ובנובמבר 2026, ומכרז ההפעלה מדצמבר 2026.',
      comparison:{
        title:'כמה תושבים קיבלו גמלת סיעוד?',
        columns:['מועד','מקבלי גמלה בקצרין'],
        rows:[...years.map(y=>['סוף '+y,format(local('care_year_end',y))]),['1.11.2026',format(local('care_snapshot',careDate))]],
        note:`מסוף 2022 עד סוף 2024 נוספו ${local('care_year_end',2024)-local('care_year_end',2022)} מקבלי גמלה, עלייה של ${change(local('care_year_end',2024),local('care_year_end',2022))}. הנתון מנובמבר 2026 הוא בדיקה נפרדת של הביטוח הלאומי. מספר מקבלי הגמלה אינו מעיד כמה מהם ביקשו מקום במרכז היום.`,
        sources:[...annualSources('care_year_end'),profile,savedProfile]
      },
      contact:['המחלקה לשירותים חברתיים','https://katsrin.com/שירותים-חברתיים/','04-6969646'],
      sections:[
        {
          title:'מה חלקם של בני 65 ומעלה בקצרין?',
          text:`לפי הביטוח הלאומי, ב־1 בנובמבר 2026 נמנו בקצרין ${format(local('age_65_plus',careDate))} בני 65 ומעלה. חלקם באוכלוסייה היה ${local('age_65_share',careDate)}% לעומת ${country('age_65_share',careDate)}% בכלל הארץ. הספירה לפי גיל כוללת גם תושבים שאינם מקבלים גמלת סיעוד.`,
          sources:[profile,savedProfile]
        },
        {
          title:'2021 · אילו שירותים כבר תוארו?',
          text:'המועצה דיווחה על מועדונים ועל תוכנית קהילה תומכת. מרכז יום שמציע גם טיפול אישי עשוי להקל על משפחות במשך חלק מיום העבודה. דוח 2021 אינו מלמד אילו מסגרות פנויות כיום.',
          sources:[['דוח לתושב · שירותים חברתיים · עמ׳ 9','a766e89b47f918e11cd1302e0123c4608c178cc7629a550926924136c039694a',9]]
        },
        {
          title:'2023–2024 · מתכנון לבנייה',
          text:'ביולי 2023 אישרה המועצה תקציב בלתי רגיל (תב״ר 614) לתכנון בית הוותיקים. ביולי 2024 קיבל ראש המועצה את המלצת ועדת המכרזים לבנייה. אלה שלבים בדרך להקמת המבנה.',
          sources:[['מליאה 334 · יולי 2023 · עמ׳ 4','7e49d77f7c9e5e546138053cbe79e16cf28157a5c859dbe7073d78a6160c7d00',4],['מכרז בנייה 10/2024 · עמ׳ 2','8091aff202cc2f9c81a84550876ce370a980d57c31ab3401df6276c9f3bc907c',2]]
        },
        {
          title:'דצמבר 2026 · מה אמור מרכז היום להציע?',
          text:'ב־9 בדצמבר פורסם מכרז למפעיל. מתוכננות שש שעות פעילות בימים א׳ עד ה׳ לתושבי קצרין והמועצה האזורית גולן, כולל הסעות, ארוחות, פעילות חברתית וטיפול אישי. ההפעלה תלויה בהשלמת המבנה ובאישור משרד הרווחה. הקבלה נבחנת לכל אדם בנפרד.',
          sources:[['פרסום המכרז באתר המועצה','https://katsrin.com/bids/578/'],['מכרז הפעלה 105/2026 · עמ׳ 3–4','434fe73ee9b9fe12e1b8031cf4ae2e1c1ea6a2743529acb9b2e011d8671e1f3b',3]]
        },
        {
          title:'למה אי אפשר לתכנן לפי התאריך במכרז?',
          text:'בשער ובסעיף 10.4 מופיע 6 בינואר 2027, ובסעיף 8.2 מופיע 2 בדצמבר 2026. שני התאריכים מתייחסים להגשת הצעות של מפעילים. מועד פתיחה למשפחות לא אומת.',
          sources:[['מכרז ההפעלה · מועדי הגשה · עמ׳ 6','434fe73ee9b9fe12e1b8031cf4ae2e1c1ea6a2743529acb9b2e011d8671e1f3b',6]]
        }
      ],
      next:'הודעה על בחירת מפעיל, אישור הפעלה ומועד הרשמה יראו מתי אפשר לפנות. מספר המקומות לתושבי קצרין, זמני ההמתנה ומסלולי האיסוף יקבעו למי השירות נגיש בפועל.',
      records:['intake-kz-senior-centre-budget-614','intake-kz-senior-centre-construction-acceptance','intake-kz-senior-centre-capital-update'],
      questions:['katzrin/senior-day-centre:service','katzrin/senior-day-centre:which-street','katzrin/senior-day-centre:operator-deadline','katzrin/senior-day-centre:catchment'],
      history:[['18.12.2026','נוספו נתוני מקבלי גמלת סיעוד והשוואה של חלקם של בני 65 ומעלה לארץ.'],['18.12.2026','בדיקה ראשונה של הדרך משירותי הקהילה למכרז להפעלת מרכז יום.']]
    }
  ]
};

export function insightUrl(city,id=''){
  const url=new URL('/progress-timeline/',location.origin);
  url.searchParams.set('municipality',city);
  url.searchParams.set('section',id?'insights-'+id:'insights');
  return url.href;
}

// Rechecks that leave the answer intact do not change its revision.
export const insightRevision=entry=>entry&&entry.history[0][0]+'-'+entry.history.length;

export function sourceUrl(data,[,key,page]){
  if(key.startsWith('https://'))return key;
  const doc=data.source_copies?.[key];
  if(doc==='doc-'+key.slice(0,20))return '/context-api/corpus-source/'+doc+(page?'#page='+page:'');
}

// Never transfer an answer to another municipality or substitute a different
// edition of a cited document. A missing dependency withholds just that answer.
export function cityQuestions(city,data){
  const entries=Object.hasOwn(byCity,city)?byCity[city]:[];
  if(!data||!entries.length)return entries;
  const issues=new Set(data.issues.filter(i=>i.city===city).map(i=>i.id));
  return entries.filter(entry=>
    [entry.comparison,...entry.sections].filter(Boolean).every(block=>block.sources.every(s=>sourceUrl(data,s)))&&
    entry.questions.every(id=>data.questions.some(q=>q.city===city&&q.id===id&&!q.detail?.awaiting_source_review))&&
    entry.records.every(id=>data.records.some(r=>r.id===id&&issues.has(r.issue)&&r.is_decision&&r.original_live)));
}
