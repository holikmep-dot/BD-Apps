import worklist, pushsvc, installsvc
import sqlite3, json, re, io, os, hashlib, secrets, smtplib, threading, base64, time, datetime as dt
from email.message import EmailMessage
from http.cookies import SimpleCookie
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
SESS={}; FAILS={}   # SESS: session cache (also persisted in table 'sessions'); FAILS: failed-login timestamps per username
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import openpyxl
DB='pipeline.db'; XLS='data.xlsx'
SCHEMA='''
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, module TEXT, source TEXT, pic_sales TEXT, category TEXT, end_user TEXT,
 grp TEXT, status TEXT, status_raw TEXT, sph_status TEXT, amount REAL, selected INTEGER DEFAULT 0, prob INTEGER, close_date TEXT, notes TEXT, last_update TEXT, master_id INTEGER);
CREATE TABLE IF NOT EXISTS priorities(id INTEGER PRIMARY KEY, pkey TEXT, level TEXT DEFAULT 'Medium', action TEXT, due_date TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY, project TEXT, customer TEXT, pic_project TEXT, pic_sales TEXT, description TEXT, amount REAL,
 progress REAL, status TEXT, target_date TEXT, actual_date TEXT, notes TEXT, followup_date TEXT, paid_date TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw TEXT, salt TEXT, role TEXT DEFAULT 'pic', pic TEXT, email TEXT, phone TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS bd_columns(id INTEGER PRIMARY KEY, name TEXT, color TEXT, kind TEXT DEFAULT 'other', position INTEGER);
CREATE TABLE IF NOT EXISTS bd_cards(id INTEGER PRIMARY KEY, col_id INTEGER, position INTEGER DEFAULT 0, name TEXT, customer TEXT, category TEXT, pic TEXT, collaborators TEXT, priority TEXT DEFAULT 'Medium', start_date TEXT, target_date TEXT, progress INTEGER DEFAULT 0, progress_mode TEXT DEFAULT 'auto', description TEXT, next_action TEXT, followup_date TEXT, est_value REAL, sales_pic TEXT, source TEXT, tags TEXT, lead_id INTEGER, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS bd_tasks(id INTEGER PRIMARY KEY, card_id INTEGER, title TEXT, assignee TEXT, due_date TEXT, status TEXT DEFAULT 'todo', note TEXT, position INTEGER DEFAULT 0, created_at TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS bd_activity(id INTEGER PRIMARY KEY, card_id INTEGER, ts TEXT, user TEXT, type TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS bd_notif(id INTEGER PRIMARY KEY, username TEXT, ts TEXT, card_id INTEGER, type TEXT, text TEXT, is_read INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS push_subs(id INTEGER PRIMARY KEY, username TEXT, endpoint TEXT UNIQUE, p256dh TEXT, auth TEXT, ua TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS push_log(key TEXT PRIMARY KEY, ts TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, ts REAL, dev TEXT);
CREATE TABLE IF NOT EXISTS install_links(h TEXT PRIMARY KEY, user_id INTEGER, created_by TEXT, created REAL, expires REAL, max_uses INTEGER, uses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS device_tokens(h TEXT PRIMARY KEY, user_id INTEGER, ua TEXT, created REAL, last_used REAL, revoked INTEGER DEFAULT 0, invite_h TEXT);
CREATE TABLE IF NOT EXISTS wl_pics(id INTEGER PRIMARY KEY, name TEXT, role_title TEXT, linked_user TEXT, active INTEGER DEFAULT 1, position INTEGER DEFAULT 0, color TEXT);
CREATE TABLE IF NOT EXISTS wl_items(id INTEGER PRIMARY KEY, title TEXT, description TEXT, owner_id INTEGER, additional_pics TEXT, customer TEXT, lead_id INTEGER, category TEXT, priority TEXT DEFAULT 'Medium', created_at TEXT, start_date TEXT, due_date TEXT, orig_due_date TEXT, status TEXT DEFAULT 'Not Started', progress INTEGER DEFAULT 0, next_action TEXT, followup_date TEXT, notes TEXT, remarks TEXT, completed_at TEXT, created_by TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS wl_activity(id INTEGER PRIMARY KEY, item_id INTEGER, ts TEXT, user TEXT, type TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS wl_files(id INTEGER PRIMARY KEY, item_id INTEGER, filename TEXT, stored TEXT, size INTEGER, uploaded_by TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS wl_notif(id INTEGER PRIMARY KEY, pic_id INTEGER, ts TEXT, item_id INTEGER, type TEXT, text TEXT, is_read INTEGER DEFAULT 0, pushed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS role_perms(role TEXT, perm TEXT, allowed INTEGER DEFAULT 0, PRIMARY KEY(role,perm));
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ts TEXT, entity TEXT, entity_id INTEGER, field TEXT, old TEXT, new TEXT);
'''
def backup():
    import shutil
    if os.path.exists(DB):
        os.makedirs('backups',exist_ok=True); shutil.copy2(DB,f"backups/pipeline_{dt.datetime.now():%Y%m%d_%H%M%S}.db")
        for f in sorted(os.listdir('backups'))[:-14]: os.remove('backups/'+f)
