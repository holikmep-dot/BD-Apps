// Service worker: receives Web Push messages (overdue reminders) and opens the app when tapped.
self.addEventListener('install',e=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',()=>{});   // network only (keeps data always live); required by some browsers for installability
self.addEventListener('push',e=>{
  let d={title:'Pipeline',body:''};
  try{d=e.data?e.data.json():d}catch(x){d={title:'Pipeline',body:e.data?e.data.text():''}}
  e.waitUntil(self.registration.showNotification(d.title||'Pipeline',{body:d.body||'',icon:'/icon-192.png',badge:'/icon-192.png',tag:d.tag||undefined,renotify:!!d.tag,data:{url:d.url||'/'}}));
});
self.addEventListener('notificationclick',e=>{
  e.notification.close();const u=(e.notification.data&&e.notification.data.url)||'/';
  e.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(ws=>{
    for(const w of ws){if(w.url.includes(u)&&'focus' in w)return w.focus()}
    for(const w of ws){if('focus' in w){if('navigate' in w)w.navigate(u);return w.focus()}}
    return self.clients.openWindow(u)}));
});
