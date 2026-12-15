#!/usr/bin/env python3
"""Robot Telegram des pepites.
A chaque passage (toutes les 10 min) :
  1. lance le scanner en mode alerte ;
  2. controle chaque nouveau candidat sur rugcheck : bloque les dangereux, publie les autres ;
  3. tient un journal : prix au moment de l'alerte, puis a 1 h, 6 h, 24 h, et le plus haut atteint ;
  4. une fois par jour (apres 20 h, heure de Paris), publie le bilan des alertes.
Les tokens bloques sont aussi suivis dans le journal, pour verifier que le blocage avait raison.
Usage : bot.py | bot.py --chats | bot.py --test | bot.py --bilan (affiche le bilan sans le publier)
Reglages : TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, PEPITES_DIR (defaut /var/lib/pepites)."""
import html, json, os, statistics, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
import analyse, engouement, scanner, securite, reglages

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
DIR = os.environ.get("PEPITES_DIR", "/var/lib/pepites")
ETAT, JOURNAL = os.path.join(DIR, "etat.json"), os.path.join(DIR, "journal.json")
PASSAGES, ANALYSE = os.path.join(DIR, "passages.json"), os.path.join(DIR, "derniere_analyse.json")
OUBLI_APRES = 3 * 24 * 3600     # un token deja vu peut revenir apres 3 jours
SUIVI = 24 * 3600               # duree de suivi du prix apres l'alerte
try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:
    PARIS = timezone(timedelta(hours=1))

def lire(path, defaut):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return defaut

def ecrire(path, data):
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)

def tg(method, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=urllib.parse.urlencode(params).encode())
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def send(text, reply_to=None):
    p = {"chat_id": CHAT, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if reply_to:
        p.update(reply_to_message_id=reply_to, allow_sending_without_reply="true")
    return tg("sendMessage", **p)

def ligne_securite(sec):
    i = sec["infos"]
    if sec["ok"] is None:
        return "🛡 <b>Rugcheck indisponible</b> : vérifie toi-même avant d'acheter."
    if "top10" not in i:
        return "🛡 <b>Contrôle de sécurité désactivé</b> : vérifie toi-même avant d'acheter."
    txt = (f"🛡 Sécurité OK · Top 10 : {i['top10']} % · Créateur : {i['createur']} % · "
           f"Détenteurs : {i['detenteurs']} · LP verrouillée : {i['lp_verrou']} %")
    if sec["alertes"]:
        txt += "\n⚠️ " + html.escape(" · ".join(sec["alertes"]))
    return txt

def fmt(t, sec):
    e = html.escape
    return (f"🚨 <b>ALERTE PÉPITE</b> — <b>{e(t['symbol'])}</b> [{e(t['tag'])}]\n"
            f"Âge {t['age_h']:.1f} h · MC ${t['mc']:,.0f} · Liq ${t['liq']:,.0f}\n"
            f"Achats/ventes 24 h : {t['b']}/{t['s']} · 1 h : {t['h1p']}% · 24 h : {t['h24p']}%\n"
            f"Réseaux : {e(', '.join(t['socials']) + (', site' if t['site'] else ''))}\n"
            f"{ligne_securite(sec)}\n"
            + (f"👥 Engouement : +{t['det_rythme']:.0f} détenteurs/h ({e(t['det_expl'])})\n" if t.get("det_rythme") is not None else "") +
            f"📈 <a href=\"{e(t['url'])}\">DexScreener</a> · 🛡 <a href=\"https://rugcheck.xyz/tokens/{e(t['addr'])}\">Rugcheck</a>"
            f" · 🫧 <a href=\"https://app.bubblemaps.io/sol/token/{e(t['addr'])}\">Bubblemaps</a>\n"
            f"<code>{e(t['addr'])}</code>\n"
            f"<i>Pas une garantie : vérifie Bubblemaps, petite mise, récupère ta mise à x2.</i>")

def prix_actuels(addrs):
    """Prix USD actuel de chaque token (paire la plus liquide). 0 si le token n'a plus de marche."""
    prix = {a: 0.0 for a in addrs}
    liq = {}
    addrs = list(addrs)
    for i in range(0, len(addrs), 30):
        for p in scanner.get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30])):
            a, l = p["baseToken"]["address"], (p.get("liquidity") or {}).get("usd") or 0
            if a in prix and l >= liq.get(a, -1):
                liq[a], prix[a] = l, float(p.get("priceUsd") or 0)
        time.sleep(0.3)
    return prix

