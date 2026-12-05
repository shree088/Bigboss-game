import argparse,copy,hmac,json,os,secrets,threading,time,random
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
BASE=Path(__file__).resolve().parent
NAMES=json.loads(os.getenv('PLAYER_NAMES','["Player 1","Player 2","Player 3","Player 4"]'))
MISSIONS=json.loads(os.getenv('PRIVATE_MISSIONS','["Make someone say they disagree with you.","Get two people to support your captaincy.","Make someone question the rules.","Get two compliments."]'))
STAGES=['Lobby','Secret Mission','Bluff Master','Bigg Boss Court','Trust or Betray','Mystery Auction','Battle of the Minds','Final Nomination','Finale: Rapid Fire','Finale: Impossible Choice','Finale: Final Speech','Winner']
QUIZ=[('If you overtake second place, what position are you in?','Second'),('A farmer has 17 sheep. All but 9 die. How many are alive?','9'),('How many months have 28 days?','12'),('Take 3 tablets, one now and one every half hour. When is the last tablet?','1 hour'),('Break, cook and eat the same 2 of 6 eggs. How many unbroken eggs remain?','4'),('Next: 1, 11, 21, 1211, 111221?','312211'),('Five machines make five items in five minutes. How long for 100 machines to make 100 items?','5 minutes'),('A clock strikes 6 times in 5 seconds. How long to strike 12 times?','11 seconds'),('Bat and ball cost ₹110. Bat costs ₹100 more. Ball cost?','₹5'),('Yesterday was Sunday. What day is the day after tomorrow?','Wednesday')]
FINALQ=[('Next: 2, 6, 12, 20, 30?','42'),('What has cities but no houses, forests but no trees, rivers but no water?','A map'),('Half of two-thirds of 90?','30'),('Two fathers and two sons eat three mangoes, one each. How?','Grandfather, father and son'),('A lily pad doubles daily and covers the lake on day 48. When half covered?','Day 47')]
PAIRS=[[[0,1],[2,3]],[[0,2],[1,3]],[[0,3],[1,2]]]
BOXES=['Jackpot: +120 coins','Thief: take up to 50 coins','Immunity: cannot be nominated','Trap: −30 coins']
CASES=['Controlling the world through WhatsApp groups','Inventing a machine that converts questions into excuses','Stealing everyone’s weekend plans','Mastermind behind disappearing biryani']
BLUFF=['Funny childhood incidents','Adventures or embarrassing situations','Strange experiences or habits','Unexpected talents or memorable incidents']
LOCK=threading.RLock(); ONLINE={}; ATTEMPTS={}; DATA=BASE/'game-state.json'; STATE=None
def fail(m):raise ValueError(m)
def fresh():
    codes=json.loads(os.getenv('GAME_CODES','null')) or [str(x) for x in random.SystemRandom().sample(range(10**11,10**12),5)]
    boxes=list(range(4));secrets.SystemRandom().shuffle(boxes)
    return dict(codes=codes,tokens={},scores=[100]*4,stage=0,round=0,closed=False,missions=MISSIONS[:],mission_status=['pending']*4,events=[],inbox=[[] for _ in NAMES],submissions={},auction_order=boxes,auction_sales={},auction_revealed=False,immune=None,finalists=[],final_scores=[0]*4,winner=None,announcement='Welcome to the Bigg Boss house!',result='',version=0)
def save():
    STATE['version']+=1
    tmp=DATA.with_suffix('.tmp');tmp.write_text(json.dumps(STATE,ensure_ascii=False),encoding='utf-8');os.replace(tmp,DATA)
def player(i):
    if type(i)!=int or i not in range(4):fail('Invalid contestant')
    return i
def number(i,lo,hi):
    if type(i)!=int or not lo<=i<=hi:fail('Invalid number')
    return i
def log(t):
    STATE['events'].append(dict(text=t,at=time.strftime('%H:%M:%S')));STATE['events']=STATE['events'][-200:]
def msg(i,t,side='boss'):STATE['inbox'][i].append(dict(text=t,at=time.strftime('%H:%M:%S'),**{'from':side}))
def points(i,d,reason,final=False):
    key='final_scores' if final else 'scores';old=STATE[key][i];STATE[key][i]=max(0,old+d);actual=STATE[key][i]-old
    log(f'{NAMES[i]}: {actual:+d} — {reason}');msg(i,f'{actual:+d} points: {reason}. Balance: {STATE[key][i]}')