def migrate(c):
    m=sqlite3.connect(':memory:'); m.executescript(SCHEMA)
    for (t,) in m.execute("select name from sqlite_master where type='table'").fetchall():
        have={r[1] for r in c.execute(f'pragma table_info({t})')}
        for r in m.execute(f'pragma table_info({t})').fetchall():
            if r[1] not in have: c.execute(f'alter table {t} add column {r[1]} {r[2]}')
_SIG=[None]
def db():
    sig=None
    if os.path.exists(DB): s=os.stat(DB); sig=(s.st_ino,s.st_size,s.st_mtime_ns)
    c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row
    if sig!=_SIG[0]:   # database file replaced/changed -> make sure schema is complete (adds missing tables/columns, keeps data)
        c.executescript(SCHEMA); migrate(c); ensure_admin(c); worklist.ensure(c); c.commit()
        s=os.stat(DB); _SIG[0]=(s.st_ino,s.st_size,s.st_mtime_ns)
    return c
def norm_grp(cat):
    s=re.sub(r'\s+V\d.*$','',cat or '',flags=re.I); s=re.sub(r'\s+\d+\s*Tahun','',s,flags=re.I); return s.strip().lower()
def map_status(raw,note):
    t=((raw or '')+' '+(note or '')).lower()
    if 'lost' in t: return 'Lost'
    if 'hold' in t: return 'Hold'
    if re.search(r'penawaran sudah dikirim|sudah dikirim penawarannya|boq.*(sudah|dikirim)|sudah kirim boq|submit',t): return 'SPH Submitted'
    if re.search(r'process|revised|v\d|nego',t): return 'On Progress'
    return 'New Lead'
def inv_status(reason):
    t=(reason or '').lower()
    if 'sudah dibayar' in t: return 'Paid'
    if 'sudah invoice' in t: return 'Invoiced'
    if 'bast' in t or 'nunggu' in t: return 'Document Preparation'
    return 'Pending Billing'
def num(v): return float(v) if isinstance(v,(int,float)) else None
def parse(wb):
    L,I=[],[]
    for sh,mod in (('Lead Team Project','project'),('Lead Team Sales','sales')):
        if sh not in wb.sheetnames: continue
        for n,r in enumerate(wb[sh].iter_rows(min_row=3,values_only=True),3):
            if not isinstance(r[0],int): continue
            amt=num(r[5]) or (num(r[6]) if mod=='sales' else None); note=r[7] if mod=='sales' else r[6]; src=r[1] or ''
            e=[]
            if not r[3]: e.append('End User is empty')
            if amt is None: e.append('Amount is empty / not numeric')
            L.append(dict(kind='lead',row=n,sheet=sh,module=mod,source=src,pic_sales=src.split('-',1)[1].strip() if mod=='sales' and '-' in src else '',category=r[2],end_user=r[3] or '-',grp=norm_grp(r[2]),status=map_status(r[4],note),status_raw=r[4],amount=amt,notes=note,last_update=dt.date.today().isoformat(),err=e))
    if 'Invoice pending' in wb.sheetnames:
        cust=None
        for n,r in enumerate(wb['Invoice pending'].iter_rows(min_row=3,values_only=True),3):
            if isinstance(r[0],str) and not any(r[1:]): cust=r[0]; continue
            if not isinstance(r[0],int): continue
            amt=num(r[3]); I.append(dict(kind='inv',row=n,sheet='Invoice pending',project=r[1],customer=cust or r[1],description=r[2],amount=amt,progress=r[4],status=inv_status(r[2]) if amt else 'Paid' if 'dibayar' in str(r[3]) else 'Pending Billing',notes=r[5],err=[] if r[1] else ['Project is empty']))
    return L,I
def ins(c,t,d):
    d={k:v for k,v in d.items() if k not in('kind','row','sheet','err','flag')}
    c.execute(f'insert into {t}('+','.join(d)+') values('+','.join('?'*len(d))+')',list(d.values()))
def ensure_admin(c):
    if not c.execute('select 1 from users').fetchone():
        s=secrets.token_hex(8); c.execute("insert into users(username,pw,salt,role,pic) values('admin',?,?,'admin','')",(hp('admin123',s),s)); c.commit(); print('Default login: admin / admin123  (change it!)')
def hp(p,s): return hashlib.pbkdf2_hmac('sha256',p.encode(),s.encode(),100000).hex()
def seed(force=False):
    c=db(); c.executescript(SCHEMA); migrate(c); ensure_admin(c); worklist.ensure(c)
    if c.execute('select count(*) from leads').fetchone()[0] and not force: return
    for t in ('leads','invoices','priorities'): c.execute(f'delete from {t}')
    wb=openpyxl.load_workbook(XLS,data_only=True); L,I=parse(wb)
    for d in L: ins(c,'leads',d)
    for d in I: ins(c,'invoices',d)
    for r in wb['Priority'].iter_rows(min_row=2,values_only=True):
        if not r[0]: continue
        l=c.execute("select end_user,grp from leads where lower(end_user) like ? order by amount desc",('%'+r[0].lower()+'%',)).fetchone()
        if l: c.execute('insert into priorities(pkey,level,action) values(?,?,?)',(l['end_user'].lower()+'|'+(l['grp'] or ''),'High',r[1]))
    c.commit()
