// The first screen and the complete Reader share a single toolbar.
// Keep this module independent of the catalogue and detail views.
const icons={
 grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
 chart:"M3 3v18h18M7 16l4-5 4 2 6-8M16 5h5v5",
 calendar:"M4 5h16v16H4zM4 10h16M8 3v4m8-4v4",
 chevron:"m15 5-7 7 7 7",
 compass:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM16.5 7.5l-3 6-6 3 3-6z",
 person:"M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
 path:"M9 4h11M9 12h11M9 20h11M4 6v4m0 4v4M6 4a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm0 8a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm0 8a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z",
 search:"M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM16 16l6 6",
 filter:"M3 5h18M6 12h12m-9 7h6",
 share:"M12 15V3m-5 5 5-5 5 5M5 11H3v10h18V11h-2",
 download:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
 link:"M10 13a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
 school:"m2 9 10-5 10 5-10 5L2 9Zm4 3v5q6 4 12 0v-5m4-3v7",
 bus:"M5 16V6q0-3 3-3h8q3 0 3 3v10q0 3-3 3H8q-3 0-3-3ZM5 7h14M5 13h14M8 16h.1M16 16h.1M7 19v2m10-2v2",
 house:"m2 11 10-8 10 8M5 10v11h5v-7h4v7h5V10",
 key:"M9 12a6 6 0 1 1 4 3l-2 2H8v3H3v-3l6-5ZM16 8h.1",
 leaf:"M4 17C0 4 14 8 20 3c2 13-4 20-14 16M3 21l11-10",
 music:"M9 17V6l12-3v11M9 17a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0Zm12-3a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0Z",
 receipt:"M5 21V3l3 2 4-2 4 2 3-2v18l-3-2-4 2-4-2-3 2ZM9 10h6m-6 4h4",
 wallet:"M4 8q-2-3 2-4h12v4M4 8h17v12H5q-2 0-2-2V7m18 5h-5v4h5",
 council:"M2 9 12 3l10 6H2Zm3 3v5m7-5v5m7-5v5M2 21h20",
 job:"M3 7h18v13H3zM9 7V4h6v3M3 12h18m-9 0v3",
 shop:"M3 10l2-6h14l2 6a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0Zm2 3v7h14v-7m-9 7v-4h4v4",
 shield:"M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM9 11l2 2 4-4",
 book:"M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",

 down:"M6 9l6 6 6-6",layers:"m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5",
 areas:"M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16M15 5v16",
 photo:"M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 16l6-6 5 5 2-2 5 5M16 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
 info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6M12 7v.5",
 users:"M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
 help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.8c-1 .5-1 1.2-1 2.2M12 17h.01",
 bulb:"M9 18h6m-5 3h4M9 15c0-3-4-3-4-8a7 7 0 1 1 14 0c0 5-4 5-4 8Z",
 time:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
 bookmark:"M6 3h12v18l-6-4-6 4Z",
 arrow:"M20 12H4m7-7-7 7 7 7",back:"M4 12h16m-7-7 7 7-7 7",
 pin:"M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
 doc:"M14 2H5v20h14V7l-5-5v6h5M9 12h6m-6 4h5",close:"m6 6 12 12M18 6 6 18",plus:"M12 4v16M4 12h16",
 open:"M9 3H3v6m12-6h6v6m-6 12h6v-6M3 15v6h6",
 list:"M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",check:"m4 12 5 5 11-11",talk:"M20 10.5c0 4.6-3.6 8-8 8-1.3 0-2.5-.2-3.5-.7L3 20l1.7-5.3a8 8 0 1 1 15.3-4.2"
};
const ic=k=>'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[k]+'"/></svg>';
const mark='<svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="var(--brand)" rx="12"/><path d="M8 16 20 9l12 7H8Zm2 12h20M8 31h24M12 19v6m5.3-6v6m5.4-6v6m5.3-6v6" fill="none" stroke="var(--on)" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const button=(a,html,cls="",attrs="")=>'<button type="button" class="'+cls+'" data-do="'+a+'" '+attrs+'>'+html+'</button>';
export {ic, mark, button};

