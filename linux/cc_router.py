"""Local, opt-in Claude Code sessions. No generic shell or transcript access."""
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
import uuid

BASE = Path.home()/'.local/state/muse-bridge'
TOOLS = {
    'list_sessions': ('List allowed projects and enrolled Claude Code sessions before routing.', ()),
    'get_progress': ('Read status and latest reply for one enrolled Claude Code session.', ('session',)),
    'create_session': ('Start a restricted Claude Code task only on explicit user request.', ('project','session','message')),
    'send_message': ('Queue a follow-up for an enrolled session. Never use to approve actions.', ('session','message')),
    'resume_session': ('Resume a stopped managed session with a new user request.', ('session','message')),
}
FIELDS = {'project':'Local project alias from list_sessions', 'session':'Unique user-chosen ASCII alias, e.g. build-1',
          'message':'User request for Claude Code, no credentials or private data'}
DEVICE = {'claude.'+k.replace('_','.'): k for k in TOOLS}
ALIAS = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}')

def spec(keys):
    return {k:{'type':'string','description':FIELDS[k]} for k in keys}

def projects():
    path = BASE/'projects.json'
    if path.stat().st_mode & 0o077:
        raise ValueError('projects.json requires mode 600')
    items = json.loads(path.read_text())
    return {name:str(Path(path).resolve(strict=True)) for name,path in items.items()
            if ALIAS.fullmatch(name) and Path(path).is_absolute() and Path(path).is_dir()}

def ident():
    return str(uuid.uuid4())