def key():return f'{STATE["stage"]}:{STATE["round"]}'
def sub():return STATE['submissions'].get(key(),{})
def count(s):return {2:4,3:4,4:3,6:10,8:5}.get(s,1)
def prompt(s,r):
    if s==2:return f'{NAMES[r]}: tell two truths and one lie. Topic: {BLUFF[r]}. Others guess the lie.'
    if s==3:return f'{NAMES[r]} accused of {CASES[r]}. Prosecutor: {NAMES[(r+1)%4]}.'
    if s==4:return 'Choose TRUST or BETRAY. Pairs: '+' / '.join(' & '.join(NAMES[i] for i in p) for p in PAIRS[r])
    if s==6:return QUIZ[r][0]
    if s==8:return FINALQ[r][0]
    return {0:'Join using your private access code.',1:'Read your private mission.',5:'Bid verbally; host records each winning bid.',7:'Secretly nominate one eligible contestant.',9:'You receive ₹10 crore but must give ₹5 crore to another contestant. Who, why, and what will you do with the rest?',10:'Why do you deserve to win? Describe your achievement, strategy and biggest mistake.',11:'The champion has been decided.'}.get(s,'')
def options(i):
    s,r=STATE['stage'],STATE['round']
    if STATE['closed']:return None
    if s==2 and i!=r:return dict(label='Which statement is false?',items=[[str(k),f'Statement {k}'] for k in (1,2,3)])
    if s==3 and i not in (r,(r+1)%4):return dict(label='Which argument was better?',items=[[str(k),NAMES[k]] for k in (r,(r+1)%4)])
    if s==4:return dict(label='Secret decision',items=[['T','TRUST'],['B','BETRAY']])
    if s in (6,8) and (s==6 or i in STATE['finalists']):return dict(label='Your private answer',text=True)
    if s==7:return dict(label='Nominate one contestant',items=[[str(k),NAMES[k]] for k in range(4) if k!=i and k!=STATE['immune']])
    if s in (9,10) and i not in STATE['finalists']:return dict(label='Jury vote',items=[[str(k),NAMES[k]] for k in STATE['finalists']])
def view(role):
    s,r=STATE['stage'],STATE['round'];host=role=='host'
    v={k:copy.deepcopy(STATE[k]) for k in ['scores','stage','round','closed','announcement','result','events','immune','finalists','final_scores','winner','version','auction_revealed','auction_sales']}
    v.update(names=NAMES,stages=STAGES,prompt=prompt(s,r),round_count=count(s),role=role,online=[time.time()-ONLINE.get(str(i),0)<8 for i in range(4)])
    if STATE['auction_revealed']:v['boxes']=[BOXES[x] for x in STATE['auction_order']]
    if s>=4:v['revealed_missions']=[dict(name=NAMES[i],mission=STATE['missions'][i],status=STATE['mission_status'][i]) for i in range(4)]
    if host:v.update(invite_url=os.getenv('RENDER_EXTERNAL_URL',''),codes=STATE['codes'],missions=STATE['missions'],mission_status=STATE['mission_status'],inbox=STATE['inbox'],submissions=sub(),expected=[i for i in range(4) if options(i)],answer=QUIZ[r][1] if s==6 else FINALQ[r][1] if s==8 else None)
    else:
        i=int(role);v.update(mission=STATE['missions'][i] if s>=1 else None,mission_status=STATE['mission_status'][i],inbox=STATE['inbox'][i],submission=sub().get(str(i)),input=options(i))
        if STATE['closed'] and s in (6,8):v['answer']=(QUIZ if s==6 else FINALQ)[r][1]
    return v
def advance():
    s,r=STATE['stage'],STATE['round']
    if s in (2,3,4,6,7,8,9,10) and not STATE['closed']:fail('Resolve the round first')
    if s==5 and (not STATE['auction_revealed'] or 'target' not in STATE['auction_sales'][str(STATE['auction_order'].index(1))]):fail('Complete auction first')
    if s==3 and r==3 and 'pending' in STATE['mission_status']:fail('Judge all missions first')
    if r+1<count(s):STATE['round']+=1
    else:
        if s in (7,10,11):fail('Use qualification or winner control')
        STATE['stage']+=1;STATE['round']=0
        if s==0:
            for i,m in enumerate(STATE['missions']):msg(i,'SECRET MISSION: '+m)
    STATE.update(closed=False,result='',announcement=STAGES[STATE['stage']]);log(STATE['announcement'])