export const esc=value=>String(value??"").replace(/[&<>"']/g,c=>({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);

const chatIcon=`<svg viewBox="0 0 38 38" aria-hidden="true">
     <path fill="#dcd7ff" d="M26 12c5 0 9 4 9 10 0 3-1 5-3 7l1 6-7-3h-4c-4 0-8-3-9-7Z"/>
     <path fill="#6551bb" d="M13 6h5c7 0 12 5 12 11 0 7-5 12-12 12h-5l-8 4 1.5-7.4C4 24 2 21 2 17.3 2 11 6.5 6 13 6Z"/>
     <path fill="#9775e0" stroke="white" stroke-width="1.8" d="M29-.3C30.1 5 30.8 6 36.4 7.2 31 8.7 30.3 9 29 15c-1.5-5.4-2-6.2-7.5-7.8C27 6 27.5 5 29-.3Z"/>
     <g fill="white"><circle cx="10" cy="17.7" r="1.55"/><circle cx="16" cy="17.7" r="1.55"/><circle cx="22" cy="17.7" r="1.55"/></g>
    </svg>`;
const sendIcon='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20V4M4.8 11.4 12 4l7.2 7.4"/></svg>';

export function controls(t,selection,modal,start) {
  const field=modal?(t.doc?"sourceDraft":"infoDraft"):"draft";
  const wide=selection&&!start&&!modal&&t.wide;
  return `<form class="search" role="search" autocomplete="off" data-field="${field}"
    ${selection?`data-decision="${esc(selection.label)}"`:""}>
    <div class="search-field"${wide?' data-search-scope="wide"':""}>${start?`<button type="button" data-starters aria-label="דוגמאות לשאלות" title="דוגמאות לשאלות" aria-expanded="false" aria-controls="${field}-suggestions">${chatIcon}</button>`:chatIcon}
      ${start?'<button class="tiny soft" type="button" data-clear-area hidden><span></span> ×</button>':""}
      <button type="button" class="tiny soft" data-scope-note ${wide?"":"hidden"} aria-label="חזרה לחיפוש בבחירה הנוכחית">כל היישוב ×</button>
      ${start?'<span class="home-query">':""}
      <textarea dir="auto" rows="1" aria-label="שאלה או חיפוש" aria-controls="${field}-suggestions" ${start?'aria-describedby="query-hint"':""}
        enterkeyhint="send" placeholder="מה תרצו לדעת?">${esc(t[field]||"")}</textarea>
      ${start?'<small id="query-hint">שאלו שאלה, הקלידו כתובת או בחרו מקום במפה</small></span>':""}
      <button type="submit" class="solid" aria-label="חיפוש ושליחת שאלה" title="שליחת שאלה">${sendIcon}</button>
    </div>
    <span class="sr-only" role="status" aria-atomic="true"></span>
    <section id="${field}-suggestions" class="suggestions" aria-label="הצעות לחיפוש" hidden></section></form>`;
}

export function identityButton(){
  return button("account",`<svg viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="9.4"/><circle cx="12" cy="9.5" r="3.1"/>
    <path d="M5.5 18.7c1.8-5 11.2-5 13 0"/></svg><b aria-hidden="true"></b>`,
    "account",'aria-haspopup="dialog" aria-controls="identity"');
}

export const shareButton=button("share",ic("share")+"<span>שיתוף</span>","soft share",
  'aria-label="שיתוף" title="שיתוף תמונת מצב" aria-haspopup="dialog" aria-controls="share"');

// Reuse the Reader welcome illustration on local, non-map surfaces.
export const town=`<svg class="town" viewBox="0 0 370 140" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="2" aria-hidden="true">
          <circle cx="100" cy="56" r="39" fill="#f9d89e" stroke="none"/>
          <path d="M0 80Q60 35 118 79T246 67T370 78V140H0Z" fill="#d9d5fb" stroke="none"/>
          <path d="M12 121H357M37 121V78L71 51L105 78V121M48 83H61V98H48ZM78 83H90V121H78ZM104 121V65H138V121M139 121V48H227V121M130 48L183 19L236 48ZM158 57V110M174 57V110M192 57V110M208 57V110M147 111H220M229 121V81L257 60L287 81V121M240 90H252V106H240ZM264 90H276V106H264ZM318 121V73M304 86Q283 86 307 46Q320 13 333 48Q355 87 332 87Z"/>
          <path d="M8 130H105M123 130H277M291 130H348" opacity=".42"/>
        </svg>`;

export function header({search,city,updates,discover,identify,tabs}){
  const brand=button("home",mark+"הרשות שלי","logo",'aria-label="לדף הבית"');
  const dot=`<span class="update-dot" role="img" aria-label="יש עדכונים" ${updates?"":"hidden"}></span>`;
  const tools=`<div class="tools">
    ${button("discover",ic("compass")+"<span>גילוי</span>","soft discover",
      'aria-label="גילוי"'+(discover?' aria-current="page"':''))}
    ${shareButton}
    ${button("saved",ic("bookmark")+"<span>מעקב</span>"+dot,"soft watches",'aria-label="מעקב" title="מעקב" aria-haspopup="dialog" aria-controls="panel"')}
    ${identify?identityButton():""}</div>`;
  // Set the phone layout before insertion, including when restoring saved tabs.
  const strip=!tabs?"":`<nav class="strip" ${tabs.length>=3?"data-compact":""} aria-label="נושאים ושאלות פתוחים">
    ${tabs.join("")}
    ${button("new",ic("plus"),"add-tab",'aria-label="פתיחת לשונית חדשה" title="לשונית חדשה"')}
    ${button("topics-list",ic("list")+tabs.length,"topics-list",`aria-label="כל הנושאים הפתוחים (${tabs.length})" aria-haspopup="dialog" aria-controls="open-topics"`)}
  </nav>`;
  return `<div class="bar"><div class="site-name">${brand}<span class="city">${esc(city)}</span></div>
    ${search}${tools}</div>${strip}`;
}
