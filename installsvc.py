"""Personal install links: ONE link per person -> opens the app already signed in to THEIR account and guides the installation
(Android / iPhone). Tokens are random; only SHA-256 hashes are stored. A long-lived *device token* is placed in the start URL of the
installed app, because an app added to the iPhone Home Screen does not share cookies with Safari."""
import hashlib, secrets, time, json
import worklist
H=lambda t: hashlib.sha256(str(t).encode()).hexdigest()
DAY=86400; DEVICE_IDLE_DAYS=180
def create_link(c,user_id,by,hours=168,max_uses=2):
    t=secrets.token_urlsafe(24); now=time.time(); hours=max(1,min(int(hours),24*30)); max_uses=max(1,min(int(max_uses),5))
    c.execute('insert into install_links(h,user_id,created_by,created,expires,max_uses,uses) values(?,?,?,?,?,?,0)',(H(t),user_id,by,now,now+hours*3600,max_uses)); c.commit(); return t,now+hours*3600
def redeem(c,token,ua=''):
    """-> (user dict, device_token) or (None, reason)"""
    r=c.execute('select * from install_links where h=?',(H(token),)).fetchone()
    if not r: return None,'invalid'
    if r['expires']<time.time(): return None,'expired'
    if r['uses']>=r['max_uses']: return None,'used'
    u=c.execute('select * from users where id=?',(r['user_id'],)).fetchone()
    if not u: return None,'invalid'
    d=secrets.token_urlsafe(24); now=time.time()
    c.execute('update install_links set uses=uses+1 where h=?',(r['h'],))
    c.execute('insert into device_tokens(h,user_id,ua,created,last_used,revoked,invite_h) values(?,?,?,?,?,0,?)',(H(d),u['id'],ua[:200],now,now,r['h'])); c.commit(); return dict(u),d
def peek(c,d):
    r=c.execute('select * from device_tokens where h=?',(H(d),)).fetchone()
    if not r or r['revoked'] or time.time()-r['last_used']>DEVICE_IDLE_DAYS*DAY: return None
    u=c.execute('select * from users where id=?',(r['user_id'],)).fetchone(); return (dict(u),r['h']) if u else None
def dt_user(c,d):
    x=peek(c,d)
    if x: c.execute('update device_tokens set last_used=? where h=?',(time.time(),x[1])); c.commit()
    return x
def revoke_user(c,user_id):
    c.execute('update device_tokens set revoked=1 where user_id=?',(user_id,)); c.execute('delete from sessions where user_id=?',(user_id,)); c.execute('update install_links set expires=0 where user_id=?',(user_id,)); c.commit()
def revoke_device(c,h): c.execute('update device_tokens set revoked=1 where h=?',(h,)); c.commit()
def devices(c,user_id):
    return [dict(ua=r['ua'],created=r['created'],last_used=r['last_used'],active=not r['revoked'] and time.time()-r['last_used']<=DEVICE_IDLE_DAYS*DAY) for r in c.execute('select * from device_tokens where user_id=? order by last_used desc',(user_id,))]
def landing(c,u): return '/busdev' if worklist.pic_of(c,u) else '/'
def manifest(c,raw,d):
    m=json.loads(raw); m['id']='/'; x=peek(c,d) if d else None
    if x: m['start_url']=landing(c,x[0])+'?dt='+d
    return json.dumps(m)
def page(c,user,dev_or_reason,start=None):
    """HTML of the personal install page"""
    if user is None: data={'ok':False,'err':dev_or_reason}
    else: data={'ok':True,'name':user.get('pic') or user['username'],'user':user['username'],'start':f"{start}?dt={dev_or_reason}",'manifest':f"/manifest.webmanifest?dt={dev_or_reason}"}
    return open('install.html',encoding='utf8').read().replace('/*DATA*/null',json.dumps(data).replace('</','<\\/'))