class Router:
    def __init__(self, root, allowed):
        self.allowed = allowed
        self.path = root/'sessions.sqlite'
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(
                name TEXT PRIMARY KEY, project TEXT, directory TEXT, id TEXT UNIQUE, kind TEXT,
                heartbeat REAL, started INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, name TEXT, message TEXT, state TEXT, reply TEXT DEFAULT '',
                notify TEXT, updated REAL);
            """)

    @contextlib.contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def allowed_session(self, row):
        return row and self.allowed.get(row['project']) == row['directory']

    def summary(self, db, s, detail=False):
        job = db.execute("SELECT * FROM jobs WHERE name=? ORDER BY rowid DESC LIMIT 1",(s['name'],)).fetchone()
        state = job['state'] if job else 'idle'
        if s['kind']=='channel' and time.time()-s['heartbeat']>15:
            state='offline'
        result={'session':s['name'],'project':s['project'],'kind':s['kind'],'state':state}
        if detail and job:
            result.update(request_id=job['id'], reply=job['reply'], updated=job['updated'], delivery=job['notify'])
            if state=='queued':
                result['ahead']=db.execute("SELECT count(*) FROM jobs WHERE name=? AND state IN ('running','delivered')",(s['name'],)).fetchone()[0]
        return result

    def activity(self):
        """Counts only. Never publish local session names, ids, messages or paths."""
        try:
            p=subprocess.run(['claude','agents','--json'],capture_output=True,text=True,
                             timeout=4,check=True)
            entries=json.loads(p.stdout)
            if not isinstance(entries,list):
                return None
            return {name:sum(1 for item in entries if isinstance(item,dict)
                        and item.get('kind')=='interactive' and item.get('cwd')==path)
                    for name,path in self.allowed.items()}
        except (ValueError,subprocess.SubprocessError,OSError):
            return None

    def call(self, tool, args, notify=False):
        if tool not in TOOLS or not isinstance(args,dict) or set(args)!=set(TOOLS[tool][1]):
            raise ValueError('unknown command or arguments')
        if any(not isinstance(v,str) or not v.strip() or len(v)>3000 or '\x00' in v for v in args.values()):
            raise ValueError('invalid text, maximum 3000 characters')
        counts = self.activity() if tool=='list_sessions' else None
        name=args.get('session')
        if name and not ALIAS.fullmatch(name):
            raise ValueError('invalid session alias')
        now=time.time()
        with self.db() as db:
            if tool=='list_sessions':
                rows=[self.summary(db,s) for s in db.execute("SELECT * FROM sessions ORDER BY heartbeat DESC") if self.allowed_session(s)]
                return dict(projects=list(self.allowed),sessions=rows[:20],total=len(rows),
                            interactive_counts=counts, note='Only enrolled session aliases can receive messages.')
            s=db.execute("SELECT * FROM sessions WHERE name=?",(name,)).fetchone()
            if tool=='create_session':
                project=args['project']
                if s or project not in self.allowed:
                    raise ValueError('unknown project or alias already taken')
                db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,0)",
                           (name,project,self.allowed[project],ident(),'managed',now))
            elif not self.allowed_session(s):
                raise ValueError('session not enrolled')
            elif tool=='get_progress':
                return self.summary(db,s,True)
            elif s['kind']=='channel':
                if tool=='resume_session' or now-s['heartbeat']>15:
                    raise ValueError('reconnect this interactive channel locally')
            elif tool=='resume_session':
                if not s['started'] or db.execute("SELECT 1 FROM jobs WHERE name=? AND state IN ('running','queued')",(name,)).fetchone():
                    raise ValueError('session has not completed a turn or is busy')
            if db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running','delivered')").fetchone()[0]>=12:
                raise ValueError('queue full')
            req=ident()
            db.execute("INSERT INTO jobs VALUES (?,?,?,'queued','',?,?)",
                       (req,name,args['message'],'pending' if notify else 'local',now))
            return dict(session=name,request_id=req,state='queued')

    def enroll(self,name,project,cwd):
        if not ALIAS.fullmatch(name) or self.allowed.get(project)!=str(cwd.resolve()):
            raise ValueError('choose an allowed alias and start in its project root')
        token=ident()
        with self.db() as db:
            old=db.execute("SELECT * FROM sessions WHERE name=?",(name,)).fetchone()
            if old:
                if not self.allowed_session(old) or old['kind']!='channel' or old['project']!=project or time.time()-old['heartbeat']<15:
                    raise ValueError('alias unavailable')
                db.execute("UPDATE sessions SET id=?,heartbeat=? WHERE name=?",(token,time.time(),name))
            else:
                db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,1)",(name,project,str(cwd.resolve()),token,'channel',time.time()))
        return token

    def take(self, channel=None):
        now=time.time()
        with self.db() as db:
            if channel and not db.execute("UPDATE sessions SET heartbeat=? WHERE id=? AND kind='channel'",(now,channel)).rowcount:
                raise ValueError('channel is no longer enrolled')
            for row in db.execute("""SELECT j.id AS job,j.message,s.* FROM jobs j JOIN sessions s ON s.name=j.name
                    WHERE j.state='queued' AND s.kind=? AND NOT EXISTS
                    (SELECT 1 FROM jobs x WHERE x.name=j.name AND x.state IN ('running','delivered'))
                    ORDER BY j.rowid""",('channel' if channel else 'managed',)):
                if not self.allowed_session(row) or (channel and channel!=row['id']):
                    continue
                db.execute("UPDATE jobs SET state=?,updated=? WHERE id=?",('delivered' if channel else 'running',now,row['job']))
                return dict(row)

    def finish(self,job,reply,ok=True):
        with self.db() as db:
            if not db.execute("UPDATE jobs SET state=?,reply=?,updated=? WHERE id=? AND state IN ('running','delivered')",
                              ('done' if ok else 'failed',reply[:900],time.time(),job['job'])).rowcount:
                raise ValueError('request is no longer active')
            if ok:
                db.execute('UPDATE sessions SET started=1 WHERE id=?',(job['id'],))

    def execute(self,job):
        # All executable names, flags and paths are local. Remote text goes only to stdin.
        cmd=['claude','-p','--restricted','--strict-mcp-config','--disable-slash-commands',
             '--tools','Read,Grep,Glob','--permission-mode','dontAsk','--output-format','json',
             '--resume' if job['started'] else '--session-id',job['id']]
        try:
            cwd=Path(job['directory'])
            if not self.allowed_session(job) or str(cwd.resolve())!=job['directory']:
                raise ValueError('directory changed')
            p=subprocess.run(cmd,cwd=cwd,input=job['message'],capture_output=True,text=True,timeout=900)
            out=json.loads(p.stdout)
            if p.returncode or not isinstance(out,dict) or out.get('is_error') or out.get('session_id')!=job['id']:
                raise ValueError('Claude turn failed')
            text=out['result']
            if not isinstance(text,str):
                raise ValueError('missing reply')
        except (ValueError,OSError,KeyError,subprocess.TimeoutExpired):
            self.finish(job,'Claude Code did not complete. Check local auth, permissions and session state.',False)
        else:
            self.finish(job,text)

class MuseCommands:
    def __init__(self,router,authorized=lambda:True):
        self.router=router
        self.authorized=authorized

    def specs(self,**kwargs):
        return {name:dict(description=TOOLS[tool][0],required=spec(TOOLS[tool][1]),optional={},timeout_ms=10000)
                for name,tool in DEVICE.items()}

    def run(self,name,params,timeout_ms=None):
        if not self.authorized() or name not in DEVICE:
            return {'ok':False,'error':'unknown command'}
        try:
            return {'ok':True,'payload':self.router.call(DEVICE[name],params,notify=True)}
        except ValueError as exc:
            return {'ok':False,'error':str(exc)}
        except Exception:
            return {'ok':False,'error':'local bridge unavailable'}