def resolve(d):
    s,r=STATE['stage'],STATE['round'];v=sub();expected=[i for i in range(4) if options(i)]
    if STATE['closed'] or s not in (2,3,4,6,7,8,9,10):fail('No open voting round')
    if any(str(i) not in v for i in expected) and not d.get('allow_missing'):fail('Waiting for submissions')
    result='Round resolved'
    if s==2:
        lie=str(number(d.get('lie'),1,3))
        for i in expected:
            if str(i) in v:
                if v[str(i)]==lie:points(i,10,'Correct bluff guess')
                else:points(r,10,'Fooled '+NAMES[i])
        result='The lie was statement '+lie
    elif s==3:
        for i in expected:
            if str(i) in v:points(int(v[str(i)]),20,'Court jury vote')
    elif s==4:
        out=[]
        for a,b in PAIRS[r]:
            x,y=v.get(str(a)),v.get(str(b));amounts=(30,30) if x==y=='T' else (60,0) if x=='B' and y=='T' else (0,60) if x=='T' and y=='B' else (0,0)
            for i,n in zip((a,b),amounts):points(i,n,'Trust or Betray')
            out.append(f'{NAMES[a]}: {x or "—"} / {NAMES[b]}: {y or "—"}')
        result=' | '.join(out)
    elif s in (6,8):
        correct=d.get('correct',[])
        if not isinstance(correct,list) or len(set(correct))!=len(correct) or any(i not in expected or str(i) not in v for i in correct):fail('Invalid grading')
        for i in correct:points(i,20 if s==6 else 10,'Correct quiz answer',s==8)
        result='Answer: '+(QUIZ if s==6 else FINALQ)[r][1]
    elif s==7:
        for i in expected:
            if str(i) in v:points(int(v[str(i)]),-30,'Nomination from '+NAMES[i])
        result='Nominations resolved'
    else:
        if s==10 and d.get('host_vote') not in STATE['finalists']:fail('Choose host vote')
        for i in expected:
            if str(i) in v:points(int(v[str(i)]),10,'Jury vote',True)
        if s==10:points(d['host_vote'],10,'Host vote',True)
    STATE.update(closed=True,result=result);log(result)
def host(d):
    a=d.get('action');s=STATE['stage']
    if a=='advance':advance()
    elif a=='points':
        if s>=8:fail('Coins locked')
        points(player(d.get('player')),number(d.get('delta'),-1000,1000),str(d.get('reason','Adjustment'))[:120])
    elif a in ('message','announce','mission_edit'):
        t=str(d.get('text','')).strip()[:1000]
        if not t:fail('Enter a message')
        if a=='message':msg(player(d.get('player')),t)
        elif a=='announce':STATE['announcement']=t;log('Bigg Boss: '+t)
        else:
            if s!=0:fail('Edit missions before start')
            STATE['missions'][player(d.get('player'))]=t
    elif a=='mission':
        i=player(d.get('player'));status=d.get('status')
        if not 1<=s<=3 or STATE['mission_status'][i]!='pending' or status not in ('success','failed'):fail('Invalid mission judgment')
        STATE['mission_status'][i]=status
        if status=='success':points(i,50,'Secret mission completed')
        else:msg(i,'Mission failed')
    elif a=='resolve':resolve(d)
    elif a=='sale':
        k=number(d.get('box'),0,3);i=player(d.get('player'));b=number(d.get('bid'),10,60)
        if s!=5 or STATE['auction_revealed'] or b%10 or b>STATE['scores'][i] or str(k) in STATE['auction_sales'] or any(x['player']==i for x in STATE['auction_sales'].values()):fail('Invalid bid or box')
        STATE['auction_sales'][str(k)]=dict(player=i,bid=b);points(i,-b,'Bought mystery box')
    elif a=='reveal_auction':
        if s!=5 or STATE['auction_revealed'] or len(STATE['auction_sales'])!=4:fail('Sell all four boxes first')
        for k,b in enumerate(STATE['auction_order']):
            i=STATE['auction_sales'][str(k)]['player']
            if b==0:points(i,120,'Auction jackpot')
            elif b==2:STATE['immune']=i;msg(i,'Nomination immunity!')
            elif b==3:points(i,-30,'Auction trap')
        STATE['auction_revealed']=True;log('Mystery boxes revealed')
    elif a=='steal':
        if s!=5 or not STATE['auction_revealed']:fail('Reveal boxes first')
        sale=STATE['auction_sales'][str(STATE['auction_order'].index(1))];i=sale['player'];target=player(d.get('player'))
        if 'target' in sale or target==i:fail('Invalid theft')
        amt=min(50,STATE['scores'][target]);points(target,-amt,'Auction theft');points(i,amt,'Thief reward');sale['target']=target
    elif a=='qualify':
        f=d.get('finalists');scores=STATE['scores']
        if s!=7 or not STATE['closed'] or not isinstance(f,list) or len(f)!=2 or len(set(f))!=2 or any(i not in range(4) for i in f) or [scores[i] for i in f]!=sorted(scores,reverse=True)[:2]:fail('Select the two highest scoring contestants in order')
        STATE.update(finalists=f,final_scores=[0]*4,stage=8,round=0,closed=False,result='',announcement='Finalists: '+' & '.join(NAMES[i] for i in f));points(f[0],10,'First qualifier advantage',True);log(STATE['announcement'])
    elif a=='winner':
        i=player(d.get('player'));f=STATE['finalists'];scores=STATE['final_scores']
        if s!=10 or not STATE['closed'] or i not in f or scores[i]!=max(scores[k] for k in f):fail('Invalid winner')
        STATE.update(winner=i,stage=11,round=0,announcement=NAMES[i]+' is the Bigg Boss winner!');log(STATE['announcement'])
    else:fail('Unknown action')
