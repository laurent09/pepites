import json,os,sys,time,itertools,statistics as st
os.chdir(os.path.dirname(os.path.abspath(__file__)))
U=json.load(open('univers.json'))
FEE=0.025   # par côté (échange + glissement + réseau)
def charge():
    R=[]
    for a,u in U.items():
        f=f"c/{a}.json"
        if not os.path.exists(f): continue
        c=[b for b in json.load(open(f)) if b[0]>=int(u['t']//60)*60+60]
        if len(c)<3: continue
        e=c[0][1]
        if not e or not u.get('p'): continue
        u=dict(u); u['c']=c; u['e']=e; u['ecart']=e/u['p']
        R.append(u)
    return R
def sim(u,tp,sl,tmax):
    """Le robot voit le prix une fois par minute (≈ la clôture) : il vend à ce prix, pas au plus haut d'une mèche."""
    c,e=u['c'],u['e']; t0=c[0][0]
    prev=1.0
    for b in c:
        x=b[4]/e
        if x>3*prev: return 0.0   # saut impossible en 1 min = caisse vidée (rug), le prix affiché est faux
        prev=x
        if b[0]-t0>=tmax*60: return min(x,20)
        if sl and x<=sl: return x
        if tp and x>=tp: return min(x,20)
    return min(c[-1][4]/e,20)
def net(x): return x*(1-FEE)*(1-FEE)-1
def groupe(u):
    if u['src']=='alerte': return 'alerte publiée' if u.get('publie') else 'alerte non publiée'
    return u['src'] or '?'
if __name__=="__main__":
    R=charge(); print(len(R),"tokens avec courbe")
