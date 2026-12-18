#!/usr/bin/env python3
"""Test « lancé précoce » (entrer plus tôt) : aucune alerte publiée, aucun argent réel.
Un « ⏩ wallet test » FICTIF achète chaque token précoce qui passe la sécurité, et annonce sur Telegram
ses achats et ventes (tout à ×2, stop −30 %, sinon sortie après 2 h : réglables).
A chaque passage du robot, note les tokens qui auraient été « lancé » avec des seuils un peu plus bas
(valeur, volume, transactions), puis suit leur prix pendant 24 h et regarde si le vrai robot les a
alertés ensuite, et combien plus cher. But : savoir si baisser un peu les seuils fait acheter plus tôt
et moins cher, sans trop de mauvais tokens, AVANT de changer le vrai robot."""
import html, json, os, time
import reglages

FICHIER = os.path.join(reglages.DIR, "precoce.json")
SUIVI = 24 * 3600
GARDE = 7 * 86400

def lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(FICHIER + ".tmp", FICHIER)

def passage(tous, journal, now, cfg, marches):
    """tous = tokens examines par le scanner (avec t["precoce"]) ; marches = fonction {addr: (prix, liq)}."""
    d = lire()
    vus = [v for v in d.get("vus", []) if now - v["t"] < GARDE]
    deja = {v["addr"] for v in vus}
    for t in tous or []:
        if t.get("precoce") and t["addr"] not in deja and t.get("price"):
            v = {"addr": t["addr"], "symbol": t["symbol"], "t": now, "p": t["price"], "mc": t["mc"],
                 "vol": t["vol"], "tx": t["b"] + t["s"], "url": t["url"], "age_h": round(t["age_h"], 1), "pmax": t["price"], "p_actuel": t["price"],
                 "liq0": t.get("liq"), "src": t.get("src_test") or "precoce", "tag_test": t.get("tag_test")}
            vus.append(v)
            deja.add(t["addr"])
            if cfg.get("precoce_wallet") and cfg.get("actif"):
                try:
                    acheter(v, t, journal, now, cfg)
                except Exception as e:
                    print(f"wallet precoce {t['symbol']} : {type(e).__name__} {e}")
    if cfg.get("precoce_wallet") and cfg.get("actif"):   # achats en attente de Rugcheck (15 min maximum)
        par_addr = {t["addr"]: t for t in tous or [] if t.get("precoce") and t.get("price")}
        attente = [v for v in vus if v.get("w_attente") and "w" not in v and now - v["t"] < 900]
        absents = [v["addr"] for v in attente if v["addr"] not in par_addr and v.get("t_att")]
        if absents:   # plus dans la liste du moment (les sources tournent) : on reprend la photo du token, au prix actuel
            try:
                px = marches(set(absents))
            except Exception:
                px = {}
            for v in attente:
                if v["addr"] in px and px[v["addr"]][0]:
                    par_addr[v["addr"]] = dict(v["t_att"], price=px[v["addr"]][0], liq=px[v["addr"]][1])
        for v in attente:
            t = par_addr.get(v["addr"])
            if t:
                v.update(p=t["price"], liq0=t.get("liq"), pmax=max(v.get("pmax") or 0, t["price"]), p_actuel=t["price"])
                try:
                    acheter(v, t, journal, now, cfg)
                except Exception as e:
                    print(f"wallet precoce {t['symbol']} : {type(e).__name__} {e}")
    a_suivre = [v for v in vus if now - v["t"] < SUIVI or (v.get("j") and now - v["t"] < 3 * 86400
                and not all(s.get("ferme") or s.get("exclu") for s in (v["j"].get("strat") or {}).values()))]
    if a_suivre:
        try:
            res = marches({v["addr"] for v in a_suivre})
        except Exception:
            res = {}
        for v in a_suivre:
            px, liq = res.get(v["addr"]) or (0, 0)
            if px:
                v["pmax"], v["p_actuel"] = max(v["pmax"], px), px
            elif v["addr"] not in res:
                v["p_actuel"] = 0.0   # plus aucun marche : mort
            if res:
                try:
                    gerer(v, v.get("p_actuel") or 0.0, liq, now, cfg, vus)
                except Exception as e:
                    print(f"wallet precoce {v['symbol']} : {type(e).__name__} {e}")
                try:
                    sept_methodes(v, v.get("p_actuel") or 0.0, liq, now, cfg, vus)
                except Exception as e:
                    print(f"7 methodes radar {v['symbol']} : {type(e).__name__} {e}")
    for v in vus:   # le vrai robot l'a-t-il alerte ensuite ?
        if "alerte" in v:
            continue
        for j in journal:
            if j.get("addr") == v["addr"] and j["t0"] >= v["t"] - 60 and j.get("p0"):
                v["alerte"] = {"t0": j["t0"], "tag": j.get("tag"), "publie": bool(j.get("publie")),
                               "minutes": round((j["t0"] - v["t"]) / 60), "x": round(j["p0"] / v["p"], 2)}
                break
    d.update(vus=vus, dernier=now)
    ecrire(d)