def suivre(journal, now):
    """Met a jour les prix des tokens suivis depuis moins de 24 h."""
    actifs = [j for j in journal if not j.get("fini")]
    if not actifs:
        return
    prix = prix_actuels({j["addr"] for j in actifs})
    for j in actifs:
        p, age = prix[j["addr"]], now - j["t0"]
        j["pmax"] = max(j.get("pmax", j["p0"]), p)
        for cle, sec in (("p1h", 3600), ("p6h", 6 * 3600), ("p24h", SUIVI)):
            if j.get(cle) is None and age >= sec:
                j[cle] = p
        if j.get("p24h") is not None:
            j["fini"] = True

def x(j, cle):
    return j[cle] / j["p0"] if j.get(cle) is not None and j["p0"] else None

def fx(j, cle):
    v = x(j, cle)
    return "?" if v is None else f"x{v:.2f}"

def bilan(journal, depuis):
    """Texte du bilan des alertes dont le suivi de 24 h est termine depuis `depuis`."""
    e = html.escape
    lots = [j for j in journal if j.get("fini") and j["t0"] + SUIVI >= depuis]
    pub = [j for j in lots if j["publie"]]
    blo = [j for j in lots if not j["publie"]]
    out = ["📊 <b>BILAN DES ALERTES</b> (suivi de 24 h terminé)"]
    if not lots:
        out.append("Aucune alerte terminée sur la période.")
        return "\n".join(out)
    if pub:
        x24 = [x(j, "p24h") for j in pub]
        xmax = [x(j, "pmax") for j in pub]
        out.append(f"\n<b>Publiées : {len(pub)}</b>")
        out.append(f"• Ont touché x2 au moins une fois : {sum(v >= 2 for v in xmax)}/{len(pub)}")
        out.append(f"• En gain après 24 h : {sum(v > 1 for v in x24)}/{len(pub)}")
        out.append(f"• Résultat médian à 24 h : x{statistics.median(x24):.2f}")
        out.append(f"• Mortes (−90 % ou pire) : {sum(v <= 0.1 for v in x24)}/{len(pub)}")
        # Strategie conseillee : mise egale, on encaisse la mise a x2, le reste suit le prix a 24 h
        strat = [(1 + 0.5 * x(j, "p24h")) if x(j, "pmax") >= 2 else x(j, "p24h") for j in pub]
        out.append(f"• Stratégie « mise récupérée à x2 », 10 € par alerte : "
                   f"{10 * len(pub)} € misés → {10 * sum(strat):.0f} €")
        meilleur = max(pub, key=lambda j: x(j, "pmax"))
        out.append(f"• Meilleure : {e(meilleur['symbol'])} (plus haut x{x(meilleur, 'pmax'):.1f})")
        out.append("\n" + "\n".join(f"{e(j['symbol'])} [{e(j['tag'])}] : 1 h {fx(j,'p1h')} · 6 h {fx(j,'p6h')} · "
                                    f"24 h {fx(j,'p24h')} · max {fx(j,'pmax')}" for j in pub[:15]))
    if blo:
        x24b = [x(j, "p24h") for j in blo]
        out.append(f"\n<b>Bloquées par la sécurité : {len(blo)}</b> — médiane à 24 h x{statistics.median(x24b):.2f}, "
                   f"{sum(v <= 0.1 for v in x24b)} mortes")
    out.append("\n<i>Ce sont des chiffres passés, pas une promesse. Il faut plusieurs semaines pour qu'ils veuillent dire quelque chose.</i>")
    return "\n".join(out)