def cfgd(c): return {r['k']:r['v'] for r in c.execute('select * from settings')}
def mine(u,t,r,keys):
    n=(u['pic'] or '#').lower()
    if t=='leads': return n in ((r['source'] or '')+' '+(r['pic_sales'] or '')).lower()
    if t=='invoices': return n in ((r['pic_project'] or '')+' '+(r['pic_sales'] or '')).lower()
    return r['pkey'] in keys
def lkeys(c,u): return {(r['end_user'] or '').lower()+'|'+(r['grp'] or '') for r in c.execute('select * from leads') if mine(u,'leads',r,None)}
def scoped(c,u,t):
    rows=[dict(r) for r in c.execute(f'select * from {t} order by id')]
    if u['role']!='pic': return rows
    k=lkeys(c,u) if t=='priorities' else None
    return [r for r in rows if mine(u,t,r,k)]
def gid(rows):
    ids={r['id'] for r in rows}; ms={r.get('master_id') for r in rows if r.get('master_id')}; o={}
    for r in rows:
        m=r.get('master_id'); o[r['id']]=('M%s'%m) if m in ids else ('M%s'%r['id']) if r['id'] in ms else 'A'+(r['end_user'] or '').lower()+'|'+(r['grp'] or '')
    return o
def counted(rows):
    g=gid(rows); d={}
    for r in rows: d.setdefault(g[r['id']],[]).append(r)
    return [max(v,key=lambda x:(x['amount'] or 0,-x['id'])) for v in d.values()]   # one value per lead = highest offer
def yearly(rows):
    y={}
    for r in counted(rows):
        k=(r['close_date'] or r['last_update'] or 'n/a')[:4]; d=y.setdefault(k,[0,0,0,0]); a=r['amount'] or 0; d[0]+=1
        if r['status']!='Lost': d[1]+=a
        if r['status']=='Won': d[2]+=a
        if r['status']=='Lost': d[3]+=a
    return [[k]+v for k,v in sorted(y.items())]
def due_items(c):
    t=dt.date.today().isoformat(); o=[]
    for p in c.execute('select * from priorities where due_date is not null and due_date<=?',(t,)): o.append(('priorities',dict(p),f"Follow-up: {p['pkey'].split('|')[0]} - {p['action'] or ''} (due {p['due_date']})"))
    for i in c.execute("select * from invoices where target_date is not null and target_date<=? and status not in ('Submitted','Invoiced','Paid')",(t,)): o.append(('invoices',dict(i),f"Invoice: {i['project']} - {i['description'] or ''} (target {i['target_date']})"))
    return o
def plan(c):
    it=due_items(c); out=[]
    for u in [dict(r) for r in c.execute('select * from users')]:
        k=lkeys(c,u) if u['role']=='pic' else None
        m=[x for t,r,x in it if u['role']=='admin' or (u['role']=='pic' and mine(u,t,r,k))]
        if m: out.append(dict(username=u['username'],email=u['email'],phone=u['phone'],count=len(m),text='Pipeline reminders for '+(u['pic'] or u['username'])+':\n'+'\n'.join('- '+x for x in m)))
    return out
def run_notify():
    c=db(); g=cfgd(c); res=[]
    for p in plan(c):
        if not p['email']: res.append((p['username'],'no email')); continue
        try:
            m=EmailMessage(); m['From']=g.get('smtp_from') or g.get('smtp_user'); m['To']=p['email']; m['Subject']=f"[Pipeline] {p['count']} follow-up(s) due"; m.set_content(p['text'])
            with smtplib.SMTP(g['smtp_host'],int(g.get('smtp_port') or 587),timeout=20) as s:
                s.starttls()
                if g.get('smtp_user'): s.login(g['smtp_user'],g.get('smtp_pass',''))
                s.send_message(m)
            res.append((p['username'],'sent'))
        except Exception as e: res.append((p['username'],'failed: '+str(e)))
    return res
def scheduler():
    last=None
    while True:
        time.sleep(300); h=cfgd(db()).get('notify_hour'); n=dt.datetime.now()
        if h and h.isdigit() and n.hour==int(h) and last!=n.date():
            last=n.date()
            try: run_notify()
            except Exception: pass