def act(role,d):
    if role=='host':return host(d)
    i=int(role);a=d.get('action')
    if a=='submit':
        op=options(i);v=str(d.get('value','')).strip()[:500]
        if not op or not v or d.get('stage')!=STATE['stage'] or d.get('round')!=STATE['round']:fail('Round changed or invalid submission')
        if 'items' in op and v not in [x[0] for x in op['items']]:fail('Invalid choice')
        b=STATE['submissions'].setdefault(key(),{})
        if str(i) in b:fail('Already submitted')
        b[str(i)]=v
    elif a=='message':
        t=str(d.get('text','')).strip()[:1000]
        if not t:fail('Enter a message')
        msg(i,t,'player')
    else:fail('Not permitted')
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send_data(self,code,data,typ):
        self.send_response(code);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def js(self,code,v):self.send_data(code,json.dumps(v,ensure_ascii=False).encode(),'application/json; charset=utf-8')
    def role(self):return STATE['tokens'].get(self.headers.get('Authorization','').removeprefix('Bearer '))
    def do_GET(self):
        path=urlparse(self.path).path
        if path=='/':return self.send_data(200,(BASE/'index.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/health':return self.js(200,{'status':'ok'})
        if path!='/api/state':return self.js(404,{'error':'Not found'})
        with LOCK:
            role=self.role()
            if role is None:return self.js(401,{'error':'Please log in'})
            ONLINE[role]=time.time();return self.js(200,view(role))
    def do_POST(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=16384:fail('Invalid request size')
            d=json.loads(self.rfile.read(n));path=urlparse(self.path).path
            with LOCK:
                if path=='/api/login':
                    ip=self.headers.get('X-Forwarded-For','').split(',')[-1].strip() or self.client_address[0];now=time.time()
                    if len(ATTEMPTS)>1000:ATTEMPTS.clear()
                    attempts=[t for t in ATTEMPTS.get(ip,[]) if now-t<300]
                    if len(attempts)>=20:return self.js(429,{'error':'Too many login attempts. Try again later.'})
                    code=str(d.get('code',''));match=next((i for i,c in enumerate(STATE['codes']) if hmac.compare_digest(c,code)),None)
                    if match is None:
                        ATTEMPTS[ip]=attempts+[now];return self.js(403,{'error':'Incorrect access code'})
                    role='host' if match==0 else str(match-1);token=secrets.token_urlsafe(32);STATE['tokens'][token]=role;ONLINE[role]=now;save();return self.js(200,dict(token=token,state=view(role)))
                if path!='/api/action':return self.js(404,{'error':'Not found'})
                role=self.role()
                if role is None:return self.js(401,{'error':'Please log in'})
                before=copy.deepcopy(STATE)
                try:act(role,d);save()
                except Exception:STATE.clear();STATE.update(before);raise
                return self.js(200,view(role))
        except (ValueError,TypeError,KeyError,IndexError) as e:return self.js(400,{'error':str(e)})
        except Exception:return self.js(500,{'error':'Server error'})
if __name__=='__main__':
    STATE=json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else fresh();save()
    ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8765'))),Handler).serve_forever()