def main():
    if "--chats" in sys.argv:
        seen = {}
        for u in tg("getUpdates").get("result", []):
            for k in ("message", "my_chat_member", "channel_post", "chat_member"):
                c = (u.get(k) or {}).get("chat")
                if c:
                    seen[c["id"]] = f"{c.get('type')} : {c.get('title') or c.get('username') or c.get('first_name')}"
        for cid, name in seen.items():
            print(cid, name)
        return
    if "--test" in sys.argv:
        send("✅ Le robot des pépites est bien branché sur ce groupe. Il publiera ici les tokens qui passent la grille et la sécurité rugcheck, puis un bilan chaque soir.")
        return
    journal = lire(JOURNAL, [])
    if "--bilan" in sys.argv:
        print(bilan(journal, 0))
        return

    now = time.time()
    cfg = reglages.lire()
    etat = lire(ETAT, {"vus": {}, "dernier_bilan": ""})
    vus = {k: v for k, v in etat["vus"].items() if now - v < OUBLI_APRES}
    passage = {"t": now, "examines": 0, "candidats": 0, "publies": 0, "bloques": 0, "erreur": None, "pause": not cfg["actif"]}

    try:
        tous = scanner.scan(cfg)
    except Exception as e:
        tous = None
        passage["erreur"] = f"DexScreener : {type(e).__name__} {e}"[:300]
    if tous is not None:
        passage["examines"] = len(tous)
        rows = [t for t in tous if t["tag"]]
        passage["candidats"] = len(rows)
        if cfg["actif"]:
            for t in rows:
                cle = t["addr"] + "|" + t["tag"]   # un token annonce "TOT" peut revenir une fois "LANCE"
                if cle in vus:
                    t["deja"] = True
                    continue
                sec = securite.verifier(t["addr"], cfg) if cfg["sec_actif"] else {"ok": True, "bloque": [], "alertes": ["contrôle de sécurité désactivé"], "infos": {}}
                t["securite"] = sec
                if sec["ok"] is not False and cfg["det_actif"]:
                    n = (sec.get("infos") or {}).get("detenteurs")
                    if not n and not cfg["sec_actif"]:
                        n = (securite.verifier(t["addr"], cfg).get("infos") or {}).get("detenteurs")
                    if isinstance(n, int) and n > 0:
                        rythme, expl = engouement.mesurer(t["addr"], n, t["age_h"], now)
                        t["det_rythme"] = None if rythme is None else round(rythme)
                        t["det_expl"] = expl
                        if rythme is None or rythme < cfg["det_par_heure_min"]:
                            t["attente"] = True
                            t.setdefault("raisons", []).append(expl if rythme is None else
                                f"pas assez d'engouement : +{rythme:.0f} détenteurs/h ({expl}), minimum {cfg['det_par_heure_min']}")
                            passage["attente"] = passage.get("attente", 0) + 1
                            print(f"ATTENTE {t['symbol']} : {expl}")
                            continue   # pas publie, pas note comme vu : re-mesure au prochain passage
                    else:
                        sec["alertes"] = sec["alertes"] + ["nombre de détenteurs inconnu : engouement non mesuré"]
                if sec["ok"] is False:
                    passage["bloques"] += 1
                    print(f"BLOQUE {t['symbol']} : {'; '.join(sec['bloque'])}")
                else:
                    r = send(fmt(t, sec))
                    passage["publies"] += 1
                    time.sleep(1)
                    if cfg["ana_actif"]:
                        try:
                            ana = analyse.analyser(t["addr"], sec, t.get("det_rythme"), TOKEN)
                            t["analyse"] = ana
                            send(analyse.telegram(ana), ((r or {}).get("result") or {}).get("message_id"))
                            time.sleep(1)
                        except Exception as e:
                            print(f"analyse {t['symbol']} : {type(e).__name__} {e}")
                vus[cle] = now
                journal.append({"addr": t["addr"], "symbol": t["symbol"], "tag": t["tag"], "t0": now, "p0": t["price"],
                                "mc0": t["mc"], "url": t["url"], "publie": sec["ok"] is not False, "bloque": sec["bloque"],
                                "alertes": sec["alertes"], "infos": sec["infos"], "det_rythme": t.get("det_rythme"), "analyse": t.get("analyse"), "pmax": t["price"],
                                "p1h": None, "p6h": None, "p24h": None})
        # Derniere analyse complete, pour le tableau de bord
        ecrire(ANALYSE, {"t": now, "tokens": tous})
    journal = [j for j in journal if j["p0"]]   # sans prix de depart, pas de mesure possible

    try:
        suivre(journal, now)
    except Exception as e:
        passage["erreur"] = (passage["erreur"] or "") + f" suivi des prix : {type(e).__name__}"

    # Bilan du jour, une fois, apres l'heure choisie (heure de Paris)
    ici = datetime.now(PARIS)
    jour = ici.strftime("%Y-%m-%d")
    if cfg["actif"] and ici.hour >= cfg["bilan_heure"] and etat.get("dernier_bilan") != jour:
        send(bilan(journal, now - 24 * 3600))
        etat["dernier_bilan"] = jour

    etat["vus"] = vus
    ecrire(JOURNAL, journal)
    ecrire(ETAT, etat)
    passages = lire(PASSAGES, [])[-499:] + [passage]
    ecrire(PASSAGES, passages)
    print(f"{passage['examines']} examine(s), {passage['candidats']} candidat(s), {passage['publies']} publie(s), "
          f"{passage['bloques']} bloque(s), {passage.get('attente', 0)} en attente, {sum(1 for j in journal if not j.get('fini'))} en suivi"
          + (" [PAUSE]" if passage["pause"] else "") + (f" ERREUR {passage['erreur']}" if passage["erreur"] else ""))
    if passage["erreur"]:
        sys.exit(1)

if __name__ == "__main__":
    main()