STAGE={'New Lead':10,'On Progress':40,'SPH Submitted':70,'Won':100,'Hold':25,'Lost':0}
def public_data(c):
    g=cfgd(c); today=dt.date.today().isoformat(); sv=g.get('public_show_value','1')=='1'
    L=[dict(r) for r in c.execute('select * from leads')]; gm=gid(L); C=counted(L); rep={gm[r['id']]:r for r in C}
    ak=lambda r:(r['end_user'] or '').lower()+'|'+(r['grp'] or ''); byk={ak(r):rep[gm[r['id']]] for r in L}
    pri=[dict(r) for r in c.execute('select * from priorities')]; pk={p['pkey'] for p in pri}; pg={gm[r['id']] for r in L if ak(r) in pk}
    def item(l,due=None,action=None,level=None,name=None,key=None):
        dl=due or (l['close_date'] if l else None); st=l['status'] if l else '-'
        od=bool(dl and dl<today and st not in('Won','Lost')) or bool(l and l['close_date'] and l['close_date']<today and st not in('Won','Lost'))
        return dict(key=(key or gm[l['id']]) if l else key,name=name or l['end_user'],detail=l['category'] if l else '',pic=(l['pic_sales'] or l['source']) if l else '',status=st,deadline=dl,progress=STAGE.get(st,0),overdue=od,priority=level,action=action,amount=(l['amount'] if l and sv else None))
    P=[]
    for p in pri:
        l=byk.get(p['pkey']); P.append(item(l,p['due_date'],p['action'],p['level'],l['end_user'] if l else p['pkey'].split('|')[0],None if l else p['pkey']))
    A=[item(l) for l in C]
    for x,l in zip(A,C): x['is_priority']=gm[l['id']] in pg
    order={'High':0,'Medium':1,'Low':2}; P.sort(key=lambda x:(not x['overdue'],order.get(x['priority'],3))); A.sort(key=lambda x:(not x['overdue'],not x['is_priority'],x['name'] or ''))
    pdue={x['key']:x['deadline'] for x in P if x['overdue']}
    for x in A:
        if x['key'] in pdue: x['overdue']=True; x['deadline']=x['deadline'] or pdue[x['key']]
    seen={}
    for x in A+P:
        if x['overdue']: seen.setdefault(x['key'],x)
    OV=dict(count=len(seen),priority=len({x['key'] for x in P if x['overdue']}),projects=len({x['key'] for x in A if x['overdue']}),value=sum((x['amount'] or 0) for x in seen.values()) if sv else None)
    BS={}
    for l in C: d=BS.setdefault(l['status'],[0,0]); d[0]+=1; d[1]+=l['amount'] or 0
    bs=[dict(status=s,count=BS.get(s,[0,0])[0],value=(BS.get(s,[0,0])[1] if sv else None)) for s in STAGE]
    return dict(overdue=OV,by_status=bs,cfg=dict(title=g.get('title'),company=g.get('company'),logo=g.get('logo'),accent=g.get('accent')),show_value=sv,priority=P,projects=A,total=sum((l['amount'] or 0) for l in C if l['status']!='Lost') if sv else None,now=dt.datetime.now().isoformat(' ',timespec='seconds'))
THIN=Border(*(Side(style='thin',color='C8D0E0'),)*4)
def tbl(ws,r0,heads,rows,money=()):
    for j,h in enumerate(heads,1): c=ws.cell(r0,j,h); c.font=Font(bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='1F3A8A'); c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True); c.border=THIN
    for i,row in enumerate(rows,r0+1):
        for j,v in enumerate(row,1):
            c=ws.cell(i,j,v); c.border=THIN; c.alignment=Alignment(wrap_text=True,vertical='top')
            if j-1 in money: c.number_format='#,##0'
            if i%2==0: c.fill=PatternFill('solid',fgColor='EEF2FF')
    return r0+len(rows)+2
