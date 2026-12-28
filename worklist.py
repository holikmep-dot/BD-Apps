"""Business Development - Working List Management & Team Activity Monitoring (same SQLite DB as the pipeline). All dates use Asia/Jakarta (UTC+7)."""
import datetime as dt, os, re, base64, io, secrets, time, hashlib
JKT=dt.timezone(dt.timedelta(hours=7))
now=lambda: dt.datetime.now(JKT).strftime('%Y-%m-%d %H:%M:%S')
today=lambda: dt.datetime.now(JKT).date()
PICS=[('Rizal','BDM (Business Development Manager)'),('Holik','Presales'),('Rama','Product Manager'),('Dannia','Admin Project'),('Fitri','Admin Post Sales')]
COLORS=['#6366f1','#0ea5e9','#10b981','#f59e0b','#ec4899','#8b5cf6','#14b8a6','#ef4444']
FIELDS=['title','description','owner_id','additional_pics','customer','lead_id','category','priority','start_date','due_date','status','progress','next_action','followup_date','notes','remarks']
STATUSES=['Not Started','In Progress','Waiting','Completed']
# ---- access rules (checklist per role, editable by Admin) ----
ROLES=['admin','manager','pic','viewer']
PERMS=[  # key, label, group, defaults for admin/manager/pic/viewer
 ('bd_view_all','View all PICs\' working lists','Business Development',(1,1,0,1)),
 ('bd_create','Add working list','Business Development',(1,1,1,0)),
 ('bd_edit_own','Edit / update own working lists (owner or additional PIC)','Business Development',(1,1,1,0)),
 ('bd_edit_all','Edit any working list & assign to any PIC','Business Development',(1,1,0,0)),
 ('bd_complete','Mark as completed / reopen','Business Development',(1,1,1,0)),
 ('bd_delete','Delete working list','Business Development',(1,0,0,0)),
 ('bd_export','Export / print historical report','Business Development',(1,1,1,1)),
 ('bd_manage_pics','Manage PICs (add, rename, activate)','Administration',(1,1,0,0)),
 ('bd_manage_accounts','Create / reset PIC login accounts','Administration',(1,0,0,0)),
 ('app_config','Edit application configuration (branding, email, users, Excel import)','Administration',(1,0,0,0)),
 ('pipeline_write','Add / edit Pipeline data (leads, priority, invoices)','Pipeline',(1,1,1,0))]
PRES={}   # username -> last seen (epoch); in-memory presence
def touch(u): PRES[u]=time.time()
def hp(p,s): return hashlib.pbkdf2_hmac('sha256',p.encode(),s.encode(),100000).hex()
def perm_set(c,usr):
    if usr['role']=='admin': return {k for k,_,_,_ in PERMS}
    return {r['perm'] for r in c.execute('select perm from role_perms where role=? and allowed=1',(usr['role'],))}
def has_perm(c,usr,k): return k in perm_set(c,usr)
def rows(c,sql,a=()): return [dict(r) for r in c.execute(sql,a)]
def one(c,sql,a=()):
    r=c.execute(sql,a).fetchone(); return dict(r) if r else None
def log(c,iid,user,typ,detail): c.execute('insert into wl_activity(item_id,ts,user,type,detail) values(?,?,?,?,?)',(iid,now(),user,typ,detail))
def ensure(c):
    if not c.execute('select 1 from wl_pics').fetchone():
        for i,(n,t) in enumerate(PICS): c.execute('insert into wl_pics(name,role_title,active,position,color) values(?,?,1,?,?)',(n,t,i,COLORS[i%8]))
    for k,_,_,d in PERMS:
        for r,v in zip(ROLES,d): c.execute('insert or ignore into role_perms(role,perm,allowed) values(?,?,?)',(r,k,v))
    migrate_kanban(c); c.commit()
