"""Phone notifications (Web Push / VAPID). Works on Android (Chrome) and iPhone (iOS 16.4+, app added to Home Screen).
Sends: (1) stored notifications (assignment, PIC change) (2) NEW overdue working lists (07:00-20:59 Jakarta) (3) daily summary at 08:00 Jakarta."""
import json, base64, datetime as dt, threading, time
import worklist
try:
    from pywebpush import webpush, WebPushException
    from py_vapid import Vapid01
    from cryptography.hazmat.primitives import serialization
    OK=True
except Exception:
    OK=False
JKT=worklist.JKT
b64u=lambda b: base64.urlsafe_b64encode(b).rstrip(b'=').decode()
def rows(c,sql,a=()): return [dict(r) for r in c.execute(sql,a)]
def keys(c):
    g={r['k']:r['v'] for r in c.execute("select * from settings where k in ('vapid_pem','vapid_pub')")}
    if OK and ('vapid_pem' not in g or 'vapid_pub' not in g):
        v=Vapid01(); v.generate_keys(); g={'vapid_pem':v.private_pem().decode(),'vapid_pub':b64u(v.public_key.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint))}
        for k,x in g.items(): c.execute('insert or replace into settings values(?,?)',(k,x))
        c.commit()
    return g
def contact(c):
    g={r['k']:r['v'] for r in c.execute("select * from settings where k in ('push_contact','smtp_from')")}
    v=g.get('push_contact') or g.get('smtp_from') or 'admin@example.com'; return v if v.startswith(('mailto:','https://')) else 'mailto:'+v
def send(c,sub,payload):
    if not OK: return False
    try:
        webpush(subscription_info={'endpoint':sub['endpoint'],'keys':{'p256dh':sub['p256dh'],'auth':sub['auth']}},data=json.dumps(payload),vapid_private_key=Vapid01.from_pem(keys(c)['vapid_pem'].encode()),vapid_claims={'sub':contact(c)},ttl=86400,timeout=15)
        return True
    except WebPushException as e:
        if getattr(e.response,'status_code',None) in (404,410): c.execute('delete from push_subs where id=?',(sub['id'],)); c.commit()   # device unsubscribed / app removed
        return False
    except Exception as e:
        print('push error:',e); return False
def push_user(c,username,payload):
    n=0
    for s in rows(c,'select * from push_subs where username=?',(username,)):
        if send(c,s,payload): n+=1
    return n
def subscribe(c,username,d,ua=''):
    k=d.get('keys') or {}
    if not (d.get('endpoint') and k.get('p256dh') and k.get('auth')): return False
    c.execute('insert into push_subs(username,endpoint,p256dh,auth,ua,created) values(?,?,?,?,?,?) on conflict(endpoint) do update set username=excluded.username,p256dh=excluded.p256dh,auth=excluded.auth,ua=excluded.ua',(username,d['endpoint'],k['p256dh'],k['auth'],ua[:200],worklist.now())); c.commit(); return True
def jobs(db,extra=None,_now=None):
    c=db(); subs=rows(c,'select username from push_subs'); users={s['username'] for s in subs}
    if not OK or not users: return
    t=_now or dt.datetime.now(JKT); today=t.date().isoformat(); mu=worklist.match_users(c); logged=lambda k:c.execute('select 1 from push_log where key=?',(k,)).fetchone(); log=lambda k:c.execute('insert or ignore into push_log(key,ts) values(?,?)',(k,worklist.now()))
    # 1) stored notifications from the last 24h that were not pushed yet
    cut=(t-dt.timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    for n in rows(c,'select * from wl_notif where (pushed is null or pushed=0) and ts>=? order by id limit 100',(cut,)):
        for u in mu.get(n['pic_id'],[]):
            if u in users: push_user(c,u,{'title':'Business Development','body':n['text'],'url':'/busdev','tag':'n%s'%n['id']})
        c.execute('update wl_notif set pushed=1 where id=?',(n['id'],))
    c.commit()
    items=rows(c,"select * from wl_items where status!='Completed' and due_date is not null")
    # 2) newly overdue working lists (not during the night)
    if 7<=t.hour<21:
        per={}
        for it in items:
            if it['due_date']>=today: continue
            for pid in [it['owner_id']]+worklist.addl(it):
                for u in mu.get(pid,[]):
                    k=f"ov:{it['id']}:{it['due_date']}:{u}"
                    if u in users and not logged(k): per.setdefault(u,[]).append((k,it))
        for u,l in per.items():
            l.sort(key=lambda x:x[1]['due_date']); days=lambda it:(t.date()-dt.date.fromisoformat(it['due_date'])).days
            body='; '.join(f"{it['title']} ({days(it)}d)" for _,it in l[:3])+(f" +{len(l)-3} more" if len(l)>3 else '')
            if push_user(c,u,{'title':f"⚠ {len(l)} working list{'s' if len(l)>1 else ''} overdue",'body':body,'url':'/busdev','tag':'overdue'}) or not rows(c,'select 1 from push_subs where username=?',(u,)):
                for k,_ in l: log(k)
        c.commit()
    # 3) daily summary 08:00-10:59 (once per user per day)
    if 8<=t.hour<11:
        ex=(extra(c) if extra else {}) or {}; urows={r['username']:r for r in rows(c,'select username,role from users')}
        for u in users:
            k=f"dg:{today}:{u}"
            if logged(k) or u not in urows: continue
            pids={p for p,us in mu.items() if u in us}; team=not pids and 'bd_view_all' in worklist.perm_set(c,{'role':urows[u]['role']})
            mine=[i for i in items if team or i['owner_id'] in pids or pids&set(worklist.addl(i))]
            ov=sum(1 for i in mine if i['due_date']<today); dtd=sum(1 for i in mine if i['due_date']==today); pf=ex.get(u,0)
            if ov+dtd+pf:
                body=f"Overdue: {ov} · Due today: {dtd}"+(f" · Pipeline follow-ups: {pf}" if pf else '')
                push_user(c,u,{'title':'📋 Daily summary'+(' (team)' if team else ''),'body':body,'url':'/busdev','tag':'daily'})
            log(k)
        c.commit()
    if t.hour==3: c.execute("delete from push_log where ts<?",((t-dt.timedelta(days=60)).strftime('%Y-%m-%d %H:%M:%S'),)); c.commit()
def start(db,extra=None):
    def loop():
        while True:
            time.sleep(60)
            try: jobs(db,extra)
            except Exception as e: print('push job error:',e)
    threading.Thread(target=loop,daemon=True).start()