def report(c,u,mod):
    g=cfgd(c); wb=openpyxl.Workbook(); ws=wb.active; ws.title=mod[:30]
    leads=scoped(c,u,'leads'); inv=scoped(c,u,'invoices'); sm=[]; secs=[]; money=lambda x:sum(r['amount'] or 0 for r in x)
    if mod in('project','sales'):
        R=[r for r in leads if r['module']==mod]; C=counted(R); ids={r['id'] for r in C}; ttl={'project':'Lead Team Project Report','sales':'Lead Team Sales Report'}[mod]
        sm=[('Unique leads',len(C)),('Total pipeline (no double count)',money([r for r in C if r['status']!='Lost'])),('Total SPH',money([r for r in C if r['status']=='SPH Submitted'])),('Won',money([r for r in C if r['status']=='Won'])),('Lost',money([r for r in C if r['status']=='Lost']))]
        secs=[('',['End User','Category','Source','PIC Sales','Status','SPH Status','Amount','Counted','Prob %','Expected Closing','Notes','Last Update'],[[r['end_user'],r['category'],r['source'],r['pic_sales'],r['status'],r['sph_status'],r['amount'],'Highest (counted)' if r['id'] in ids else 'Alternative option',r['prob'],r['close_date'],r['notes'],r['last_update']] for r in R],(6,))]
    elif mod=='priority':
        P=scoped(c,u,'priorities'); ttl='Priority Project Report'; sm=[('Priority items',len(P)),('High',sum(p['level']=='High' for p in P))]
        secs=[('',['Project / Customer','Priority','Next Action','Due Date','Notes'],[[p['pkey'].split('|')[0],p['level'],p['action'],p['due_date'],p['note']] for p in P],())]
    elif mod=='invoices':
        ttl='Invoice Tracking Report'; sm=[('Outstanding billing',money([i for i in inv if i['status']!='Paid']))]+[(s,money([i for i in inv if i['status']==s])) for s in ('Submitted','Invoiced','Paid')]
        secs=[('',['Customer','Project','Description','Value','Progress','Status','Target Submission','Submit Date','Notes','Category','Follow-up Date','Paid Date'],[[i['customer'],i['project'],i['description'],i['amount'],i['progress'],i['status'],i['target_date'],i['actual_date'],i['notes'],'Paid' if i['status']=='Paid' else 'Hold' if i['status']=='Hold' else 'Pending',i['followup_date'],i['paid_date']] for i in inv],(3,))]
    else:
        C=counted(leads); ttl='Main Dashboard Report'; st={}
        for r in C: d=st.setdefault(r['status'],[0,0]); d[0]+=1; d[1]+=r['amount'] or 0
        sm=[('Unique leads',len(C)),('Potential value (excl. Lost)',money([r for r in C if r['status']!='Lost'])),('SPH Submitted',money([r for r in C if r['status']=='SPH Submitted'])),('Won',money([r for r in C if r['status']=='Won'])),('Lost',money([r for r in C if r['status']=='Lost'])),('Outstanding invoice',money([i for i in inv if i['status']!='Paid']))]
        secs=[('Summary by Year',['Year','Projects','Total Value (excl. Lost)','Won','Lost'],yearly(leads),(2,3,4)),('Summary by Status',['Status','Projects','Value'],[[k]+v for k,v in st.items()],(2,))]
    ws['A1']=g.get('company') or g.get('title') or 'Company'; ws['A1'].font=Font(bold=True,size=16,color='1F3A8A'); ws['A2']=ttl; ws['A2'].font=Font(bold=True,size=13)
    ws['A3']=f"Generated: {dt.datetime.now():%Y-%m-%d %H:%M} | By: {u['username']} | Scope: {'all data' if u['role']!='pic' else 'PIC '+(u['pic'] or '')}"; ws['A3'].font=Font(italic=True,color='6B7794')
    r=5
    for k,v in sm:
        ws.cell(r,1,k).font=Font(bold=True); x=ws.cell(r,2,v); x.alignment=Alignment(horizontal='left')
        if isinstance(v,float) or (isinstance(v,int) and v>9999): x.number_format='#,##0'
        r+=1
    r+=1
    for t,h,rows,m in secs:
        if t: ws.cell(r,1,t).font=Font(bold=True,size=12); r+=1
        r=tbl(ws,r,h,rows,m)
    for j in range(1,13): ws.column_dimensions[chr(64+j)].width=22
    ws.page_setup.orientation='landscape'; ws.page_setup.fitToWidth=1; ws.page_setup.fitToHeight=0; ws.sheet_properties.pageSetUpPr.fitToPage=True; ws.print_title_rows='1:3'
    b=io.BytesIO(); wb.save(b); return b.getvalue()
TABLES={'leads':'leads','priorities':'priorities','invoices':'invoices','users':'users'}
def log(c,ent,eid,old,new):
    for k,v in new.items():
        if k!='id' and str(old.get(k) if old else None)!=str(v): c.execute('insert into history(ts,entity,entity_id,field,old,new) values(?,?,?,?,?,?)',(dt.datetime.now().isoformat(' ',timespec='seconds'),ent,eid,k,None if old is None else old.get(k),v))
def invd(d,old):
    td=dt.date.today(); s=d.get('status')
    if not s: return
    if s=='Paid' and not (d.get('paid_date') or old.get('paid_date')): d['paid_date']=td.isoformat()
    if s in('Submitted','Invoiced') and not (d.get('actual_date') or old.get('actual_date')): d['actual_date']=td.isoformat()
    if s=='Hold' and not (d.get('followup_date') or old.get('followup_date')): d['followup_date']=(td+dt.timedelta(days=7)).isoformat()