# ---------- ⏩ Wallet test (fictif) : on achete des le reperage precoce, pour voir si entrer plus tot rapporte ----------
FRAIS = 0.02   # 2 % par achat ou vente (echange + glissement de prix), comme les autres wallets fictifs
TETES = {"precoce": "⏩ <b>WALLET TEST · ENTRÉE PLUS TÔT</b>", "nouv": "⏩ <b>WALLET TEST · 🆕 NOUVELLE SOURCE</b>",
         "radar": "⏩ <b>WALLET TEST · 📡 RADAR</b>"}
TETES_COURTES = {"precoce": "⏩ Plus tôt", "nouv": "⏩ 🆕", "radar": "⏩ 📡"}
COMME = {"TOT (<100k)": "🟡 tôt", "LANCE": "🟢 lancé", "REVEIL": "🔵 réveil", "LANCE précoce": "🟢 lancé (seuils plus bas)",
         "TOT exploration": "🔭 jeune token sans réseaux sociaux exigés"}

def tete(v):
    t = TETES.get(v.get("src"), TETES["precoce"])
    if v.get("src") in ("nouv", "radar") and v.get("tag_test"):
        qui = "le radar 📡" if v["src"] == "radar" else "la nouvelle source"
        t += f"\n<i>Trouvé seulement par {qui} · aurait été {COMME.get(v['tag_test'], v['tag_test'])}</i>"
    return t

def envoyer(texte, courts=None):
    """Message de test : en direct si « détail » est coché, sinon quelques lignes dans le résumé de l'heure."""
    import bot, wallets
    if courts is not None and not wallets.detail():
        for ligne, genre in courts:
            wallets.noter(ligne, genre)
        return
    try:
        bot.send(texte)
        time.sleep(1)
    except Exception as e:
        print(f"telegram wallet precoce : {type(e).__name__}")

