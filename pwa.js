/* PWA + phone notifications (Web Push). Include with <script src="/pwa.js"></script>; open the dialog with openPushDialog(). */
(function(){
  const secure=window.isSecureContext;
  if('serviceWorker' in navigator&&secure)navigator.serviceWorker.register('/sw.js').catch(()=>{});
  const ua=navigator.userAgent,isIOS=/iphone|ipad|ipod/i.test(ua)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1),
        standalone=window.matchMedia('(display-mode: standalone)').matches||navigator.standalone===true,
        supported='serviceWorker' in navigator&&'PushManager' in window&&'Notification' in window;
  const b64=s=>{const p='='.repeat((4-s.length%4)%4),r=atob((s+p).replace(/-/g,'+').replace(/_/g,'/'));return Uint8Array.from([...r].map(c=>c.charCodeAt(0)))};
  const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  async function sub(){const r=await navigator.serviceWorker.ready;return r.pushManager.getSubscription()}
  async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})});const j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.error||r.status);return j}
  window.openPushDialog=async function(){
    let o=document.getElementById('pushdlg');if(o)o.remove();o=document.createElement('div');o.id='pushdlg';
    o.style.cssText='position:fixed;inset:0;background:#0f172acc;z-index:99999;display:flex;align-items:center;justify-content:center;padding:14px;font:14px/1.5 system-ui,sans-serif';
    document.body.appendChild(o);const close=()=>o.remove();o.onclick=e=>{if(e.target===o)close()};
    const box=h=>{o.innerHTML=`<div style="background:#fff;color:#0f172a;border-radius:16px;padding:20px;width:min(440px,100%);max-height:92vh;overflow:auto"><div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:17px">📲 Phone notifications</b><button id="pdx" style="border:0;background:none;font-size:20px;cursor:pointer">✕</button></div><div id="pdb" style="margin-top:10px">${h}</div></div>`;document.getElementById('pdx').onclick=close};
    const btn=(id,t,p)=>`<button id="${id}" style="margin:6px 6px 0 0;padding:9px 16px;border-radius:10px;border:1px solid ${p?'#4f46e5':'#d1d5db'};background:${p?'#4f46e5':'#fff'};color:${p?'#fff':'#111'};font-size:14px;cursor:pointer">${t}</button>`;
    let cfg={};try{cfg=await (await fetch('/api/push/config')).json()}catch(e){}
    if(!secure){return box(`<p><b>HTTPS is required.</b> Browsers only allow notifications on secure pages.</p><p>Open the app with its <b>https://</b> address (for Tailscale: run <code>tailscale serve --bg 8000</code> on the server, then use <code>https://&lt;server-name&gt;.ts.net</code>).</p><p style="color:#64748b">Current address: ${esc(location.origin)}</p>`)}
    if(isIOS&&!standalone){return box(`<p><b>iPhone / iPad:</b> notifications work only when the app is added to the Home Screen (iOS 16.4 or newer).</p><ol style="padding-left:20px"><li>Open this page in <b>Safari</b></li><li>Tap <b>Share</b> (square with arrow)</li><li>Tap <b>Add to Home Screen</b> → Add</li><li>Open the <b>Pipeline</b> icon from the Home Screen, sign in, then tap 📲 again</li></ol>`)}
    if(!supported){return box(`<p>This browser does not support push notifications. Use Chrome (Android) or Safari 16.4+ (iPhone, from the Home Screen).</p>`)}
    if(!cfg.supported){return box(`<p><b>Server is not ready.</b> Ask the administrator to run <code>pip install pywebpush</code> on the server and restart the app.</p>`)}
    const draw=async()=>{const s=await sub(),p=Notification.permission;
      if(p=='denied'){return box(`<p><b>Notifications are blocked</b> for this site. Open your browser / phone settings → Site settings (or the app's settings) → Notifications → <b>Allow</b>, then come back here.</p>`)}
      const on=s&&p=='granted';
      box(`<p>${on?'✅ <b>Enabled</b> on this device. You will receive a notification when a working list becomes <b>overdue</b>, when something is assigned to you, and a daily summary at 08:00 (Jakarta).':'Get a notification on this phone when something becomes <b>overdue</b>, when work is assigned to you, plus a daily summary at 08:00 (Jakarta).'}</p><p style="color:#64748b;font-size:12.5px">Registered devices for your account: ${cfg.devices||0}</p>${on?btn('pdt','Send test notification',1)+btn('pdoff','Turn off on this device'):btn('pdon','Enable notifications',1)}<p id="pdm" style="color:#b91c1c"></p>`);
      const m=t=>{const e=document.getElementById('pdm');if(e)e.textContent=t};
      const en=document.getElementById('pdon');if(en)en.onclick=async()=>{try{const perm=await Notification.requestPermission();if(perm!='granted')return draw();const reg=await navigator.serviceWorker.ready;let ss=await reg.pushManager.getSubscription();
          if(!ss){try{ss=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:b64(cfg.key)})}catch(e){const old=await reg.pushManager.getSubscription();if(old)await old.unsubscribe();ss=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:b64(cfg.key)})}}
          await post('/api/push/subscribe',ss.toJSON());cfg=await (await fetch('/api/push/config')).json();draw();setTimeout(()=>post('/api/push/test').catch(()=>0),800)}catch(e){m('Failed: '+e.message)}};
      const t=document.getElementById('pdt');if(t)t.onclick=async()=>{try{await post('/api/push/test');m('');t.textContent='Sent ✓ (check your notifications)'}catch(e){m('Failed: '+e.message)}};
      const f=document.getElementById('pdoff');if(f)f.onclick=async()=>{try{const ss=await sub();if(ss){await post('/api/push/unsubscribe',{endpoint:ss.endpoint});await ss.unsubscribe()}cfg=await (await fetch('/api/push/config')).json();draw()}catch(e){m('Failed: '+e.message)}};
    };draw();
  };
  if(standalone&&supported&&secure&&Notification.permission==='default'&&!localStorage.getItem('pushAsked'))
    fetch('/api/me').then(r=>{if(r.ok){localStorage.setItem('pushAsked','1');setTimeout(()=>window.openPushDialog&&window.openPushDialog(),2500)}}).catch(()=>{});
})();