class H(BaseHTTPRequestHandler):
    def send(s,body,ct='application/json',code=200,extra=None):
        b=body if isinstance(body,bytes) else body.encode(); s.send_response(code); s.send_header('Content-Type',ct); s.send_header('Content-Length',len(b))
        for k,v in (extra or {}).items(): s.send_header(k,v)
        s.end_headers(); s.wfile.write(b)
    def send_obj(s,code,obj):
        if isinstance(obj,dict) and '__file__' in obj: return s.send(obj['__file__'],obj.get('ct','application/octet-stream'),code,{'Content-Disposition':'attachment; filename="%s"'%obj['name']})
        return s.send(json.dumps(obj,default=str),code=code,extra={'Cache-Control':'no-store'})
    def err(s,code,m): s.send(json.dumps({'error':m}),code=code)
    def mk_session(s,c,uid,dev=None):
        t=secrets.token_hex(16); nw=time.time(); SESS[t]=uid; c.execute('insert into sessions(token,user_id,ts,dev) values(?,?,?,?)',(t,uid,nw,dev)); c.commit()
        return f"sid={t}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{'; Secure' if s.headers.get('X-Forwarded-Proto')=='https' else ''}"
    def log_message(s,fmt,*a):   # never write sign-in tokens / access keys to the console
        try: line=fmt%a
        except Exception: line=' '.join(map(str,a))
        line=re.sub(r'([?&](?:dt|key)=)[^&\s"]+',r'\1***',line); line=re.sub(r'/i/[A-Za-z0-9_\-]+','/i/***',line); print(s.address_string(),line)
    def me(s,c):
        t=SimpleCookie(s.headers.get('Cookie','')).get('sid'); i=SESS.get(t.value) if t else None
        if t and i is None:   # survive app restarts: look the session up in the database (valid 30 days)
            q=c.execute('select user_id,ts from sessions where token=?',(t.value,)).fetchone()
            if q and time.time()-q['ts']<2592000: i=SESS[t.value]=q['user_id']
        r=c.execute('select * from users where id=?',(i,)).fetchone() if i else None
        if r: worklist.touch(r['username'])
        return dict(r) if r else None
    def do_GET(s):
        u=urlparse(s.path); p=u.path.strip('/').split('/'); c=db(); qs=parse_qs(u.query)
        if u.path in('/','/busdev') and qs.get('dt'):   # app opened from the Home Screen icon -> sign in with this device's token
            x=installsvc.dt_user(c,qs['dt'][0]); cur=s.me(c) if x else None
            if x and not (cur and cur['id']==x[0]['id']): return s.send(open('index.html' if u.path=='/' else 'busdev.html',encoding='utf8').read(),'text/html',extra={'Set-Cookie':s.mk_session(c,x[0]['id'],x[1]),'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
        if u.path.startswith('/i/'):   # personal install link
            who,dev=installsvc.redeem(c,u.path[3:],s.headers.get('User-Agent',''))
            if who is None: return s.send(installsvc.page(c,None,dev),'text/html',code=410 if dev in('expired','used') else 404,extra={'Cache-Control':'no-store'})
            return s.send(installsvc.page(c,who,dev,installsvc.landing(c,who)),'text/html',extra={'Set-Cookie':s.mk_session(c,who['id'],installsvc.H(dev)),'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
        if u.path=='/manifest.webmanifest': return s.send(installsvc.manifest(c,open('manifest.webmanifest','rb').read(),(qs.get('dt') or [''])[0]),'application/manifest+json',extra={'Cache-Control':'no-cache'})
        if u.path=='/': return s.send(open('index.html',encoding='utf8').read(),'text/html')
        if u.path=='/chart.js': return s.send(open('chart.js','rb').read(),'application/javascript')
        ST={'/manifest.webmanifest':('manifest.webmanifest','application/manifest+json'),'/sw.js':('sw.js','application/javascript'),'/pwa.js':('pwa.js','application/javascript'),'/qrcode.js':('qrcode.js','application/javascript'),'/icon-192.png':('icon-192.png','image/png'),'/icon-512.png':('icon-512.png','image/png'),'/apple-touch-icon.png':('apple-touch-icon.png','image/png')}
        if u.path in ST:
            try: return s.send(open(ST[u.path][0],'rb').read(),ST[u.path][1],extra={'Cache-Control':'no-cache','Service-Worker-Allowed':'/'})
            except OSError: return s.err(404,'Not found')
        if u.path=='/busdev': return s.send(open('busdev.html',encoding='utf8').read(),'text/html')
        if u.path=='/public-display': return s.send(open('public.html',encoding='utf8').read(),'text/html')
        if u.path=='/api/public':
            pk=cfgd(c).get('public_key')   # optional access key for the TV page (recommended when the app is on the internet)
            if pk and not secrets.compare_digest(str((qs.get('key') or [''])[0]),pk) and not s.me(c): return s.err(403,'Access key required - open the Public Display link given by your administrator')
            try: return s.send(json.dumps(public_data(c),default=str),extra={'Cache-Control':'no-store'})
            except Exception as e: return s.err(500,'Public data error: '+str(e))
        usr=s.me(c)
        if not usr: return s.err(401,'Please sign in')
        adm=worklist.has_perm(c,usr,'app_config')
        if p[1]=='install' and p[2]=='devices':
            if not worklist.has_perm(c,usr,'bd_manage_accounts'): return s.err(403,'Not allowed')
            tu=c.execute('select id from users where lower(username)=?',((qs.get('username') or [''])[0].lower(),)).fetchone(); return s.send(json.dumps(installsvc.devices(c,tu['id']) if tu else []))
        if p[1]=='push' and p[2]=='config':
            kk=pushsvc.keys(c) if pushsvc.OK else {}; return s.send(json.dumps({'supported':pushsvc.OK,'key':kk.get('vapid_pub'),'devices':c.execute('select count(*) from push_subs where username=?',(usr['username'],)).fetchone()[0]}))
        if p[1]=='wl':
            code,obj=worklist.handle('GET',p[2:],parse_qs(u.query),{},c,usr); return s.send_obj(code,obj)
        if p[1]=='me': return s.send(json.dumps({**{k:usr[k] for k in('id','username','role','pic')},'perms':sorted(worklist.perm_set(c,usr))}))
        if p[1]=='settings': return s.send(json.dumps({k:v for k,v in cfgd(c).items() if (adm or not k.startswith(('smtp_','notify'))) and k!='vapid_pem' and (adm or k!='public_key')}))
        if p[1]=='users' and adm: return s.send(json.dumps([{k:v for k,v in dict(r).items() if k not in('pw','salt')} for r in c.execute('select * from users')]))
        if p[1] in('leads','priorities','invoices'): return s.send(json.dumps(scoped(c,usr,p[1])))
        if p[1]=='history':
            q=parse_qs(u.query); return s.send(json.dumps([dict(r) for r in c.execute('select * from history where entity=? and entity_id=? order by id desc',(q['e'][0],q['i'][0]))]))
        if p[1]=='backup' and adm: return s.send(open(DB,'rb').read(),'application/octet-stream',extra={'Content-Disposition':f'attachment; filename=pipeline_backup_{dt.date.today()}.db'})
        if p[1]=='notify' and adm: return s.send(json.dumps(plan(c)))
        if p[0]=='export' and p[1]=='report': return s.send(report(c,usr,p[2].split('.')[0]),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',extra={'Content-Disposition':f'attachment; filename={p[2]}'})
        s.err(404,'Not found')
    def do_POST(s):
        p=s.path.strip('/').split('/'); d=json.loads(s.rfile.read(int(s.headers.get('Content-Length',0))) or b'{}'); c=db()
        if p[1]=='login':
            un=str(d.get('username') or '').lower(); nw=time.time(); fl=[x for x in FAILS.get(un,[]) if nw-x<600]
            if len(fl)>=8: return s.err(429,'Too many failed attempts for this account. Please wait 10 minutes and try again.')
            r=c.execute('select * from users where username=?',(d.get('username'),)).fetchone()
            if not r or hp(d.get('password',''),r['salt'])!=r['pw']: FAILS[un]=fl+[nw]; return s.err(401,'Invalid username or password')
            FAILS.pop(un,None); t=secrets.token_hex(16); SESS[t]=r['id']; c.execute('insert into sessions(token,user_id,ts) values(?,?,?)',(t,r['id'],nw)); c.execute('delete from sessions where ts<?',(nw-2592000,)); c.commit()
            sec='; Secure' if s.headers.get('X-Forwarded-Proto')=='https' else ''
            return s.send('{"ok":1}',extra={'Set-Cookie':f'sid={t}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{sec}'})
        usr=s.me(c)
        if not usr: return s.err(401,'Please sign in')
        adm=worklist.has_perm(c,usr,'app_config')
        if p[1]=='install':
            if not worklist.has_perm(c,usr,'bd_manage_accounts'): return s.err(403,'You do not have permission to create install links')
            tu=c.execute('select * from users where lower(username)=?',(str(d.get('username','')).lower(),)).fetchone()
            if not tu: return s.err(404,'User not found')
            if p[2]=='link': t,exp=installsvc.create_link(c,tu['id'],usr['username'],d.get('hours',168),d.get('max_uses',2)); return s.send(json.dumps({'path':'/i/'+t,'expires':exp,'name':tu['pic'] or tu['username']}))
            if p[2]=='revoke':
                installsvc.revoke_user(c,tu['id'])
                for k in [k for k,v in SESS.items() if v==tu['id']]: SESS.pop(k,None)
                return s.send('{"ok":1}')
        if p[1]=='push':
            if not pushsvc.OK: return s.err(503,'Server push library missing (pip install pywebpush)')
            if p[2]=='subscribe': return s.send(json.dumps({'ok':pushsvc.subscribe(c,usr['username'],d,s.headers.get('User-Agent',''))}))
            if p[2]=='unsubscribe': c.execute('delete from push_subs where endpoint=? and username=?',(d.get('endpoint'),usr['username'])); c.commit(); return s.send('{"ok":1}')
            if p[2]=='test':
                n=pushsvc.push_user(c,usr['username'],{'title':'✅ Notifications are working','body':'You will be notified here about overdue work.','url':'/busdev','tag':'test'})
                return s.send(json.dumps({'sent':n})) if n else s.err(502,'No device accepted the notification. Re-enable notifications on this phone.')
        if p[1]=='wl':
            code,obj=worklist.handle('POST',p[2:],{},d,c,usr); return s.send_obj(code,obj)
        if p[1]=='logout': worklist.PRES.pop(usr['username'],None)
        if p[1]=='logout':
            tk=SimpleCookie(s.headers.get('Cookie','')).get('sid')
            if tk:
                row=c.execute('select dev from sessions where token=?',(tk.value,)).fetchone()
                if row and row['dev']: installsvc.revoke_device(c,row['dev'])   # signing out also disconnects this phone's installed app
                SESS.pop(tk.value,None); c.execute('delete from sessions where token=?',(tk.value,)); c.commit()
            return s.send('{"ok":1}',extra={'Set-Cookie':'sid=; Path=/; Max-Age=0'})
        if p[1] in('settings','reimport','notify','users','import') and not adm: return s.err(403,'Admin only')
        if p[1]=='settings':
            for k,v in d.items(): c.execute('insert or replace into settings values(?,?)',(k,v))
            c.commit(); return s.send('{"ok":1}')
        if p[1]=='reimport': seed(True); return s.send('{"ok":1}')
        if p[1]=='notify': return s.send(json.dumps(run_notify()))
        if p[1]=='import':
            if p[2]=='preview':
                L,I=parse(openpyxl.load_workbook(io.BytesIO(base64.b64decode(d['data'])),data_only=True)); seen=set(); out=[]
                ex={('lead',r['module'],(r['end_user'] or '').lower(),(r['category'] or '').lower(),r['amount']) for r in c.execute('select * from leads')}|{('inv',(r['project'] or '').lower(),(r['description'] or '').lower(),r['amount']) for r in c.execute('select * from invoices')}
                for x in L+I:
                    k=('lead',x['module'],x['end_user'].lower(),(x['category'] or '').lower(),x['amount']) if x['kind']=='lead' else ('inv',(x['project'] or '').lower(),(x['description'] or '').lower(),x['amount'])
                    x['flag']='error' if x['err'] and any('empty' in e and 'Amount' not in e for e in x['err']) else 'duplicate' if k in ex or k in seen else 'warning' if x['err'] else 'ok'; seen.add(k); out.append(x)
                return s.send(json.dumps(out,default=str))
            n=0
            for x in d['rows']: ins(c,'leads' if x['kind']=='lead' else 'invoices',x); n+=1
            c.commit(); return s.send(json.dumps({'imported':n}))
        if not worklist.has_perm(c,usr,'pipeline_write'): return s.err(403,'You do not have permission to change Pipeline data')
        t=TABLES[p[1]]
        if t=='users':
            if d.get('password'): d['salt']=secrets.token_hex(8); d['pw']=hp(d['password'],d['salt'])
            d.pop('password',None)
        cols=[r[1] for r in c.execute(f'pragma table_info({t})') if r[1]!='id']; d={k:(None if v=='' else v) for k,v in d.items() if k in cols or k=='id'}
        k=lkeys(c,usr) if t=='priorities' and usr['role']=='pic' else None
        if t=='leads' and d.get('master_id'):   # link an option to its Master Lead (never to itself; chains collapse to the root)
            m=c.execute('select id,master_id from leads where id=?',(d['master_id'],)).fetchone()
            d['master_id']=None if (not m or m['id']==d.get('id')) else (m['master_id'] or m['id'])
        if d.get('id'):
            old=dict(c.execute(f'select * from {t} where id=?',(d['id'],)).fetchone())
            if usr['role']=='pic' and not mine(usr,t,old,k): return s.err(403,'Not your PIC data')
            i=d.pop('id')
            if t=='invoices': invd(d,old)
            if t=='leads': d['last_update']=dt.date.today().isoformat()
            if t=='leads' and 'grp' in d and not d['grp']: d['grp']=norm_grp(d.get('category') or old.get('category'))
            c.execute(f'update {t} set '+','.join(f'{x}=?' for x in d)+' where id=?',[*d.values(),i]); log(c,t,i,old,d)
            if t=='leads' and d.get('selected')==1: c.execute('update leads set selected=0 where id!=? and lower(end_user)=lower(?) and grp=?',(i,old['end_user'],old['grp']))
        else:
            d.pop('id',None)
            if t=='invoices': invd(d,{})
            if usr['role']=='pic' and t=='leads': d.setdefault('pic_sales',usr['pic'])
            if usr['role']=='pic' and t=='invoices': d.setdefault('pic_project',usr['pic'])
            if t=='leads': d['last_update']=dt.date.today().isoformat()
            if t=='leads' and not d.get('grp'): d['grp']=norm_grp(d.get('category'))
            i=c.execute(f'insert into {t}('+','.join(d)+') values('+','.join('?'*len(d))+')',list(d.values())).lastrowid; log(c,t,i,None,{'created':1})
        c.commit(); s.send(json.dumps({'id':i}))
    def do_DELETE(s):
        p=s.path.strip('/').split('/'); c=db(); usr=s.me(c)
        if not usr: return s.err(401,'Please sign in')
        if p[1]=='wl':
            code,obj=worklist.handle('DELETE',p[2:],{},{},c,usr); return s.send_obj(code,obj)
        t=TABLES[p[1]]; r=c.execute(f'select * from {t} where id=?',(p[2],)).fetchone()
        if not worklist.has_perm(c,usr,'pipeline_write') or (t=='users' and not worklist.has_perm(c,usr,'app_config')) or (usr['role']=='pic' and r and not mine(usr,t,dict(r),lkeys(c,usr))): return s.err(403,'Not allowed')
        c.execute(f'delete from {t} where id=?',(p[2],)); c.commit(); s.send('{"ok":1}')
if __name__=='__main__':
    backup(); seed(); threading.Thread(target=scheduler,daemon=True).start(); pushsvc.start(db,lambda c:{p['username']:p['count'] for p in plan(c)}); print('Open http://localhost:8000'); ThreadingHTTPServer(('',8000),H).serve_forever()