def acheter(v, t, journal, now, c):
    """Controle de securite (le meme que les vraies alertes), puis achat fictif et message Telegram."""
    import securite, scanner
    if any(j.get("addr") == t["addr"] and j.get("publie") for j in journal):   # bloqué par le vrai robot : on peut l'acheter en test
        v["w"] = {"saute": ["déjà alerté avant par le vrai robot"]}
        return
    sec = securite.verifier(t["addr"], c)
    if sec.get("pas_pret") and c.get("sec_secours") and now - v["t"] >= c["sec_attente_min"] * 60:
        sec = securite.verifier_secours(t, c)   # Rugcheck en retard : controle simplifie GeckoTerminal
    if sec.get("pas_pret"):   # Rugcheck n'a pas encore analyse le token : on re-essaie aux passages suivants
        v["w_attente"] = v.get("w_attente") or now
        v["t_att"] = {k: x for k, x in t.items() if k != "securite"}   # photo du token, pour re-essayer s'il sort de la liste
        return
    v.pop("w_attente", None)
    v.pop("t_att", None)
    raisons = list(sec.get("bloque") or [])
    if sec.get("ok") is None:
        raisons.append("sécurité non vérifiable (Rugcheck ne répond pas)")
    if not raisons and c.get("copie_bloquer"):
        try:
            copie = scanner.original(t, journal, now, c)
            if copie:
                raisons.append(copie)
        except Exception:
            pass
    if raisons:
        v["w"] = {"saute": raisons[:3]}   # pas d'achat : on garde la raison pour le bilan
        return
    mise = c["precoce_w_mise"]
    v["w"] = {"mise": mise, "recu": 0.0, "ouvert": True, "max": 1.0, "t": now}
    sept = c.get("radar_7") if v.get("src") == "radar" else c.get("tot_7")
    if sept:   # les 7 methodes de vente « achetent » aussi ce token (wallets 1️⃣ a 7️⃣ version radar)
        import entrainement
        v["j"] = {"publie": True, "symbol": t["symbol"], "tag": v.get("tag_test"), "addr": t["addr"],
                  "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0}
        entrainement.avancer(v["j"], t["price"], t.get("liq") or 0, now, c)
    top10 = (sec.get("infos") or {}).get("top10")
    e = html.escape
    if sept:
        L = { "radar": "R", "precoce": "P", "nouv": "N"}.get(v.get("src"), "?")
        actifs = [k for k in ORDRE if not c.get("eteint_" + k)]
        regle = (f"🛒 <b>{1 + len(actifs)} wallets achètent</b> chacun {sol(mise)} SOL et revendent à leur façon :\n"
                 f"<b>{L}0</b> Tout à ×{c['precoce_w_objectif']:g}, stop −{c['precoce_w_stop']:g} %, sortie {c['precoce_w_temps_h']:g} h\n"
                 + "\n".join(f"<b>{L}{ORDRE.index(k) + 1}</b> {html.escape(COURT.get(k, k))}" for k in actifs) + "\n\n")
    else:
        regle = f"🎯 Revend tout à <b>×{c['precoce_w_objectif']:g}</b> · stop <b>−{c['precoce_w_stop']:g} %</b> · sinon après {c['precoce_w_temps_h']:g} h\n\n"
    secu = f"🛡 Sécurité ✅ · les 10 plus gros ont {top10:.0f} %\n" if isinstance(top10, (int, float)) else ""
    envoyer(f"{tete(v)}\n🛒 <b>ACHAT</b> — {sol(mise)} SOL (fictif)\n💎 <b>{e(t['symbol'])}</b>\n\n"
            f"💰 Vaut <b>{scanner.fmt_usd(t['mc'])}</b> · créé il y a {age(t['age_h'])}\n"
            f"📈 {pct(t.get('h1p'))} sur 1 h · {pct(t.get('h24p'))} sur 24 h\n"
            + secu + regle +
            f"📊 <a href=\"{e(t['url'])}\">DexScreener</a>\n<code>{e(t['addr'])}</code>\n"
            "<i>Test : le vrai robot n'a pas encore alerté ce token. Aucun argent réel.</i>",
            [(f"🛒 {TETES_COURTES.get(v.get('src'), '⏩')} {e(t['symbol'])} ⭐{t.get('note', '?')} · {scanner.fmt_usd(t['mc'])}"
              + (f" · {1 + sum(1 for k in ORDRE if not c.get('eteint_' + k))} wallets" if sept else ""), "achat")])

def gerer(v, px, liq, now, c, vus):
    """Vente fictive quand une regle est atteinte."""
    w = v.get("w") or {}
    if not w.get("ouvert"):
        return
    x = px / v["p"] if v.get("p") else 0
    w["max"] = max(w["max"], x)
    pourquoi = None
    if v.get("liq0") and liq < v["liq0"] * 0.3:
        pourquoi = "🟥 rug (l'argent du token a été retiré)"
    elif x >= c["precoce_w_objectif"]:
        pourquoi = f"🎯 objectif ×{c['precoce_w_objectif']:g} atteint"
    elif x <= 1 - c["precoce_w_stop"] / 100:
        pourquoi = f"🛑 stop −{c['precoce_w_stop']:g} %"
    elif now - w["t"] >= c["precoce_w_temps_h"] * 3600:
        pourquoi = f"⏰ {c['precoce_w_temps_h']:g} h passées sans atteindre l'objectif"
    if not pourquoi:
        return
    if pourquoi.startswith("🟥"):
        x = min(x, 0.3)   # sur un rug, on vend tres mal
    recu = w["mise"] * (1 - FRAIS) * x * (1 - FRAIS)
    w.update(ouvert=False, recu=round(recu, 6), x=round(x, 3), fin=now, pourquoi=pourquoi)
    gain = recu - w["mise"]
    import bot
    fermes = [u["w"] for u in vus if (u.get("w") or {}).get("mise") and not u["w"].get("ouvert")
              and u.get("src", "precoce") == v.get("src", "precoce")]
    total = sum(f["recu"] - f["mise"] for f in fermes)
    ouverts = [u for u in vus if (u.get("w") or {}).get("ouvert") and u.get("src", "precoce") == v.get("src", "precoce")]
    en_cours = sum(u["w"]["mise"] * (1 - FRAIS) ** 2 * ((u.get("p_actuel") or 0) / u["p"] if u.get("p") else 0) - u["w"]["mise"] for u in ouverts)
    solde = c["test_capital"] + total + en_cours
    gagnes = sum(1 for f in fermes if f["recu"] > f["mise"])
    m = int((now - w["t"]) / 60)
    if v.get("j"):   # token radar : la ligne ⏩ part avec les ventes des 7 methodes (un seul message)
        v["vente_w"] = (f"<b>{ {'radar': 'R', 'precoce': 'P', 'nouv': 'N'}.get(v.get('src'), '?')}0</b> Tout à ×{c['precoce_w_objectif']:g} : tout à <b>{bot.xx(x)}</b> ({html.escape(pourquoi)}) → "
                        f"{'✅' if gain >= 0 else '❌'} <b>{'+' if gain >= 0 else '−'}{sol(abs(gain))} SOL</b>\n      💼 solde {sol(solde)} SOL")
        return
    court = [(f"{'🟩' if gain >= 0 else '🟥'} {TETES_COURTES.get(v.get('src'), '⏩')} {html.escape(v['symbol'])} : {bot.xx(x)} → "
              f"<b>{'+' if gain >= 0 else '−'}{sol(abs(gain))} SOL</b>", "gain" if gain >= 0 else "perte")]
    envoyer(f"{TETES.get(v.get('src'), TETES['precoce'])}\n{'🟩' if gain >= 0 else '🟥'} <b>VENTE</b> — tout à <b>{bot.xx(x)}</b> après {m // 60} h {m % 60:02d}\n"
            f"💎 <b>{html.escape(v['symbol'])}</b>\n{pourquoi}\n"
            f"{'✅' if gain >= 0 else '❌'} Résultat : <b>{'+' if gain >= 0 else '−'}{sol(abs(gain))} SOL</b> ({'+' if gain >= 0 else '−'}{abs(gain) / w['mise'] * 100:.0f} %)\n\n"
            f"📒 Bilan de ce test : {len(fermes)} achat{'s' if len(fermes) > 1 else ''} fini{'s' if len(fermes) > 1 else ''}, "
            f"{gagnes} gagnant{'s' if gagnes > 1 else ''} → <b>{'+' if total >= 0 else '−'}{sol(abs(total))} SOL</b>\n"
            f"💼 Solde du wallet : <b>{sol(solde)} SOL</b> (parti de {sol(c['test_capital'])} SOL"
            + (f", {len(ouverts)} achat{'s' if len(ouverts) > 1 else ''} en cours)" if ouverts else ")"), court)

def age(h):
    return f"{h * 60:.0f} min" if h < 1 else f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} jours"