def migrate_kanban(c):   # one-time: convert cards of the former Kanban version into Working Lists (old tables are left untouched)
    if c.execute("select 1 from settings where k='wl_migrated'").fetchone() or c.execute('select 1 from wl_items').fetchone(): return
    c.execute("insert or replace into settings values('wl_migrated','1')")
    try: cards=rows(c,'select c.*,k.kind as kind from bd_cards c left join bd_columns k on k.id=c.col_id')
    except Exception: return
    pics=rows(c,'select * from wl_pics order by position,id')
    for x in cards:
        pid=next((p['id'] for p in pics if p['name'].lower()==(x['pic'] or '').lower()),pics[0]['id']); st={'done':'Completed','backlog':'Not Started','hold':'Waiting'}.get(x['kind'] or '','In Progress')
        i=c.execute('insert into wl_items(title,description,owner_id,customer,lead_id,category,priority,created_at,start_date,due_date,orig_due_date,status,progress,next_action,followup_date,notes,completed_at,created_by,updated_at) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (x['name'],x['description'],pid,x['customer'],x['lead_id'],x['category'],x['priority'] or 'Medium',x['created_at'] or now(),x['start_date'],x['target_date'],x['target_date'],st,100 if st=='Completed' else (x['progress'] or 0),x['next_action'],x['followup_date'],x['tags'],(x['updated_at'] if st=='Completed' else None),x['created_by'] or 'system',now())).lastrowid
        log(c,i,'system','Created',f"Migrated from Kanban card #{x['id']}")
def addl(x): return [int(s) for s in (x.get('additional_pics') or '').split(',') if s.strip().isdigit()]
def pic_of(c,usr):
    u=usr['username'].lower(); p=(usr.get('pic') or '').lower()
    for r in rows(c,'select * from wl_pics order by active desc,position,id'):
        if (r['linked_user'] or '').lower()==u or r['name'].lower() in (u,p): return r
def own(pid,x): return bool(pid and (x['owner_id']==pid or pid in addl(x)))
def vis(usr,pid,x): return 'bd_view_all' in usr['_p'] or own(pid,x)
def edt(usr,pid,x): return 'bd_edit_all' in usr['_p'] or ('bd_edit_own' in usr['_p'] and own(pid,x))
def notify(c,pids,iid,typ,text,actor):
    for p in set(pids):
        if p and p!=actor: c.execute('insert into wl_notif(pic_id,ts,item_id,type,text,is_read) values(?,?,?,?,?,0)',(p,now(),iid,typ,text))
def board(c,usr):
    me=pic_of(c,usr); pid=me and me['id']; leads={r['id']:r for r in rows(c,'select id,end_user,category,status,amount from leads')}; nf={r['item_id']:r['n'] for r in rows(c,'select item_id,count(*) n from wl_files group by item_id')}; items=[]
    for x in rows(c,'select * from wl_items order by id'):
        if vis(usr,pid,x): x['lead']=leads.get(x['lead_id']); x['nfiles']=nf.get(x['id'],0); items.append(x)
    P=usr['_p']; users=[dict(username=u['username'],pic=u['pic'],role=u['role']) for u in rows(c,'select username,pic,role from users')] if ({'bd_manage_pics','bd_manage_accounts'}&P) else []
    mu=match_users(c); t=time.time(); fmt=lambda e:dt.datetime.fromtimestamp(e,JKT).strftime('%d %b %H:%M'); online={}
    for k,us in mu.items():
        seen=max([PRES.get(u,0) for u in us] or [0]); online[k]=dict(on=bool(seen and t-seen<75),seen=fmt(seen) if seen else None,accounts=us)
    return dict(me=dict(username=usr['username'],role=usr['role'],name=usr['pic'] or usr['username'],pic_id=pid,perms=sorted(P)),pics=rows(c,'select * from wl_pics order by position,id'),items=items,users=users,online=online,today=today().isoformat(),now=now())
def match_users(c):   # pic_id -> usernames whose login matches the PIC (linked user, username or PIC name)
    us=rows(c,'select username,pic from users'); out={}
    for p in rows(c,'select * from wl_pics'): out[p['id']]=[u['username'] for u in us if (p['linked_user'] or '').lower()==u['username'].lower() or p['name'].lower() in (u['username'].lower(),(u['pic'] or '').lower())]
    return out
def pn(pics,i): return next((p['name'] for p in pics if p['id']==i),str(i))
def hist_rows(c,usr,q):
    me=pic_of(c,usr); pid=me and me['id']; g=lambda k:(q.get(k,[''])[0] or '').strip(); out=[]
    for x in rows(c,'select * from wl_items where status=? order by completed_at desc',('Completed',)):
        if not vis(usr,pid,x): continue
        cd=(x['completed_at'] or '')[:10]
        if g('pic') and str(x['owner_id'])!=g('pic'): continue
        if g('frm') and cd<g('frm'): continue
        if g('to') and cd>g('to'): continue
        if g('month') and cd[:7]!=g('month'): continue
        if g('year') and cd[:4]!=g('year'): continue
        if g('customer') and g('customer').lower() not in (x['customer'] or '').lower(): continue
        if g('category') and g('category').lower()!=(x['category'] or '').lower(): continue
        if g('q') and g('q').lower() not in ((x['title'] or '')+(x['customer'] or '')).lower(): continue
        out.append(x)
    return out
def dur(x):
    s=(x['start_date'] or (x['created_at'] or '')[:10]); e=(x['completed_at'] or '')[:10]
    try: return max(0,(dt.date.fromisoformat(e)-dt.date.fromisoformat(s)).days)
    except Exception: return None
def export_xlsx(c,usr,q):
    import openpyxl
    from openpyxl.styles import Font,PatternFill,Alignment,Border,Side
    pics=rows(c,'select * from wl_pics'); H=hist_rows(c,usr,q); g={r['k']:r['v'] for r in c.execute('select * from settings')}; wb=openpyxl.Workbook(); ws=wb.active; ws.title='Historical'; thin=Side(style='thin',color='C8D0E0')
    ws['A1']=g.get('company') or g.get('title') or 'Company'; ws['A1'].font=Font(bold=True,size=16,color='1F3A8A'); ws['A2']='Historical Working List Report'; ws['A2'].font=Font(bold=True,size=13)
    ws['A3']=f"Generated: {now()} (Asia/Jakarta) | By: {usr['username']} | Filters: "+(', '.join(f'{k}={v[0]}' for k,v in q.items() if v and v[0]) or 'none'); ws['A3'].font=Font(italic=True,color='6B7794')
    on=sum(1 for x in H if x['orig_due_date'] and (x['completed_at'] or '')[:10]<=x['orig_due_date']); ds=[dur(x) for x in H if dur(x) is not None]
    for i,(k,v) in enumerate([('Total completed',len(H)),('Completed on time',on),('Average duration (days)',round(sum(ds)/len(ds),1) if ds else 0)],5): ws.cell(i,1,k).font=Font(bold=True); ws.cell(i,2,v).alignment=Alignment(horizontal='left')
    hd=['Working List','PIC Owner','Additional PIC','Customer / Project','Category','Priority','Created Date','Start Date','Original Deadline','Actual Completion','Duration (days)','Final Status','On Time','Remarks']; r0=9
    for j,h in enumerate(hd,1): x=ws.cell(r0,j,h); x.font=Font(bold=True,color='FFFFFF'); x.fill=PatternFill('solid',fgColor='1F3A8A'); x.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
    for i,x in enumerate(H,r0+1):
        cd=(x['completed_at'] or '')[:10]; vals=[x['title'],pn(pics,x['owner_id']),', '.join(pn(pics,a) for a in addl(x)),x['customer'],x['category'],x['priority'],(x['created_at'] or '')[:10],x['start_date'],x['orig_due_date'],cd,dur(x),x['status'],('Yes' if cd<=x['orig_due_date'] else 'Late') if x['orig_due_date'] else '-',x['remarks'] or x['notes']]
        for j,v in enumerate(vals,1):
            cell=ws.cell(i,j,v); cell.border=Border(left=thin,right=thin,top=thin,bottom=thin); cell.alignment=Alignment(wrap_text=True,vertical='top')
            if i%2==0: cell.fill=PatternFill('solid',fgColor='EEF2FF')
    for j,w in enumerate([34,14,18,26,16,10,12,12,14,14,12,12,9,36],1): ws.column_dimensions[chr(64+j)].width=w
    ws.freeze_panes=ws.cell(r0+1,1); ws.page_setup.orientation='landscape'; ws.page_setup.fitToWidth=1; ws.page_setup.fitToHeight=0; ws.sheet_properties.pageSetUpPr.fitToPage=True; ws.print_title_rows=f'{r0}:{r0}'
    b=io.BytesIO(); wb.save(b); return b.getvalue()
def save_item(c,usr,pid,d):
    me=usr['username']; d={k:v for k,v in d.items() if k in FIELDS or k=='id'}
    for k,v in list(d.items()):
        if v=='' and k not in('description','notes','remarks'): d[k]=None
    if d.get('progress') is not None: d['progress']=max(0,min(100,int(d['progress'])))
    if 'additional_pics' in d: d['additional_pics']=','.join(str(int(s)) for s in (d['additional_pics'] or '').split(',') if s.strip().isdigit()) or None
    if d.get('owner_id'): d['owner_id']=int(d['owner_id'])
    pics=rows(c,'select * from wl_pics'); E=lambda code,m:(code,{'error':m})
    if d.get('lead_id'):
        l=one(c,'select * from leads where id=?',(d['lead_id'],))
        if l and not d.get('customer'): d['customer']=l['end_user']
    if d.get('id'):
        old=one(c,'select * from wl_items where id=?',(d['id'],))
        if not old: return E(404,'Working list not found')
        if not edt(usr,pid,old): return E(403,'You can only update your own working lists')
        if 'owner_id' in d and not d['owner_id']: return E(400,'PIC Owner is required')
        if 'title' in d and not (d['title'] or '').strip(): return E(400,'Title is required')
        if d.get('owner_id') and d['owner_id']!=old['owner_id'] and 'bd_edit_all' not in usr['_p'] and old['owner_id']!=pid: return E(403,'Only the PIC Owner or a Manager can change the owner')
        i=old['id']; d.pop('id'); ch={k:v for k,v in d.items() if str(old.get(k) if old.get(k) is not None else '')!=str(v if v is not None else '')}
        if not ch: return 200,{'id':i}
        if 'status' in ch and (ch['status']=='Completed' or old['status']=='Completed') and 'bd_complete' not in usr['_p']: return E(403,'You do not have permission to complete or reopen working lists')
        auto=set()
        if 'status' in ch:
            if ch['status']=='Completed': ch['completed_at']=now(); auto.add('progress'); ch['progress']=100
            elif old['status']=='Completed':
                ch['completed_at']=None
                if (ch.get('progress',old['progress']) or 0)>=100: ch['progress']=90; auto.add('progress')
        c.execute('update wl_items set '+','.join(k+'=?' for k in ch)+',updated_at=? where id=?',[*ch.values(),now(),i]); other=[]
        for k,v in ch.items():
            if k=='status':
                if v=='Completed': log(c,i,me,'Completed',f"Marked as completed"+(f" - {ch.get('remarks')}" if ch.get('remarks') else ''))
                elif old['status']=='Completed': log(c,i,me,'Reopened',f"Reopened → {v} (back to Active Working List)")
                else: log(c,i,me,'Status Changed',f"{old['status']} → {v}")
            elif k=='progress' and 'progress' not in auto: log(c,i,me,'Progress Updated',f"{old['progress'] or 0}% → {v}%")
            elif k=='due_date': log(c,i,me,'Deadline Changed',f"{old['due_date'] or '-'} → {v or '-'}")
            elif k=='owner_id': log(c,i,me,'PIC Changed',f"Owner {pn(pics,old['owner_id'])} → {pn(pics,v)}"); notify(c,[v,old['owner_id']],i,'pic',f"PIC owner of \"{old['title']}\" changed: {pn(pics,old['owner_id'])} → {pn(pics,v)}",pid)
            elif k=='additional_pics':
                log(c,i,me,'PIC Changed',f"Additional PIC: {', '.join(pn(pics,a) for a in addl(old)) or '-'} → {', '.join(pn(pics,int(a)) for a in (v or '').split(',') if a) or '-'}"); notify(c,[int(a) for a in (v or '').split(',') if a],i,'pic',f"You were added to \"{old['title']}\"",pid)
            elif k=='followup_date': log(c,i,me,'Follow Up Added',f"Follow-up date {old['followup_date'] or '-'} → {v or '-'}")
            elif k not in('completed_at','remarks'): other.append(f"{k}: {str(old.get(k) or '-')[:40]} → {str(v or '-')[:40]}")
        if other: log(c,i,me,'Edited','; '.join(other)[:500])
        c.commit(); return 200,{'id':i}
    if not (d.get('title') or '').strip(): return E(400,'Title is required')
    if 'bd_create' not in usr['_p']: return E(403,'You do not have permission to add working lists')
    if 'bd_edit_all' not in usr['_p']: d['owner_id']=pid
    if not d.get('owner_id'): return E(400,'PIC Owner is required')
    if 'bd_edit_all' not in usr['_p'] and not pid: return E(403,'Your account is not linked to a PIC')
    d.update(title=d['title'].strip(),status=d.get('status') if d.get('status') in('Not Started','In Progress','Waiting') else 'Not Started',priority=d.get('priority') or 'Medium',progress=d.get('progress') or 0,created_at=now(),updated_at=now(),created_by=me,orig_due_date=d.get('due_date'))
    i=c.execute('insert into wl_items('+','.join(d)+') values('+','.join('?'*len(d))+')',list(d.values())).lastrowid
    log(c,i,me,'Created',f"\"{d['title']}\" created for {pn(pics,d['owner_id'])}"+(f", deadline {d['due_date']}" if d.get('due_date') else '')); notify(c,[d['owner_id']],i,'assign',f"New working list assigned to you: \"{d['title']}\"",pid); c.commit(); return 200,{'id':i}
def handle(m,p,q,d,c,usr):
    usr=dict(usr); usr['_p']=perm_set(c,usr); P=usr['_p']; me=usr['username']; a=p[0] if p else ''; E=lambda code,msg:(code,{'error':msg}); me_pic=pic_of(c,usr); pid=me_pic and me_pic['id']
    if a=='ping': touch(me); return 200,{'ok':1}
    if m=='GET':
        if a=='board': return 200,board(c,usr)
        if a=='item':
            x=one(c,'select * from wl_items where id=?',(p[1],))
            if not x or not vis(usr,pid,x): return E(404,'Working list not found')
            x['lead']=one(c,'select id,end_user,category,status,amount,close_date,pic_sales from leads where id=?',(x['lead_id'],)) if x['lead_id'] else None; x['editable']=edt(usr,pid,x)
            return 200,dict(item=x,activity=rows(c,'select * from wl_activity where item_id=? order by id desc limit 300',(x['id'],)),files=rows(c,'select id,filename,size,uploaded_by,ts from wl_files where item_id=?',(x['id'],)))
        if a=='leads':
            s='%'+q.get('q',[''])[0].lower()+'%'; return 200,rows(c,"select id,end_user,category,status,amount from leads where lower(coalesce(end_user,'')||' '||coalesce(category,'')) like ? order by id limit 30",(s,))
        if a=='notifs':
            st=rows(c,'select * from wl_notif where pic_id=? order by id desc limit 30',(pid,)) if pid else []; return 200,dict(items=st,unread=sum(1 for s in st if not s['is_read']))
        if a=='perms':
            if not ({'app_config','bd_manage_pics','bd_manage_accounts'}&P): return E(403,'Not allowed')
            return 200,dict(perms=[dict(key=k,label=l,group=g) for k,l,g,_ in PERMS],roles=ROLES,matrix={r:{k:(1 if r=='admin' else v) for k,v in [(x['perm'],x['allowed']) for x in rows(c,'select perm,allowed from role_perms where role=?',(r,))]} for r in ROLES},editable='app_config' in P)
        if a=='export':
            if 'bd_export' not in P: return E(403,'You do not have permission to export')
            return 200,{'__file__':export_xlsx(c,usr,q),'name':'historical_working_list.xlsx','ct':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
        if a=='file':
            f=one(c,'select * from wl_files where id=?',(p[1],)); x=f and one(c,'select * from wl_items where id=?',(f['item_id'],))
            if not f or not x or not vis(usr,pid,x): return E(404,'File not found')
            try: return 200,{'__file__':open(os.path.join('attachments',f['stored']),'rb').read(),'name':f['filename'].replace('"',''),'ct':'application/octet-stream'}
            except OSError: return E(404,'File missing on disk')
        return E(404,'Unknown endpoint')
    if m=='DELETE':
        if a=='item':
            if 'bd_delete' not in P: return E(403,'You do not have permission to delete working lists')
            x=one(c,'select * from wl_items where id=?',(p[1],))
            if not x: return E(404,'Not found')
            log(c,x['id'],me,'Deleted',f"\"{x['title']}\" deleted by Admin (activity log is kept)")
            for f in rows(c,'select * from wl_files where item_id=?',(x['id'],)):
                try: os.remove(os.path.join('attachments',f['stored']))
                except OSError: pass
            c.execute('delete from wl_files where item_id=?',(x['id'],)); c.execute('delete from wl_items where id=?',(x['id'],)); c.commit(); return 200,{'ok':1}
        if a=='file':
            f=one(c,'select * from wl_files where id=?',(p[1],)); x=f and one(c,'select * from wl_items where id=?',(f['item_id'],))
            if not f or not edt(usr,pid,x): return E(403,'Not allowed')
            try: os.remove(os.path.join('attachments',f['stored']))
            except OSError: pass
            c.execute('delete from wl_files where id=?',(f['id'],)); log(c,x['id'],me,'Edited',f"Attachment removed: {f['filename']}"); c.commit(); return 200,{'ok':1}
        return E(404,'Unknown endpoint')
    if a=='item': return save_item(c,usr,pid,d)
    if a=='followup':
        x=one(c,'select * from wl_items where id=?',(d.get('id'),))
        if not x or not edt(usr,pid,x): return E(403,'Not allowed')
        if not d.get('date'): return E(400,'Follow-up date is required')
        c.execute('update wl_items set followup_date=?,updated_at=? where id=?',(d['date'],now(),x['id'])); log(c,x['id'],me,'Follow Up Added',f"Follow up on {d['date']}"+(f": {d['note'].strip()}" if (d.get('note') or '').strip() else '')); c.commit(); return 200,{'ok':1}
    if a=='upload':
        x=one(c,'select * from wl_items where id=?',(d.get('item_id'),))
        if not x or not edt(usr,pid,x): return E(403,'Not allowed')
        raw=base64.b64decode(d.get('data') or '')
        if not raw or len(raw)>10*1024*1024: return E(413,'File is empty or larger than 10 MB')
        name=os.path.basename(d.get('filename') or 'file'); safe=re.sub(r'[^\w.\- ]','_',name)[:80]; os.makedirs('attachments',exist_ok=True); stored=f"{x['id']}_{secrets.token_hex(4)}_{safe}"
        open(os.path.join('attachments',stored),'wb').write(raw); c.execute('insert into wl_files(item_id,filename,stored,size,uploaded_by,ts) values(?,?,?,?,?,?)',(x['id'],name,stored,len(raw),me,now())); log(c,x['id'],me,'Edited',f"Attachment added: {name}"); c.execute('update wl_items set updated_at=? where id=?',(now(),x['id'])); c.commit(); return 200,{'ok':1}
    if a=='pic':
        if 'bd_manage_pics' not in P: return E(403,'You do not have permission to manage PICs')
        if not (d.get('name') or '').strip(): return E(400,'Name is required')
        if d.get('id'): c.execute('update wl_pics set name=?,role_title=?,linked_user=?,active=? where id=?',(d['name'].strip(),d.get('role_title'),d.get('linked_user') or None,1 if d.get('active',1) else 0,d['id']))
        else: c.execute('insert into wl_pics(name,role_title,linked_user,active,position,color) values(?,?,?,1,(select coalesce(max(position),-1)+1 from wl_pics),?)',(d['name'].strip(),d.get('role_title'),d.get('linked_user') or None,COLORS[c.execute('select count(*) from wl_pics').fetchone()[0]%8]))
        c.commit(); return 200,{'ok':1}
    if a=='perms':
        if 'app_config' not in P: return E(403,'Only users allowed to edit application configuration can change access rules')
        k=d.get('perm'); r=d.get('role')
        if r=='admin' or r not in ROLES or k not in {x[0] for x in PERMS}: return E(400,'Invalid rule (Admin always has full access)')
        c.execute('insert or replace into role_perms(role,perm,allowed) values(?,?,?)',(r,k,1 if d.get('allowed') else 0)); c.commit(); return 200,{'ok':1}
    if a=='account':
        if 'bd_manage_accounts' not in P: return E(403,'You do not have permission to create PIC accounts')
        pc=one(c,'select * from wl_pics where id=?',(d.get('pic_id'),)); un=(d.get('username') or '').strip().lower(); pw=d.get('password') or ''; rl=d.get('role') if d.get('role') in('pic','manager','viewer') else 'pic'
        if not pc: return E(404,'PIC not found')
        if not re.fullmatch(r'[a-z0-9._-]{3,30}',un): return E(400,'Username: 3-30 characters (letters, numbers, . _ -)')
        if len(pw)<6: return E(400,'Password must be at least 6 characters')
        ex=one(c,'select * from users where lower(username)=?',(un,)); s=secrets.token_hex(8)
        if ex and ex['role']=='admin': return E(409,'That username belongs to an Admin account')
        if ex: c.execute('update users set pw=?,salt=?,role=?,pic=? where id=?',(hp(pw,s),s,rl,pc['name'],ex['id']))
        else: c.execute('insert into users(username,pw,salt,role,pic) values(?,?,?,?,?)',(un,hp(pw,s),s,rl,pc['name']))
        c.execute('update wl_pics set linked_user=? where id=?',(un,pc['id'])); c.commit(); return 200,{'created':not ex,'username':un}
    if a=='password':
        u=one(c,'select * from users where username=?',(me,))
        if not u or hp(d.get('old') or '',u['salt'])!=u['pw']: return E(403,'Current password is incorrect')
        if len(d.get('new') or '')<6: return E(400,'New password must be at least 6 characters')
        s=secrets.token_hex(8); c.execute('update users set pw=?,salt=? where id=?',(hp(d['new'],s),s,u['id'])); c.commit(); return 200,{'ok':1}
    if a=='notifs_read':
        if pid: c.execute('update wl_notif set is_read=1 where pic_id=?',(pid,)); c.commit()
        return 200,{'ok':1}
    return E(404,'Unknown endpoint')
