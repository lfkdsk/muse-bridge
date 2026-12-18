"""Local decision bridge. Each question has its own private Muse side chat."""
import argparse
import asyncio
import contextlib
import fcntl
import json
import os
import re
import sqlite3
import string
import sys
import time
import uuid

from pathlib import Path
import subprocess
from link_socket import LinkSocket
from musegadget import config, identity, service
from musegadget.link_client import acknowledgement
from musegadget.muse_turn import _acknowledged_message_ids
from musegadget.terminal_chat import LiveUsers

PRIVATE = Path.home()/'.local/state/muse-bridge'
os.umask(0o077)
os.environ[config.STATE_DIR_ENV] = str(PRIVATE/'gadget')
os.environ.pop(config.SDK_TOKEN_ENV, None)
LETTERS = string.ascii_uppercase

class NoCommands:
    def specs(self, **kwargs):
        return {}

    def run(self, *args, **kwargs):
        return {'ok':False, 'error':'Device commands disabled'}

def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS decisions(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, question TEXT NOT NULL,
        options TEXT NOT NULL, expires REAL NOT NULL, state TEXT NOT NULL,
        reply TEXT, sent_ids TEXT DEFAULT '[]')""")
    return db

def create(db, owner, question, options, timeout):
    ident = str(uuid.uuid4())
    db.execute('INSERT INTO decisions(id,owner,question,options,expires,state) VALUES(?,?,?,?,?,?)',
               (ident,owner,question,json.dumps(options,ensure_ascii=False),time.time()+timeout,'pending'))
    return ident

def get(db, ident):
    db.execute("UPDATE decisions SET state='expired' WHERE id=? AND expires<=? AND state IN ('pending','sending','waiting')",
               (ident,time.time()))
    return db.execute('SELECT * FROM decisions WHERE id=?',(ident,)).fetchone()

def prompt(row):
    options = json.loads(row['options'])
    lines = [f'【编程任务 · {row["id"][:8]}】', row['question'], '',
             f'请使用 Muse 原生单选提问工具，在当前聊天展示一张有 {len(options)} 个可点击选项的选择卡片。',
             '按钮逐字保留字母和选项，点击后发送所选按钮文字。若无法显示卡片，列出选项让本人回复字母，可附说明。',
             '只展示一次。请勿代选、执行任务或发起操作审批。']
    lines.extend(f'{key}. {value}' for key,value in zip(LETTERS,options))
    return '\n'.join(lines)

def accept(db,row,text):
    options = json.loads(row['options'])
    stripped = text.strip()
    choice = re.fullmatch(r'\s*([a-zA-Z])(?:[\s,，。:：、.]+(.*))?\s*', text, re.S)
    if choice and LETTERS.index(choice[1].upper()) < len(options):
        code = choice[1].upper()
        comment = (choice[2] or '').strip()
        if comment == options[LETTERS.index(code)]:
            comment = ''
    elif options.count(stripped) == 1:
        code, comment = LETTERS[options.index(stripped)], ''
    else:
        return False
    result = dict(choice=code,option=options[LETTERS.index(code)],comment=comment)
    cursor = db.execute("""UPDATE decisions SET state='answered',reply=?
        WHERE id=? AND owner=? AND state='waiting' AND expires>?""",
        (json.dumps(result,ensure_ascii=False),row['id'],row['owner'],time.time()))
    return cursor.rowcount == 1

async def relay(db,row,session):
    if isinstance(session, LinkSocket):
        # Subscribe before posting. A failed subscription leaves the question pending.
        async with session.open_chat(row['id']) as chat:
            return await relay(db,row,chat)
    ident = row['id']
    if row['state']=='pending':
        # Do not replay an uncertain send on a network drop.
        if not db.execute("UPDATE decisions SET state='sending' WHERE id=? AND state='pending' AND expires>?",
                          (ident,time.time())).rowcount:
            return
        response = await session.send_chat(prompt(row), ident)
        ids = _acknowledged_message_ids(acknowledgement(response))
        db.execute("UPDATE decisions SET state='waiting',sent_ids=? WHERE id=? AND state='sending'",
                   (json.dumps(list(ids)),ident))
    row = get(db,ident)
    if row['state']!='waiting':
        return
    users = LiveUsers(ident)
    for message_id in json.loads(row['sent_ids']):
        users.remember(message_id)
    async for event in session.subscribe_chat(ident):
        for text in users.feed(event):
            if accept(db,row,text):
                return

async def dispatch(db,owner,client):
    tasks = {}
    again = {}
    try:
        while True:
            for ident,task in list(tasks.items()):
                if get(db,ident)['state'] not in ('pending','sending','waiting'):
                    task.cancel()
                if task.done():
                    if not task.cancelled() and task.exception():
                        print('连接中断或投递未确认',ident[:8],type(task.exception()).__name__,file=sys.stderr)
                    db.execute("UPDATE decisions SET state='uncertain' WHERE id=? AND state='sending'",(ident,))
                    again[ident] = time.time()+4
                    del tasks[ident]
            pending = db.execute("""SELECT * FROM decisions WHERE owner=? AND expires>?
                AND state IN ('pending','waiting','sending')""",(owner,time.time())).fetchall()
            if not pending and not tasks:
                return
            session = client if isinstance(client, LinkSocket) else client._routable()
            if session:
                for row in pending:
                    ident = row['id']
                    if ident not in tasks and time.time()>=again.get(ident,0):
                        tasks[ident]=asyncio.create_task(relay(db,row,session))
            await asyncio.sleep(.5)
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(),return_exceptions=True)

async def worker(db,owner):
    db.execute("UPDATE decisions SET state='uncertain' WHERE state='sending' AND owner=?",(owner,))
    if owner.startswith("link:"):
        return await dispatch(db,owner,LinkSocket(config.socket_path()))
    client = service.Service(identity=identity.load_or_create(),executor=NoCommands(),
        sdk_token=config.sdk_token(),display_name='Muse Bridge',model_id='decision-bridge',
        model_name='Linux Decision Bridge',guide=None)
    runner=asyncio.create_task(client.run())
    dispatcher=asyncio.create_task(dispatch(db,owner,client))
    try:
        done,_=await asyncio.wait([runner,dispatcher],return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        client.stop()
        dispatcher.cancel()
        await asyncio.gather(dispatcher,runner,return_exceptions=True)

def report(row):
    state=row['state']
    result={'request_id':row['id'],'status':state}
    if row['reply']:
        result.update(json.loads(row['reply']))
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if state=='answered' else 2

async def wait_for_choice(db, owner, ident):
    # One process owns the SDK connection. Simultaneous callers share it via SQLite.
    import hashlib
    lock = 'runner.lock'
    if owner.startswith('link:'):
        lock = 'link-' + hashlib.sha256(owner.encode()).hexdigest() + '.lock'
    handle=(PRIVATE/lock).open('a')
    task=None
    last=None
    try:
        while True:
            row=get(db,ident)
            if not row or row['owner']!=owner:
                raise SystemExit('本次配对中没有该请求。')
            if row['state'] not in ('pending','sending','waiting'):
                return report(row)
            if row['state']!=last:
                print(ident,row['state'],file=sys.stderr,flush=True)
                last=row['state']
            if not task:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    task=asyncio.create_task(worker(db,owner))
            elif task.done():
                task.result()
                task=None
            await asyncio.sleep(.5)
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        handle.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--link', action='store_true', default=os.getenv("MUSE_BRIDGE_LINK")=="1",
                        help="复用已配对的 musegadget 服务，套接字由 MUSEGADGET_SOCKET 指定")
    commands=parser.add_subparsers(dest='cmd',required=True)
    commands.add_parser('demo')

    ask=commands.add_parser('ask')
    ask.add_argument('--background', action='store_true')
    ask.add_argument('question')
    ask.add_argument('options',nargs='+')
    ask.add_argument('--timeout',type=int,default=86400)
    for name in ('wait','status','cancel'):
        commands.add_parser(name).add_argument('id')
    args=parser.parse_args()

    if args.link:
        socket_path=config.socket_path()
        if not socket_path.is_absolute():
            parser.error("请使用绝对套接字路径")
        owner="link:"+str(socket_path)
        os.environ["MUSE_BRIDGE_LINK"]="1"
        if args.cmd in ("demo","ask") and not socket_path.is_socket():
            parser.error("未找到 musegadget 服务套接字，请检查 MUSEGADGET_SOCKET")
        if args.cmd != "status":
            PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    else:
        pairing=config.load_json(config.PAIRING_FILE)
        if not pairing:
            raise SystemExit('Linux 尚未绑定 Muse。已有 musegadget 服务可使用 --link。')
        owner=pairing['pairing_id']
    if args.cmd=='status':
        path=PRIVATE/'decisions.sqlite'
        if not path.exists():
            parser.error('请求不存在')
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=10)
        db.row_factory=sqlite3.Row
        result=db.execute('SELECT * FROM decisions WHERE id=? AND owner=?',(args.id,owner)).fetchone()
        if not result:
            parser.error('请求不存在')
        row=dict(result)
        if row['state'] in ('pending','sending','waiting') and row['expires']<=time.time():
            row['state']='expired'
        report(row)
        return 0
    db=connect(PRIVATE/'decisions.sqlite')
    if args.cmd=='demo':
        ident=create(db,owner,'这是一条无副作用的测试题。你希望下一次任务汇报采用哪种风格？',
                     ['简短摘要','详细过程'],1800)
    elif args.cmd=='ask':
        if not 2<=len(args.options)<=26 or args.timeout<1:
            parser.error('需要 2 到 26 个选项和正数超时秒数')
        ident=create(db,owner,args.question,args.options,args.timeout)
    else:
        ident=args.id
        row=get(db,ident)
        if not row or row['owner']!=owner:
            parser.error('请求不存在')
        if args.cmd=='cancel':
            db.execute("UPDATE decisions SET state='cancelled' WHERE id=? AND state IN ('pending','sending','waiting')",(ident,))
        if args.cmd!='wait':
            report(get(db,ident))
            return 0
    if getattr(args, 'background', False):
        with (PRIVATE/(ident+'.log')).open('xb') as log:
            child=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'wait',ident],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=log,start_new_session=True,close_fds=True)
        print(json.dumps(dict(request_id=ident,status='pending')))
        return 0
    return asyncio.run(wait_for_choice(db,owner,ident))

if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