def pct(v):
    return "?" if v is None else f"{'+' if v >= 0 else '−'}{abs(v):.0f} %"

def sol(v):
    return f"{v:.3f}".rstrip("0").rstrip(".").replace(".", ",") or "0"


# ---------- Les 7 methodes de vente sur les tokens du radar (comme les wallets 1️⃣ a 7️⃣ sur les vraies alertes) ----------
import entrainement
NUM, COURT, ORDRE = entrainement.NUMEROS, entrainement.COURTS, list(entrainement.VARIANTES)

def soldes_radar(vus, c=None, src="radar"):
    """Soldes des 7 methodes sur les tokens d'une source (radar, precoce ou nouv)."""
    import entrainement
    return entrainement.soldes([v["j"] for v in vus if v.get("j") and v.get("src", "precoce") == src], c)

SEPT_TETES = {"radar": "📡 RADAR", "precoce": "⏩ ENTRÉE PLUS TÔT", "nouv": "🆕 NOUVELLE SOURCE"}
SEPT_COURTS = {"radar": "📡", "precoce": "⏩", "nouv": "🆕"}

def sept_methodes(v, px, liq, now, c, vus):
    """Fait avancer les 7 methodes sur ce token radar ; UN message Telegram par passage s'il y a des ventes."""
    if not v.get("j"):
        return
    import entrainement, bot
    ev = [e for e in entrainement.avancer(v["j"], px, liq, now, c) if e[1] == "vente"]
    ligne_w = v.pop("vente_w", None)
    if not ev and not ligne_w:
        return
    src = v.get("src", "precoce")
    so = soldes_radar(vus, c, src)
    st = v["j"]["strat"]
    lignes = [ligne_w] if ligne_w else []
    hauts = []
    hauts_l = [(v.get("w") or {}).get("x", 0) >= 1] if ligne_w else []
    finis_l = [True] if ligne_w else []
    for k, _, part, pq in ev:
        s = st[k]
        xv = s["ventes"][-1][1]
        hauts.append(xv >= 1)
        hauts_l.append((s["recu"] / s["mise"] >= 1) if s["ferme"] else xv >= 1)
        finis_l.append(bool(s["ferme"]))
        l = f"<b>{ {'radar': 'R', 'precoce': 'P', 'nouv': 'N'}.get(src, '?')}{ORDRE.index(k) + 1}</b> {html.escape(COURT.get(k, k))} : {'tout' if part >= 1 else f'{part * 100:.0f} %'} à <b>{bot.xx(xv)}</b> ({html.escape(entrainement.raison(pq))})"
        if s["ferme"]:
            r = (s["recu"] / s["mise"] - 1) * 100
            l += (f" → {'✅' if r >= 0 else '❌'} <b>{entrainement.sol(r / 100 * c['test_mise'], True)}</b>"
                  f"\n      💼 solde {entrainement.sol(so[k]['solde'])}")
        lignes.append(l)
    if ligne_w:
        hauts.append((v.get("w") or {}).get("x", 0) >= 1)
    icone = "🟩" if all(hauts) else "🟥" if not any(hauts) else "🟨"
    courts = []
    for l, haut, fini in zip(lignes, hauts_l, finis_l):
        courts.append((f"{'🟩' if haut else '🟥'} {SEPT_COURTS.get(src, '⏩')} {html.escape(v['symbol'])} · " + l.split("\n")[0], ("gain" if haut else "perte") if fini else "info"))
    envoyer(f"{icone} <b>{SEPT_TETES.get(src, src)} · WALLETS TEST · VENTE</b>\n💎 <b>{html.escape(v['symbol'])}</b>\n" + "\n".join(lignes), courts)
